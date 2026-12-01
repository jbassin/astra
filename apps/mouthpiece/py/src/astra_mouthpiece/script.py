"""Stage 3 — script: digest + cleaned transcript + grounding → a tavern-tone
roundtable `Script` (the rework of the beat-driven version).

The TWO-PASS (the crux, ported from caster `script/index.ts`): Pass A `call_text`
(free-text "raw imperfect transcript" — keeps the model out of the clean-podcast
attractor) → Pass B `call_tool` (protective "dressing" into structured turns,
forbidden to polish). Raw `libs/py/llm`, no dspy; the verbatim prompts carry
the craft. The `max_tokens→raise` guard + prompt caching come free from the client.

The one-shot legacy arm (`two_pass=False`) is deleted — two-pass is the
only path now.
"""

from __future__ import annotations

from typing import Any

from astra_llm import LlmClient, TextRequest, ToolCallRequest

from .models import GroundingEntry, HostConfig, Script, ScriptTurn, SessionDigest, SpeakerId
from .prompts import (
    build_dressing_system_prompt,
    build_dressing_user_content,
    build_improv_system_prompt,
    build_script_user_content,
)
from .schemas import script_tool
from .script_cache import ScriptPassCache, pass_key

#: A 30-40 minute episode is a large output; give the model ample room. Raised
#: 32k→64k with GLM 5.3: its reasoning tokens share this budget (see clean.py). Raised
#: 64k→128k after the long 2026-10-1 session's Pass A hit 64k on all four attempts
#: (GLM 5.3's OpenRouter completion cap is 131,072).
DEFAULT_SCRIPT_MAX_TOKENS = 128_000

#: Max words of Pass A transcript fed to a single Pass B typesetting call. Pass B emits a
#: whole segment as one structured tool call; GLM's structured output is reliable up to a
#: few thousand words but stalls typesetting a full long-episode transcript (6k+ words —
#: it hung indefinitely). So a long Pass A is typeset in word-bounded SEGMENTS and the
#: turns concatenated. A transcript at or below this size is a single segment — one Pass B
#: call, behaviourally unchanged.
PASS_B_CHUNK_WORDS = 2_200


class ScriptParseError(ValueError):
    """Raised when the model's tool input doesn't match the expected script shape."""


def _parse_turn(value: Any, i: int) -> ScriptTurn:
    if not isinstance(value, dict):
        raise ScriptParseError(f"turns[{i}] must be an object")
    speaker = value.get("speaker")
    if speaker not in ("A", "B", "C"):
        raise ScriptParseError(f'turns[{i}].speaker must be "A", "B", or "C"')
    text = value.get("text")
    if not isinstance(text, str) or text.strip() == "":
        raise ScriptParseError(f"turns[{i}].text must be a non-empty string")
    turn = ScriptTurn(speaker=speaker, text=text)
    emotion = value.get("emotion")
    if isinstance(emotion, str) and emotion.strip() != "":
        turn.emotion = emotion
    return turn


def parse_script(session_id: str, raw: Any, hosts: HostConfig) -> Script:
    """Validate the model's tool input into a Script, attaching session_id + hosts.

    Unlike faerrin (which could read `hosts` from the tool output), astra always
    carries the hosts from ontology-being, so they are passed in, not echoed back.
    """
    if not isinstance(raw, dict):
        raise ScriptParseError("tool input must be an object")
    title = raw.get("title")
    if not isinstance(title, str) or title.strip() == "":
        raise ScriptParseError("title must be a non-empty string")
    turns_raw = raw.get("turns")
    if not isinstance(turns_raw, list) or len(turns_raw) == 0:
        raise ScriptParseError("turns must be a non-empty array")
    return Script(
        session_id=session_id,
        title=title,
        hosts=hosts,
        turns=[_parse_turn(t, i) for i, t in enumerate(turns_raw)],
    )


def _text_req(system: str, user_content: str, model: str | None, max_tokens: int) -> TextRequest:
    req = TextRequest(user_content=user_content, system=system, max_tokens=max_tokens)
    if model is not None:
        req.model = model
    return req


def _tool_req(
    system: str, user_content: str, model: str | None, max_tokens: int
) -> ToolCallRequest:
    kwargs: dict[str, Any] = {
        "system": system,
        "user_content": user_content,
        "tool": script_tool,
        "max_tokens": max_tokens,
    }
    if model is not None:
        kwargs["model"] = model
    return ToolCallRequest(**kwargs)


def _split_transcript(transcript: str, max_words: int) -> list[str]:
    """Split a raw "Name: utterance" transcript into segments of <= max_words, breaking
    only on line (turn) boundaries — never mid-utterance. Always returns >= 1 segment (a
    single oversized turn becomes its own segment)."""
    lines = [ln for ln in transcript.splitlines() if ln.strip()]
    if not lines:
        return [transcript]
    segments: list[str] = []
    cur: list[str] = []
    cur_words = 0
    for ln in lines:
        w = len(ln.split())
        if cur and cur_words + w > max_words:
            segments.append("\n".join(cur))
            cur, cur_words = [], 0
        cur.append(ln)
        cur_words += w
    if cur:
        segments.append("\n".join(cur))
    return segments


def dress_transcript(
    client: LlmClient,
    transcript: str,
    session_id: str,
    hosts: HostConfig,
    *,
    model: str | None = None,
    max_tokens: int = DEFAULT_SCRIPT_MAX_TOKENS,
    cache: ScriptPassCache | None = None,
) -> Script:
    """Pass B — protective dressing of a Pass A transcript into structured turns (no
    polishing), one call per word-bounded segment; the title comes from the first. A
    segment whose output is in ``cache`` is not called again; each new one is saved once it
    parses."""
    cache = cache or ScriptPassCache(None)
    system = build_dressing_system_prompt(hosts)
    title = ""
    turns: list[ScriptTurn] = []
    for i, segment in enumerate(_split_transcript(transcript, PASS_B_CHUNK_WORDS)):
        user_content = build_dressing_user_content(segment)
        key = pass_key(
            "b", model=model, max_tokens=max_tokens, system=system, user_content=user_content
        )
        raw = cache.get_tool(key)
        fresh = raw is None
        if raw is None:
            raw = client.call_tool(_tool_req(system, user_content, model, max_tokens))
        part = parse_script(session_id, raw, hosts)
        if fresh:
            cache.put_tool(key, raw)
        if i == 0:
            title = part.title
        turns.extend(part.turns)
    return Script(session_id=session_id, title=title, hosts=hosts, turns=turns)


def generate_script(
    client: LlmClient,
    digest: SessionDigest,
    cleaned_turns: list[tuple[int, str, str]],
    grounding: list[GroundingEntry],
    hosts: HostConfig,
    *,
    roster_block: str = "",
    model: str | None = None,
    dress_model: str | None = None,
    max_tokens: int = DEFAULT_SCRIPT_MAX_TOKENS,
    continuity_block: str = "",
    brief_block: str = "",
    cache: ScriptPassCache | None = None,
) -> Script:
    """Pass A (free-text debate transcript) → Pass B (structured dressing, no
    polishing) — the only script-generation path (0024 deleted the one-shot arm).

    A long Pass A transcript is dressed in word-bounded SEGMENTS (`PASS_B_CHUNK_WORDS`):
    GLM's structured tool output stalls typesetting a full long-episode transcript at once,
    so each segment gets its own Pass B call and the turns are concatenated (the title
    comes from the first segment). A short transcript is one segment — a single Pass B call,
    unchanged. A `brief_block` (0034 producer notes) replaces grounding + continuity.

    With a ``cache`` (`script_cache`), each pass is saved as it finishes and a pass whose
    request matches a saved one is not called again, so a retry resumes.

    ``model`` writes Pass A; ``dress_model`` (default: ``model``) typesets Pass B. They differ
    in production: Gemini 4 Neon writes the conversation, and GLM, which reliably makes the forced
    tool call, typesets it."""
    cache = cache or ScriptPassCache(None)
    user_content = build_script_user_content(
        digest, cleaned_turns, roster_block, grounding, continuity_block, brief_block
    )
    system = build_improv_system_prompt(hosts)
    key = pass_key(
        "a", model=model, max_tokens=max_tokens, system=system, user_content=user_content
    )
    # Pass A — raw, imperfect plaintext debate transcript.
    transcript = cache.get_text(key)
    if transcript is None:
        transcript = client.call_text(_text_req(system, user_content, model, max_tokens))
        cache.put_text(key, transcript)
    return dress_transcript(
        client,
        transcript,
        digest.session_id,
        hosts,
        model=dress_model or model,
        max_tokens=max_tokens,
        cache=cache,
    )


# Speaker ids in the current (three-host) roster, for callers that need to iterate them.
SPEAKERS: tuple[SpeakerId, ...] = ("A", "B", "C")

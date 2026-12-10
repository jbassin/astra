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

import logging
import re
from collections.abc import Callable, Sequence
from typing import Any

from astra_llm import LlmClient, TextRequest, ToolCallRequest

from .models import GroundingEntry, HostConfig, Script, ScriptTurn, SessionDigest, SpeakerId
from .prompts import (
    build_dressing_system_prompt,
    build_dressing_user_content,
    build_improv_system_prompt,
    build_part2_user_content,
    build_script_user_content,
    build_split_script_user_contents,
)
from .schemas import script_tool
from .script_cache import ScriptPassCache, pass_key

log = logging.getLogger(__name__)

#: A 30-40 minute episode is a large output; give the model ample room. Raised
#: 32k→64k with GLM 5.3: its reasoning tokens share this budget (see clean.py). Raised
#: 64k→128k after the long 2026-10-1 session's Pass A hit 64k on all four attempts
#: (GLM 5.3's OpenRouter completion cap is 131,072).
DEFAULT_SCRIPT_MAX_TOKENS = 128_000

#: Minimum cleaned-transcript word count to split Pass A into two continuation calls
#: (first half up to midpoint → second half from midpoint to end). Splitting resets
#: style attention halfway through, avoids 12k-word context rot / CoT leaks, and keeps
#: both calls sharing an identical input prefix for prompt caching. Short transcripts and
#: tiny test fixtures stay single-pass.
PASS_A_SPLIT_MIN_WORDS = 2_000

#: Trailing lines of Pass A Part 1 handed to Part 2 for a seamless pickup.
PASS_A_TAIL_LINES = 24

#: Max words of Pass A transcript fed to a single Pass B typesetting call. Pass B emits a
#: whole segment as one structured tool call; GLM's structured output is reliable up to a
#: few thousand words but stalls typesetting a full long-episode transcript (6k+ words —
#: it hung indefinitely). So a long Pass A is typeset in word-bounded SEGMENTS and the
#: turns concatenated. A transcript at or below this size is a single segment — one Pass B
#: call, behaviourally unchanged.
PASS_B_CHUNK_WORDS = 2_200


class ScriptParseError(ValueError):
    """Raised when the model's output doesn't match the expected script shape."""


def sanitize_pass_a_transcript(raw: str, hosts: HostConfig) -> str:
    """Keep only lines starting with a valid host speaker label (``Name: text``).

    Drops blank lines, headings, and any leaked reasoning/meta-commentary lines so Pass B
    can never turn unlabelled model thoughts into host dialogue. Raises
    :class:`ScriptParseError` if no speaker-labeled turns remain.
    """
    names = [hosts.a.name, hosts.b.name] + ([hosts.c.name] if hosts.c else [])
    canonical = {n.casefold(): n for n in names}
    pattern = re.compile(
        r"^\s*(?:\*\*|__)?("
        + "|".join(re.escape(n) for n in names)
        + r")(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.+?)\s*$",
        re.IGNORECASE,
    )
    kept: list[str] = []
    dropped = 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        match = pattern.match(line)
        if match is None:
            dropped += 1
            continue
        speaker = canonical[match.group(1).casefold()]
        kept.append(f"{speaker}: {match.group(2)}")
    if dropped:
        log.warning("Pass A sanitizer dropped %d non-speaker line(s)", dropped)
    if not kept:
        raise ScriptParseError("Pass A produced no speaker-labeled turns")
    return "\n".join(kept)


def _dedupe_part2_seam(part1_lines: list[str], part2_lines: list[str]) -> list[str]:
    """Drop leading lines of Part 2 that repeat the tail of Part 1."""
    if not part1_lines or not part2_lines:
        return part2_lines
    tail_norm = {" ".join(ln.split()).casefold() for ln in part1_lines[-PASS_A_TAIL_LINES:]}
    start = 0
    while start < len(part2_lines) and " ".join(part2_lines[start].split()).casefold() in tail_norm:
        start += 1
    return part2_lines[start:]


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


_INLINE_TAG_RE = re.compile(r"\[[^\]]+\]")


def _record_segment_tags(
    turns: Sequence[ScriptTurn], hosts: HostConfig, counts: dict[str, dict[str, int]]
) -> None:
    """Accumulate inline delivery tag counts per host name from a dressed segment."""
    for turn in turns:
        name = hosts.by_id(turn.speaker).name
        bucket = counts.setdefault(name, {})
        for raw in _INLINE_TAG_RE.findall(turn.text):
            tag = raw.lower()
            bucket[tag] = bucket.get(tag, 0) + 1


def dress_transcript(
    client: LlmClient,
    transcript: str,
    session_id: str,
    hosts: HostConfig,
    *,
    model: str | None = None,
    max_tokens: int = DEFAULT_SCRIPT_MAX_TOKENS,
    cache: ScriptPassCache | None = None,
    title_context: str = "",
) -> Script:
    """Pass B — protective dressing of a Pass A transcript into structured turns (no
    polishing), one call per word-bounded segment. A segment whose output is in ``cache``
    is not called again; each new one is saved once it parses.

    Across multi-segment runs, per-speaker tag counts carry forward so direction tags stay
    varied across the whole episode, and the final segment chooses the episode title with
    earlier segment titles (and optional ``title_context``) in view rather than naming the
    whole episode from only the opening quarter."""
    cache = cache or ScriptPassCache(None)
    system = build_dressing_system_prompt(hosts)
    segments = _split_transcript(transcript, PASS_B_CHUNK_WORDS)
    last_idx = len(segments) - 1
    title = ""
    turns: list[ScriptTurn] = []
    used_tags: dict[str, dict[str, int]] = {}
    prior_titles: list[str] = []
    for i, segment in enumerate(segments):
        is_final = i == last_idx
        user_content = build_dressing_user_content(
            segment,
            used_tags=used_tags if used_tags else None,
            prior_titles=prior_titles if (is_final and prior_titles) else None,
            title_context=title_context if is_final else "",
            is_final_segment=is_final,
        )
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
        _record_segment_tags(part.turns, hosts, used_tags)
        if is_final:
            title = part.title
        else:
            prior_titles.append(part.title)
        turns.extend(part.turns)
    return Script(session_id=session_id, title=title, hosts=hosts, turns=turns)


def _call_pass_a_once(
    client: LlmClient,
    *,
    system: str,
    user_content: str,
    hosts: HostConfig,
    model: str | None,
    max_tokens: int,
    cache: ScriptPassCache,
) -> str:
    key = pass_key(
        "a", model=model, max_tokens=max_tokens, system=system, user_content=user_content
    )
    transcript = cache.get_text(key)
    if transcript is None:
        raw = client.call_text(_text_req(system, user_content, model, max_tokens))
        transcript = sanitize_pass_a_transcript(raw, hosts)
        cache.put_text(key, transcript)
    else:
        transcript = sanitize_pass_a_transcript(transcript, hosts)
    return transcript


def _run_pass_a(
    client: LlmClient,
    digest: SessionDigest,
    cleaned_turns: list[tuple[int, str, str]],
    grounding: list[GroundingEntry],
    hosts: HostConfig,
    *,
    roster_block: str,
    model: str | None,
    max_tokens: int,
    continuity_block: str,
    brief_block: str,
    cache: ScriptPassCache,
    midpoint_line_ids: Sequence[int] | None = None,
) -> str:
    system = build_improv_system_prompt(hosts, exemplar_seed=digest.session_id)
    transcript_words = sum(len(text.split()) for _, _, text in cleaned_turns)
    if transcript_words < PASS_A_SPLIT_MIN_WORDS:
        user_content = build_script_user_content(
            digest, cleaned_turns, roster_block, grounding, continuity_block, brief_block
        )
        return _call_pass_a_once(
            client,
            system=system,
            user_content=user_content,
            hosts=hosts,
            model=model,
            max_tokens=max_tokens,
            cache=cache,
        )

    shared_prefix, part1_user = build_split_script_user_contents(
        digest,
        cleaned_turns,
        roster_block,
        grounding,
        continuity_block,
        brief_block,
        midpoint_line_ids=midpoint_line_ids,
    )
    part1 = _call_pass_a_once(
        client,
        system=system,
        user_content=part1_user,
        hosts=hosts,
        model=model,
        max_tokens=max_tokens,
        cache=cache,
    )
    part1_lines = part1.splitlines()
    tail = "\n".join(part1_lines[-PASS_A_TAIL_LINES:])
    part2_user = build_part2_user_content(shared_prefix, tail)
    part2 = _call_pass_a_once(
        client,
        system=system,
        user_content=part2_user,
        hosts=hosts,
        model=model,
        max_tokens=max_tokens,
        cache=cache,
    )
    part2_lines = _dedupe_part2_seam(part1_lines, part2.splitlines())
    return "\n".join(part1_lines + part2_lines)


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
    midpoint_line_ids: Sequence[int] | None = None,
    title_context: str = "",
) -> Script:
    """Pass A (free-text recap transcript) → Pass B (structured dressing, no
    polishing) — the only script-generation path (0024 deleted the one-shot arm).

    Full sessions (``>= PASS_A_SPLIT_MIN_WORDS`` cleaned transcript words) split Pass A
    into two continuation calls sharing an identical input prefix (Part 1 through the
    session midpoint, snapped to the nearest brief moment boundary when available, Part 2
    from the midpoint to the end) so style attention resets halfway through and each output
    stays well inside the model's sweet spot. Every Pass A output is sanitized to drop
    unlabelled non-dialogue lines before Pass B.

    A long Pass A transcript is dressed in word-bounded SEGMENTS (`PASS_B_CHUNK_WORDS`):
    GLM's structured tool output stalls typesetting a full long-episode transcript at once,
    so each segment gets its own Pass B call and the turns are concatenated. Tag counts
    carry across segments and the final segment picks the episode title with earlier
    segment titles (and optional ``title_context``) in view. A short transcript is one
    segment — a single Pass B call, unchanged. A `brief_block` (0034 producer notes)
    replaces grounding + continuity.

    With a ``cache`` (`script_cache`), each pass is saved as it finishes and a pass whose
    request matches a saved one is not called again, so a retry resumes.

    ``model`` writes Pass A; ``dress_model`` (default: ``model``) typesets Pass B. They differ
    in production: Gemini 4 Neon writes the conversation, and GLM, which reliably makes the forced
    tool call, typesets it."""
    cache = cache or ScriptPassCache(None)
    transcript = _run_pass_a(
        client,
        digest,
        cleaned_turns,
        grounding,
        hosts,
        roster_block=roster_block,
        model=model,
        max_tokens=max_tokens,
        continuity_block=continuity_block,
        brief_block=brief_block,
        cache=cache,
        midpoint_line_ids=midpoint_line_ids,
    )
    resolved_title_context = title_context or (
        f"Episode synopsis: {digest.synopsis}" if digest.synopsis.strip() else ""
    )
    return dress_transcript(
        client,
        transcript,
        digest.session_id,
        hosts,
        model=dress_model or model,
        max_tokens=max_tokens,
        cache=cache,
        title_context=resolved_title_context,
    )


# Speaker ids in the current (three-host) roster, for callers that need to iterate them.
SPEAKERS: tuple[SpeakerId, ...] = ("A", "B", "C")


_TAG_SPAN_RE = re.compile(r"(\[[^\]]*\])")


def _correct_spoken_text(text: str, replacer: Callable[[str], str]) -> str:
    """Apply a `defs.kdl` replacer to spoken spans while leaving `[audio tags]` intact."""
    parts = _TAG_SPAN_RE.split(text)
    for i in range(0, len(parts), 2):
        seg = parts[i]
        core = seg.strip()
        if not core:
            continue
        lead = len(seg) - len(seg.lstrip())
        trail = len(seg) - len(seg.rstrip())
        fixed = replacer(core)
        parts[i] = seg[:lead] + fixed + (seg[len(seg) - trail :] if trail else "")
    return "".join(parts)


def apply_spelling_corrections(script: Script, replacer: Callable[[str], str]) -> Script:
    """Canonicalize proper-noun spelling across ``script`` turns and title using a
    `defs.kdl` replacer, preserving inline ``[audio tags]`` untouched."""
    title = replacer(script.title.strip()) if script.title.strip() else script.title
    turns = [
        t.model_copy(update={"text": _correct_spoken_text(t.text, replacer)}) for t in script.turns
    ]
    return script.model_copy(update={"title": title, "turns": turns})

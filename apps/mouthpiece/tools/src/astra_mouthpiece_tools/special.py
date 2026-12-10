"""Render a special episode (the roundtable or the tier list) from a run dir's script.

PAID + LIVE: copy ``script.json`` into ``episodes/<id>/`` with ``kind: "special"``, write a
digest carrying only the id, the public synopsis and the kind, synthesize the script with the
configured TTS provider, assemble ``<id>.episode.mp3``, and touch ``.last-rendered`` so the
linguist-commit path unit publishes it to the mouthpiece site. ``kind: "special"`` is what
every session-scoped reader skips on.
"""

from __future__ import annotations

from pathlib import Path

from astra_llm import LlmClient, TextRequest
from astra_mouthpiece.exemplar import render_spoken_exemplar
from astra_mouthpiece.hosts import load_hosts
from astra_mouthpiece.inputs import episodes_root
from astra_mouthpiece.models import HostConfig, Script, SessionDigest
from astra_mouthpiece.script import (
    DEFAULT_SCRIPT_MAX_TOKENS,
    dress_transcript,
    sanitize_pass_a_transcript,
)
from astra_mouthpiece.script_cache import ScriptPassCache, pass_key


def spoken_style_rules(hosts: HostConfig) -> str:
    """The Dec 1 Neon spoken-style, anti-shouting, and rhythm rules shared by specials."""
    c = hosts.c
    if c is None:
        raise ValueError("specials need three hosts (a, b, c) — see hosts.py")
    a, b = hosts.a.name, hosts.b.name
    exemplar = render_spoken_exemplar(a, b, c.name)
    return f"""Spoken, not written:
Voice actors read this aloud, so write off-the-cuff speech, not prose:
- Short turns and backchannels: most turns are one to three sentences (under ~35 words),
  and no turn runs past ~65 words. Break longer arguments across several short turns with
  reactions, questions, and brief one-to-three-word backchannels ("Mm.", "Yeah.",
  "Right.", "Oh god.") all the way through. Every turn must contain at least one real
  spoken word — never only a sound or pause.
- Natural disfluency: real people use casual fillers ("uh", "um", "like", "you know",
  "I mean"), false starts, and mid-air self-repairs — more in {a}'s stories, fewer in
  {b}'s. Include a couple of real cut-offs where a line breaks mid-word or mid-phrase on an
  em-dash and the next host jumps in.
- Plain spoken register, not podcast-essay prose: say lore and evidence fresh in a host's
  own words — never copy sentences from the notes, avoid media-criticism jargon
  ("worldbuilding tell", "character beat", "narrative payoff") and tidy essay antitheses.
- No shouting on the page: never write a whole word in capital letters for emphasis — the
  voice actors read capitals as shouting. Only real acronyms (HP, GM, NPC, DC) and tier
  letters (S, A, B, C, D) stay capitalized. Keep exclamation marks genuinely rare for all
  three hosts from the first line to the last; never use two exclamation marks or "?!".
- Write only speaker-labeled dialogue lines — never pause to count words or emit
  meta-commentary.

Example of the spoken rhythm (from an unrelated game — match this texture, not the topic):
{exemplar}"""


def run_special_script(
    client: LlmClient,
    *,
    episode_id: str,
    system: str,
    user_content: str,
    hosts: HostConfig,
    model: str | None = None,
    dress_model: str | None = None,
    max_tokens: int = DEFAULT_SCRIPT_MAX_TOKENS,
    cache: ScriptPassCache | None = None,
) -> tuple[str, Script]:
    """Pass A (cached + sanitized) → Pass B (cached dressing). Returns (Pass A text, Script)."""
    pass_cache = cache or ScriptPassCache(None)
    key = pass_key(
        "a", model=model, max_tokens=max_tokens, system=system, user_content=user_content
    )
    transcript = pass_cache.get_text(key)
    if transcript is None:
        req = TextRequest(user_content=user_content, system=system, max_tokens=max_tokens)
        if model is not None:
            req.model = model
        raw = client.call_text(req)
        transcript = sanitize_pass_a_transcript(raw, hosts)
        pass_cache.put_text(key, transcript)
    else:
        transcript = sanitize_pass_a_transcript(transcript, hosts)
    dress = dress_model or model
    script = dress_transcript(
        client,
        transcript,
        episode_id,
        hosts,
        model=dress,
        max_tokens=max_tokens,
        cache=pass_cache,
    )
    return transcript, script


def render_special(run_dir: Path, synopsis: str) -> str:
    """Render ``run_dir/script.json`` as a special; returns a one-line report to print."""
    # The Dagster module owns the provider/voice resolution; reuse it rather than fork it.
    from astra_lexicon import load_pronunciations
    from astra_mouthpiece.assemble import assemble_episode
    from astra_mouthpiece.assets import _voices
    from astra_mouthpiece.resources import default_tts
    from astra_mouthpiece.tts.synth import synthesize_script
    from astra_sessions import atomic_write_text

    script = Script.model_validate_json((run_dir / "script.json").read_text(encoding="utf-8"))
    script = script.model_copy(update={"kind": "special"})
    sid = script.session_id
    out = episodes_root() / sid
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_text(out / "script.json", script.model_dump_json(indent=2))
    # No clean pass, so no stats: a special's digest is its id, synopsis and kind.
    digest = SessionDigest(session_id=sid, synopsis=synopsis, kind="special")
    atomic_write_text(out / "digest.json", digest.model_dump_json(indent=2, exclude_none=True))
    pronunciations = load_pronunciations()
    manifest = synthesize_script(
        script,
        provider=default_tts().build(),
        voices=_voices(load_hosts()),
        out_dir=out,
        pronunciations=pronunciations,
    )
    atomic_write_text(out / "manifest.json", manifest.model_dump_json(indent=2))
    episode, _transcript = assemble_episode(manifest, script, out_dir=out)
    atomic_write_text(episodes_root() / ".last-rendered", sid)
    return f"rendered {episode} ({len(manifest.clips)} clips, {manifest.mode})"

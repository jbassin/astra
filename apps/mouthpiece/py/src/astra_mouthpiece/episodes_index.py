"""The cross-episode catalog — `episodes_index`.

mouthpiece-backend's per-session graph writes a flat tree under
``episodes_path/<session_id>/`` (script.json, digest.json, ``<id>.episode.mp3``,
``<id>.transcript.md``) but emits **no cross-episode index**. mouthpiece-frontend
needs one to build its grid + episode pages, so this asset globs the
session dirs and writes a single sorted **``episodes-index.json``** manifest.

This is the producer half of the producer/consumer split (with the
**transcript inlined** so the frontend is a pure single-artifact consumer).
The **backend owns** everything: id-parse, the sort (``astra_sessions.date_sort_key``),
the per-arc episode numbering, the arc display title (from
ontology-being ``campaign.name`` — Python is the ontology truth), the audio duration
(``ffprobe`` over the seeded mp3s), the cache-bust token, and the displayable
transcript (``strip_audio_tags`` over each turn + host names from ontology-being).
The frontend reads this one manifest and ports no helpers.

Ported faithfully from faerrin ``pkg/face/src/lib/episodes.ts`` (``parseId``,
``dateKey``, ``stripCampaignPrefix``, ``stripAudioTags``, the arc/episode
numbering and the arc-then-date sort). Two deliberate, documented refinements
over face (not silent cuts):

* **Episode numbering** ranks the *materialized* sessions in ``episodes_path``
  (face ranks every transcript in the corpus, rendered or not). They agree when
  an arc is fully rendered — the realistic case for the seeded corpus and the
  live pipeline; the asset has no need to reach into linguist's transcript dir.
* **Sort tiebreak.** face leaves equal-``dateKey`` ties (a recap shares its
  ``lastDate`` with that day's regular session) to filesystem ``readdir`` order
  — non-deterministic. We make the recap (the capstone) sort *after* a same-key
  regular session, realizing face's stated "sorts to the END of its arc" intent
  deterministically.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from astra_ontology.sessions import SessionOverrides
from astra_ontology_being import session_overrides
from astra_sessions import date_sort_key
from pydantic import BaseModel, ConfigDict, model_validator
from pydantic.alias_generators import to_camel

from .assemble import DEFAULT_CHUNK_GAP_MS, TIMINGS_FILENAME
from .models import RECAP_MARKER, EpisodeKind, kind_from_id, stored_kind
from .timings import (
    discover_clip_spans,
    estimate_turn_starts_ms,
    extract_chapters_from_brief,
    extract_wiki_links_from_brief,
)
from .tts.tags import strip_audio_tags as strip_audio_tags

EPISODE_SUFFIX = ".episode.mp3"
TRANSCRIPT_SUFFIX = ".transcript.md"
INDEX_FILENAME = "episodes-index.json"


# ── pure helpers (ported 1:1 from face `episodes.ts`) ────────────────────────


def parse_id(session_id: str) -> tuple[int, str, str]:
    """Split "NNN.arc-slug.YYYY-M-D" → (arc_no, slug, date) (port of `parseId`).

    The slug may not contain dots; the date is the final dotted segment (for a
    recap that final segment is the whole "<lastDate>-recap-of-<firstDate>" token, for a
    special "<latestDate>-special-<slug>"; `date_sort_key` reads only its leading date).
    """
    parts = session_id.split(".")
    arc_part = parts[0] if parts else ""
    arc_no = int(arc_part) if arc_part.lstrip("-").isdigit() else 0
    date = parts[-1] if parts else ""
    slug = ".".join(parts[1:-1]) if len(parts) > 2 else ""
    return arc_no, slug, date


def is_recap(session_id: str) -> bool:
    """Whether the id has the recap form. Readers decide on the stored ``kind`` instead
    (`stored_kind`); this is only the fallback for files without one."""
    return RECAP_MARKER in session_id


def episode_title(title: str, arc_title: str) -> str:
    """Strip a leading "<ArcTitle> — " campaign prefix (port of `stripCampaignPrefix`).

    Tolerant of em/en dash, colon, or hyphen separators; falls back to the full
    title when there is no such prefix.
    """
    t = title.strip()
    if not arc_title:
        return t
    if t.lower().startswith(arc_title.lower()):
        rest = re.sub(r"^\s*[—–:-]\s*", "", t[len(arc_title) :]).strip()
        if rest:
            return rest
    return t


def date_in_range(date: str, start: str, end: str) -> bool:
    """Inclusive date-range test on the "YYYY-M-D" form, via the numeric key."""
    k = date_sort_key(date)
    return date_sort_key(start) <= k <= date_sort_key(end)


def build_episode_numbers(
    session_ids: list[str], kinds: dict[str, EpisodeKind] | None = None
) -> dict[str, int]:
    """session_id → 1-based episode number, ranked by date within each arc.

    Only ``session`` episodes are numbered; a recap or special gets 0 (matches face's
    ``episodeNumbers.get(id) ?? 0`` for the synthetic id absent from the corpus). ``kinds``
    maps an id to its stored kind; an id it lacks gets `kind_from_id`.
    """
    kinds = kinds or {}
    by_arc: dict[str, list[tuple[int, str]]] = {}
    for sid in session_ids:
        if kinds.get(sid, kind_from_id(sid)) != "session":
            continue
        _, slug, date = parse_id(sid)
        by_arc.setdefault(slug, []).append((date_sort_key(date), sid))

    numbers: dict[str, int] = {}
    for entries in by_arc.values():
        for rank, (_, sid) in enumerate(sorted(entries), start=1):
            numbers[sid] = rank
    return {sid: numbers.get(sid, 0) for sid in session_ids}


# ── the manifest shape (camelCase on the wire for the TS consumer) ───────────


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class EpisodeHost(_CamelModel):
    """One host's display identity (voice ids stay TTS-only, not emitted)."""

    name: str
    persona: str


class TranscriptLine(_CamelModel):
    """One displayable transcript line — audio tags stripped, host name resolved.

    Inlined into the manifest so mouthpiece-frontend is a pure single-artifact
    consumer (it never re-reads script.json): the backend already owns the helpers
    (`strip_audio_tags`, host names from ontology-being), so the frontend ports none.
    """

    speaker: str
    name: str
    text: str
    #: Estimated start offset in the episode MP3 (ms), or None when audio is absent.
    start_ms: int | None = None


class EpisodeChapter(_CamelModel):
    """One episode chapter marker derived from the producer brief + audio timings."""

    title: str
    start_ms: int


class WikiLink(_CamelModel):
    """A verified Akasha wiki page mentioned in this episode's producer notes."""

    name: str
    page: str
    note: str = ""


class EpisodeEntry(_CamelModel):
    """One episode's catalog row — everything the grid + episode page need."""

    id: str
    #: ``session``, ``recap`` or ``special`` (`models.EpisodeKind`). A snapshot written
    #: before episode kinds were stored has none; it reads as `kind_from_id`.
    kind: EpisodeKind

    @model_validator(mode="before")
    @classmethod
    def default_kind(cls, data: Any) -> Any:
        if isinstance(data, dict) and "kind" not in data and isinstance(data.get("id"), str):
            return {**data, "kind": kind_from_id(data["id"])}
        return data

    arc_no: int
    arc_slug: str
    arc_title: str
    episode_no: int
    is_main: bool
    date: str
    date_sort_key: int
    title: str
    episode_title: str
    hosts: dict[str, EpisodeHost]
    synopsis: str
    duration_ms: int
    audio_bytes: int = 0
    has_audio: bool
    has_transcript: bool
    #: Cache-bust token for `mp3Url` (`size36-mtime36`); "" when no mp3 on disk.
    audio_version: str
    #: Chapter markers aligned from `brief.json` moments + clip timings (empty when none).
    chapters: list[EpisodeChapter] = []
    #: Verified Akasha wiki pages mentioned in `brief.json` lore notes.
    wiki_links: list[WikiLink] = []
    #: The roundtable transcript (speaker-attributed, audio-tags stripped).
    transcript: list[TranscriptLine]


class EpisodesIndex(_CamelModel):
    """The whole catalog: episodes sorted arc-then-date (recaps as arc capstones)."""

    episodes: list[EpisodeEntry]


# ── pure assembly ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SessionInput:
    """One discovered session's facts (the impure shell gathers these from disk)."""

    id: str
    title: str
    synopsis: str
    duration_ms: int
    has_audio: bool
    has_transcript: bool
    audio_version: str
    #: Raw script turns as (speaker, text) — build_index strips + resolves names.
    turns: tuple[tuple[str, str], ...] = ()
    #: This episode's OWN host block (from its script.json), so legacy three-host
    #: episodes keep their roster while new two-host ones carry theirs. Falls back to
    #: the shared ontology block when a script omits hosts (faerrin wire fixtures).
    hosts: dict[str, EpisodeHost] | None = None
    #: The stored kind (`stored_kind`); None means `kind_from_id`.
    kind: EpisodeKind | None = None
    #: Byte size of the assembled episode mp3 (0 when absent; used for RSS enclosures).
    audio_bytes: int = 0
    #: Per-turn start offsets in ms (same length as `turns`, or empty when unrendered).
    turn_starts_ms: tuple[int, ...] = ()
    #: Aligned chapter markers ``(title, start_ms)``.
    chapters: tuple[tuple[str, int], ...] = ()
    #: Verified Akasha wiki links ``(name, page, note)``.
    wiki_links: tuple[tuple[str, str, str], ...] = ()


def _dedup_by_id(sessions: list[SessionInput]) -> list[SessionInput]:
    """One entry per episode id, keeping the most complete (has audio, then more
    turns). The migrated back-catalog and a live pipeline render can both surface a
    given id (a historical seed dir + a date-keyed live dir) — live, which has the
    mp3 on disk + the fuller transcript, wins. Deterministic regardless of order."""
    best: dict[str, SessionInput] = {}
    for s in sessions:
        cur = best.get(s.id)
        if cur is None or (s.has_audio, len(s.turns)) > (cur.has_audio, len(cur.turns)):
            best[s.id] = s
    return list(best.values())


def build_index(
    sessions: list[SessionInput],
    *,
    arc_titles: dict[str, str],
    arc_main: dict[str, bool],
    hosts: dict[str, EpisodeHost],
) -> EpisodesIndex:
    """Assemble + sort the catalog (pure — the unit under test).

    `arc_titles`/`arc_main` map an arc slug → its ontology-being `campaign.name`
    / `campaign.main`; `hosts` is the shared ontology persona block, used as the
    fallback for any episode whose script omits its own hosts (each episode prefers
    its OWN stored block via `SessionInput.hosts`, so the two-host roster change
    leaves the legacy three-host episodes untouched). Sort: arc asc, then date asc,
    then the recap capstone or special after the session within a tie, then the id (so two
    specials on one date sort the same way every build). Duplicate ids (historical seed ∪ live)
    collapse to the most complete entry first.
    """
    sessions = _dedup_by_id(sessions)
    kinds = {s.id: s.kind or kind_from_id(s.id) for s in sessions}
    numbers = build_episode_numbers([s.id for s in sessions], kinds)
    entries: list[EpisodeEntry] = []
    for s in sessions:
        arc_no, slug, date = parse_id(s.id)
        arc_title = arc_titles.get(slug, slug)
        ep_hosts = s.hosts or hosts
        transcript = [
            TranscriptLine(
                speaker=speaker,
                name=ep_hosts[speaker].name if speaker in ep_hosts else speaker,
                text=strip_audio_tags(text),
                start_ms=s.turn_starts_ms[i] if i < len(s.turn_starts_ms) else None,
            )
            for i, (speaker, text) in enumerate(s.turns)
        ]
        entries.append(
            EpisodeEntry(
                id=s.id,
                kind=kinds[s.id],
                arc_no=arc_no,
                arc_slug=slug,
                arc_title=arc_title,
                episode_no=numbers[s.id],
                is_main=arc_main.get(slug, arc_no < 100),
                date=date,
                date_sort_key=date_sort_key(date),
                title=s.title,
                episode_title=episode_title(s.title, arc_title),
                hosts=ep_hosts,
                synopsis=strip_audio_tags(s.synopsis),
                duration_ms=s.duration_ms,
                audio_bytes=s.audio_bytes,
                has_audio=s.has_audio,
                has_transcript=s.has_transcript,
                audio_version=s.audio_version,
                chapters=[EpisodeChapter(title=t, start_ms=ms) for t, ms in s.chapters],
                wiki_links=[
                    WikiLink(name=name, page=page, note=note) for name, page, note in s.wiki_links
                ],
                transcript=transcript,
            )
        )
    entries.sort(key=lambda e: (e.arc_no, e.date_sort_key, e.kind != "session", e.id))
    return EpisodesIndex(episodes=entries)


# ── impure shell: read disk → SessionInput ───────────────────────────────────


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _audio_version(mp3: Path) -> str:
    """`size36-mtime36` cache-bust token (face's `audioVersion`); "" if absent."""
    try:
        st = mp3.stat()
    except OSError:
        return ""
    return f"{format(st.st_size, 'x')}-{format(int(st.st_mtime), 'x')}"


def _probe_duration_ms(mp3: Path) -> int:
    """Exact mp3 length via ffprobe; 0 if ffprobe is missing/failed or no file."""
    if not mp3.is_file():
        return 0
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(mp3)],
            capture_output=True,
            text=True,
            check=True,
        )
        seconds = float(json.loads(out.stdout).get("format", {}).get("duration", 0))
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, ValueError):
        return 0
    return round(seconds * 1000) if seconds > 0 else 0


def _episode_id(script: dict, fallback: str) -> str:
    """The true episode id from the script, falling back to the dir name.

    The pipeline keys its Dagster partition (and thus the on-disk dir) by **date**
    (`episodes/2026-6-22/`), but `assemble_episode` names the audio/transcript by the
    **episode id** (`000.through-a-song-darkly.2026-6-22.episode.mp3`). Taking the id
    from the script — not the dir — lets discovery key on the stable episode identity
    over both the date-keyed live dirs and the id-keyed golden/seed layout, and find
    `<id>.episode.mp3` either way. The id lives under `session_id` (astra model dump)
    or `sessionId` (faerrin wire fixtures); the dir name is the last-resort fallback.
    """
    sid = script.get("session_id") or script.get("sessionId")
    return sid if isinstance(sid, str) and sid else fallback


def _audio_bytes(mp3: Path) -> int:
    try:
        return mp3.stat().st_size
    except OSError:
        return 0


def discover_sessions(
    out_root: Path, overrides: SessionOverrides | None = None
) -> list[SessionInput]:
    """Glob `out_root/<dir>/script.json` → SessionInput (skip a script-less dir).

    The session id comes from the script (`_episode_id`), NOT the dir name, so a
    date-keyed live dir and an id-keyed golden dir both resolve to the real episode
    id and find their `<id>.episode.mp3`. `title`/`synopsis` are read by their
    format-stable keys (faerrin camelCase and astra snake_case both use
    `title`/`synopsis`), so no model parsing is needed. A `sessions.kdl` entry for the
    episode (``overrides``, default ontology-being's file) replaces its ``kind`` and
    ``title``.
    """
    overrides = overrides if overrides is not None else session_overrides()
    sessions: list[SessionInput] = []
    for script_path in sorted(out_root.glob("*/script.json")):
        script = _read_json(script_path)
        if script is None or not isinstance(script.get("title"), str):
            continue
        session_dir = script_path.parent
        sid = _episode_id(script, session_dir.name)
        digest = _read_json(session_dir / "digest.json") or {}
        synopsis = digest.get("synopsis")
        mp3 = session_dir / f"{sid}{EPISODE_SUFFIX}"
        transcript = session_dir / f"{sid}{TRANSCRIPT_SUFFIX}"
        override = overrides.for_episode(sid)
        turns = _read_turns(script)
        duration_ms = _probe_duration_ms(mp3)
        clip_spans = (
            discover_clip_spans(
                session_dir,
                turns,
                probe_duration_ms=_probe_duration_ms,
                timings_filename=TIMINGS_FILENAME,
                default_dialogue_gap_ms=DEFAULT_CHUNK_GAP_MS,
            )
            if duration_ms > 0
            else None
        )
        turn_starts = tuple(
            estimate_turn_starts_ms(turns, total_ms=duration_ms, clip_spans=clip_spans)
        )
        brief = _read_json(session_dir / "brief.json")
        chapters = (
            tuple(extract_chapters_from_brief(brief, turns, turn_starts))
            if isinstance(brief, dict) and turn_starts
            else ()
        )
        wiki_links = tuple(extract_wiki_links_from_brief(brief)) if isinstance(brief, dict) else ()
        sessions.append(
            SessionInput(
                id=sid,
                title=override.title if override and override.title else script["title"],
                synopsis=synopsis if isinstance(synopsis, str) else "",
                duration_ms=duration_ms,
                audio_bytes=_audio_bytes(mp3),
                has_audio=mp3.is_file(),
                has_transcript=transcript.is_file(),
                audio_version=_audio_version(mp3),
                turns=turns,
                hosts=_read_hosts(script),
                kind=stored_kind(script, sid, overrides),
                turn_starts_ms=turn_starts,
                chapters=chapters,
                wiki_links=wiki_links,
            )
        )
    return sessions


def _read_hosts(script: dict) -> dict[str, EpisodeHost] | None:
    """The episode's own host block, normalized to speaker ids. Handles both the
    faerrin wire shape (keys ``A``/``B``/``C``) and astra's model dump (keys
    ``a``/``b``/``c``, with a null ``c`` on a two-host episode). Returns None when the
    script carries no hosts, so build_index falls back to the shared ontology block."""
    raw = script.get("hosts")
    if not isinstance(raw, dict):
        return None
    out: dict[str, EpisodeHost] = {}
    for key, val in raw.items():
        speaker = key.upper() if isinstance(key, str) else ""
        if speaker not in ("A", "B", "C") or not isinstance(val, dict):
            continue
        name = val.get("name")
        if not isinstance(name, str) or not name:
            continue
        persona = val.get("persona")
        out[speaker] = EpisodeHost(name=name, persona=persona if isinstance(persona, str) else "")
    return out or None


def _read_turns(script: dict) -> tuple[tuple[str, str], ...]:
    """`script["turns"]` → ((speaker, text), …); format-stable across the faerrin
    wire fixtures and astra's model dump (both key on `turns`/`speaker`/`text`)."""
    raw = script.get("turns")
    if not isinstance(raw, list):
        return ()
    out: list[tuple[str, str]] = [
        (t["speaker"], t["text"])
        for t in raw
        if isinstance(t, dict)
        and isinstance(t.get("speaker"), str)
        and isinstance(t.get("text"), str)
    ]
    return tuple(out)

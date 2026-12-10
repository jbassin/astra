"""Pure audio timing, chapter alignment, and wiki-link extraction helpers.

Computes per-turn ``start_ms`` timestamps from clip durations + turn groupings (or
proportionally from total audio duration for legacy episodes without clips), aligns
``brief.json`` moments onto the timed transcript to produce episode chapters, and
extracts verified Akasha wiki links from ``brief.json`` lore notes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .models import ScriptTurn
from .tts.dialogue import DEFAULT_DIALOGUE_BUDGET, chunk_turns
from .tts.tags import strip_audio_tags

_WORD_RE = re.compile(r"[a-z0-9']+")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "about",
        "after",
        "again",
        "against",
        "almost",
        "already",
        "also",
        "always",
        "another",
        "around",
        "because",
        "been",
        "before",
        "being",
        "between",
        "both",
        "could",
        "does",
        "doing",
        "done",
        "down",
        "during",
        "each",
        "even",
        "ever",
        "every",
        "from",
        "goes",
        "going",
        "gone",
        "good",
        "have",
        "having",
        "here",
        "into",
        "just",
        "keep",
        "kind",
        "know",
        "knows",
        "like",
        "little",
        "long",
        "look",
        "made",
        "make",
        "many",
        "maybe",
        "more",
        "most",
        "much",
        "must",
        "never",
        "next",
        "only",
        "other",
        "over",
        "part",
        "party",
        "people",
        "players",
        "really",
        "right",
        "said",
        "same",
        "says",
        "session",
        "should",
        "show",
        "some",
        "something",
        "still",
        "such",
        "table",
        "take",
        "talk",
        "telling",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "things",
        "think",
        "this",
        "those",
        "through",
        "time",
        "told",
        "tonight",
        "very",
        "want",
        "well",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "whole",
        "will",
        "with",
        "would",
        "yeah",
        "your",
    }
)

#: Minimum separation between two placed chapters (ms) so overlapping moments collapse cleanly.
MIN_CHAPTER_GAP_MS = 15_000


def _spoken_weight(text: str) -> int:
    """Word weight of a turn for proportional timing interpolation (at least 1)."""
    words = strip_audio_tags(text).split()
    return max(1, len(words))


def reconstruct_turn_groups(
    turns: Sequence[tuple[str, str]],
    clip_count: int,
    *,
    mode: str = "dialogue",
    budget: int = DEFAULT_DIALOGUE_BUDGET,
) -> list[list[int]]:
    """Reconstruct 0-based turn index groups per clip when a legacy manifest lacks
    ``turn_indices``. Always returns ``clip_count`` groups (some may be empty if
    ``clip_count`` exceeds the speakable turn count)."""
    if clip_count <= 0:
        return []
    speakable: list[tuple[int, str, str]] = [
        (i, speaker, text)
        for i, (speaker, text) in enumerate(turns)
        if strip_audio_tags(text).strip()
    ]
    if not speakable:
        return [[] for _ in range(clip_count)]

    if mode == "turns" and len(speakable) == clip_count:
        return [[i] for i, _, _ in speakable]

    if mode == "dialogue":
        # Try exact dialogue chunking first (matches when turns were chunked with the
        # standard budget and no IPA expansion crossed a boundary).
        fake_turns = [ScriptTurn(speaker="A", text=text) for _, _, text in speakable]
        chunks = chunk_turns(fake_turns, budget=budget)
        if len(chunks) == clip_count:
            groups: list[list[int]] = []
            cursor = 0
            for chunk in chunks:
                groups.append([speakable[j][0] for j in range(cursor, cursor + len(chunk))])
                cursor += len(chunk)
            return groups

    # Fallback: partition speakable turns across `clip_count` buckets by character length.
    weights = [max(1, len(text)) for _, _, text in speakable]
    total = sum(weights)
    groups = [[] for _ in range(clip_count)]
    cum = 0
    for (turn_idx, _, _), w in zip(speakable, weights, strict=True):
        bucket = min(clip_count - 1, int((cum / total) * clip_count))
        groups[bucket].append(turn_idx)
        cum += w
    return groups


def build_clip_spans(
    clip_durations_ms: Sequence[int],
    gaps_ms: Sequence[int],
    turn_groups: Sequence[Sequence[int]],
) -> list[tuple[int, int, list[int]]]:
    """Turn per-clip durations + inter-clip gaps + turn groups into
    ``(start_ms, duration_ms, turn_indices)`` spans."""
    spans: list[tuple[int, int, list[int]]] = []
    cursor = 0
    for i, dur in enumerate(clip_durations_ms):
        group = list(turn_groups[i]) if i < len(turn_groups) else []
        spans.append((cursor, max(0, dur), group))
        cursor += max(0, dur)
        if i < len(gaps_ms):
            cursor += max(0, gaps_ms[i])
    return spans


def estimate_turn_starts_ms(
    turns: Sequence[tuple[str, str]],
    *,
    total_ms: int,
    clip_spans: Sequence[tuple[int, int, Sequence[int]]] | None = None,
) -> list[int]:
    """Estimate a ``start_ms`` timestamp for every turn in ``turns``.

    Returns an empty list when ``turns`` is empty or ``total_ms <= 0`` (e.g. unrendered
    episodes/fixtures). When ``clip_spans`` are supplied, each clip anchors its turns'
    window and turns inside a clip are distributed proportionally by spoken word count.
    """
    n = len(turns)
    if n == 0 or total_ms <= 0:
        return []

    if clip_spans:
        starts: list[int | None] = [None] * n
        for clip_start, clip_dur, indices in clip_spans:
            valid = [idx for idx in indices if 0 <= idx < n]
            if not valid:
                continue
            weights = [_spoken_weight(turns[idx][1]) for idx in valid]
            total_w = sum(weights)
            acc = 0
            for idx, w in zip(valid, weights, strict=True):
                offset = round(clip_dur * (acc / total_w)) if total_w > 0 else 0
                starts[idx] = clip_start + offset
                acc += w
        if any(s is not None for s in starts):
            # Fill any unmapped turns (e.g. skipped tag-only turns) from their neighbour.
            last = 0
            filled: list[int] = []
            for s in starts:
                if s is None:
                    filled.append(last)
                else:
                    last = s
                    filled.append(s)
            return [min(total_ms, max(0, v)) for v in filled]

    # Proportional fallback across the whole episode when no clip spans exist.
    weights = [_spoken_weight(text) for _, text in turns]
    total_w = sum(weights)
    out: list[int] = []
    acc = 0
    for w in weights:
        out.append(min(total_ms, round(total_ms * (acc / total_w))))
        acc += w
    return out


def _content_tokens(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) >= 4 and w not in _STOPWORDS}


def _rolling_window_tokens(turn_tokens: Sequence[set[str]]) -> list[set[str]]:
    """Union content tokens across each 3-turn rolling window."""
    n = len(turn_tokens)
    return [set().union(*turn_tokens[i : min(n, i + 3)]) for i in range(n)]


def _match_moment_turn(
    query: set[str],
    turn_tokens: Sequence[set[str]],
    window_tokens: Sequence[set[str]],
) -> int | None:
    """Return the first matching turn index for ``query`` in the highest-scoring window."""
    if not query:
        return None
    best_idx, best_score = -1, 0
    for i, wtoks in enumerate(window_tokens):
        overlap = len(query & wtoks)
        if overlap > best_score:
            best_idx, best_score = i, overlap
    min_hits = 1 if len(query) == 1 else 2
    if best_idx < 0 or best_score < min_hits:
        return None
    for k in range(best_idx, min(len(turn_tokens), best_idx + 3)):
        if query & turn_tokens[k]:
            return k
    return best_idx


def extract_chapters_from_brief(
    brief_data: Mapping[str, object],
    turns: Sequence[tuple[str, str]],
    turn_starts_ms: Sequence[int],
) -> list[tuple[str, int]]:
    """Match ``brief.json`` moments onto the timed transcript → ``[(title, start_ms), ...]``.

    Scores each moment against rolling 3-turn windows of the transcript by shared content
    tokens (favoring the earliest strong match so chapter markers land where the hosts
    introduce a topic). Returns chapters sorted by ``start_ms``, dropping weak or
    overlapping matches.
    """
    moments = brief_data.get("moments")
    if not isinstance(moments, list) or not turns or len(turn_starts_ms) != len(turns):
        return []

    turn_tokens = [_content_tokens(strip_audio_tags(text)) for _, text in turns]
    window_tokens = _rolling_window_tokens(turn_tokens)

    placed: list[tuple[int, str]] = []
    for raw in moments:
        if not isinstance(raw, Mapping):
            continue
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        anchor = raw.get("anchor") if isinstance(raw.get("anchor"), str) else ""
        landing = _match_moment_turn(
            _content_tokens(f"{title} {anchor}"), turn_tokens, window_tokens
        )
        if landing is not None:
            placed.append((turn_starts_ms[landing], title.strip()))

    placed.sort(key=lambda item: item[0])
    chapters: list[tuple[str, int]] = []
    for start_ms, title in placed:
        if chapters and start_ms - chapters[-1][1] < MIN_CHAPTER_GAP_MS:
            continue
        chapters.append((title, start_ms))
    return chapters


def extract_wiki_links_from_brief(brief_data: Mapping[str, object]) -> list[tuple[str, str, str]]:
    """Extract unique verified wiki links ``(name, page, note)`` from ``brief.json`` lore."""
    lore = brief_data.get("lore")
    if not isinstance(lore, list):
        return []
    seen_pages: set[str] = set()
    links: list[tuple[str, str, str]] = []
    for item in lore:
        if not isinstance(item, Mapping):
            continue
        name = item.get("name")
        page = item.get("page")
        note = item.get("note")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(page, str) or not page.strip():
            continue
        clean_page = page.strip()
        if clean_page in seen_pages:
            continue
        seen_pages.add(clean_page)
        links.append((name.strip(), clean_page, note.strip() if isinstance(note, str) else ""))
    return links


def _read_json_dict(path: Path) -> dict[str, object] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _stored_timings(
    timings: dict[str, object] | None, clip_count: int
) -> tuple[list[int] | None, list[int] | None]:
    if timings is None:
        return None, None
    durs = timings.get("clip_durations_ms")
    if not (
        isinstance(durs, list)
        and len(durs) == clip_count
        and all(isinstance(d, int) and d > 0 for d in durs)
    ):
        return None, None
    gaps = timings.get("gaps_ms")
    valid_gaps = (
        [g for g in gaps if isinstance(g, int)]
        if isinstance(gaps, list) and all(isinstance(g, int) for g in gaps)
        else None
    )
    return [d for d in durs if isinstance(d, int)], valid_gaps


def _stored_turn_groups(raw_clips: Sequence[object]) -> list[list[int]] | None:
    groups: list[list[int]] = []
    for clip in raw_clips:
        ti = clip.get("turn_indices") if isinstance(clip, dict) else None
        if not (isinstance(ti, list) and all(isinstance(x, int) for x in ti)):
            return None
        groups.append([x for x in ti if isinstance(x, int)])
    return groups


def discover_clip_spans(
    session_dir: Path,
    turns: Sequence[tuple[str, str]],
    *,
    probe_duration_ms: Callable[[Path], int],
    timings_filename: str = "timings.json",
    default_dialogue_gap_ms: int = 300,
) -> list[tuple[int, int, list[int]]] | None:
    """Compute clip ``(start_ms, duration_ms, turn_indices)`` spans from ``manifest.json``
    and ``timings.json`` (falling back to probing clips on disk when ``timings.json`` is
    absent). Returns None when no manifest or usable clip durations exist."""
    manifest = _read_json_dict(session_dir / "manifest.json")
    if manifest is None:
        return None
    raw_clips = manifest.get("clips")
    if not isinstance(raw_clips, list) or not raw_clips:
        return None
    raw_mode = manifest.get("mode")
    mode = raw_mode if isinstance(raw_mode, str) else "dialogue"

    clip_durations, gaps_ms = _stored_timings(
        _read_json_dict(session_dir / timings_filename), len(raw_clips)
    )
    if clip_durations is None:
        probed: list[int] = []
        for clip in raw_clips:
            clip_rel = clip.get("path") if isinstance(clip, Mapping) else None
            if not isinstance(clip_rel, str):
                return None
            dur = probe_duration_ms(session_dir / clip_rel)
            if dur <= 0:
                return None
            probed.append(dur)
        clip_durations = probed

    if gaps_ms is None:
        gap = default_dialogue_gap_ms if mode == "dialogue" else 300
        gaps_ms = [gap] * max(0, len(clip_durations) - 1)

    turn_groups = _stored_turn_groups(raw_clips) or reconstruct_turn_groups(
        turns, len(clip_durations), mode=mode
    )
    return build_clip_spans(clip_durations, gaps_ms, turn_groups)

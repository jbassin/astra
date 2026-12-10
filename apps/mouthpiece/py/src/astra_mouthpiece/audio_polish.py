"""Audio polish helpers for Stage 5 assembly: two-pass EBU R128 loudnorm, subtle pink-noise
room-tone gaps, and boundary-aware dialogue chunk spacing.

Kept separate from ``assemble.py`` so each module stays compact and pure-testable.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from .models import AudioManifest, Script
from .tts.dialogue import boundary_penalty

#: EBU R128 podcast loudness target.
LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"

#: Ultra-short edge micro-fades for dialogue chunks (eliminates seam clicks without clipping).
DIALOGUE_FADE_IN_MS = 10
DIALOGUE_FADE_OUT_MS = 25
DEFAULT_CHUNK_GAP_MS = 300
TIGHT_CHUNK_GAP_MS = 120
TOPIC_CHUNK_GAP_MS = 450
#: Subtle pink-noise room-tone amplitude (~-68 dB) so dialogue gaps never drop to digital zero.
ROOM_TONE_AMPLITUDE = 0.0004

_BASE = ["ffmpeg", "-hide_banner", "-y"]
_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


@dataclass(frozen=True, slots=True)
class LoudnormStats:
    """First-pass EBU R128 measurements for linear second-pass ``loudnorm``."""

    input_i: str
    input_tp: str
    input_lra: str
    input_thresh: str
    target_offset: str


def parse_loudnorm_stats(stderr: str) -> LoudnormStats | None:
    """Parse ffmpeg's ``loudnorm=...:print_format=json`` stderr block into finite stats.

    Returns None when stderr contains no JSON block (e.g. a stub runner) or when any
    measurement is non-finite (e.g. silent mock audio → ``-inf``/``inf``).
    """
    matches = _LOUDNORM_JSON_RE.findall(stderr)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
        fields = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        values: dict[str, str] = {}
        for key in fields:
            raw = str(data[key]).strip()
            if not math.isfinite(float(raw)):
                return None
            values[key] = raw
    except (ValueError, KeyError, TypeError):
        return None
    return LoudnormStats(**values)


def build_loudnorm_filter(stats: LoudnormStats | None = None) -> str:
    """Return a linear two-pass ``loudnorm`` filter when ``stats`` exist, else single-pass."""
    if stats is None:
        return LOUDNORM
    return (
        f"{LOUDNORM}:measured_I={stats.input_i}:measured_TP={stats.input_tp}"
        f":measured_LRA={stats.input_lra}:measured_thresh={stats.input_thresh}"
        f":offset={stats.target_offset}:linear=true"
    )


def loudnorm_measure_args(list_path: str, null_sink: str = "-") -> list[str]:
    """ffmpeg argv: first-pass loudness measurement (prints JSON to stderr, writes nothing)."""
    return [
        *_BASE, "-f", "concat", "-safe", "0", "-i", list_path,
        "-af", f"{LOUDNORM}:print_format=json", "-f", "null", null_sink,
    ]  # fmt: skip


def make_room_tone_args(
    path: str,
    ms: int,
    sample_rate: int,
    channels: int,
    codec_args: list[str],
    *,
    amplitude: float = ROOM_TONE_AMPLITUDE,
) -> list[str]:
    """ffmpeg argv generating an ultra-quiet pink-noise room-tone gap (~-68 dB) with tiny
    edge fades so dialogue chunk joins never drop to harsh digital zero in headphones."""
    dur_s = max(0.02, ms / 1000.0)
    fade_s = min(0.005, dur_s / 4.0)
    fade_out_st = max(0.0, dur_s - fade_s)
    src = f"anoisesrc=color=pink:sample_rate={sample_rate}:amplitude={amplitude:g}:d={dur_s:.3f}"
    af = f"afade=t=in:st=0:d={fade_s:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade_s:.3f}"
    return [
        *_BASE, "-f", "lavfi", "-i", src, "-af", af,
        "-ac", str(channels), "-ar", str(sample_rate), *codec_args, path,
    ]  # fmt: skip


def compute_dialogue_gaps(
    manifest: AudioManifest,
    script: Script,
    *,
    default_gap_ms: int = DEFAULT_CHUNK_GAP_MS,
    tight_gap_ms: int = TIGHT_CHUNK_GAP_MS,
    topic_gap_ms: int = TOPIC_CHUNK_GAP_MS,
) -> list[int]:
    """Per-seam gap durations (ms) between consecutive dialogue chunks.

    Uses the seam turns' :func:`boundary_penalty` when ``turn_indices`` are recorded on
    both clips: tight (`tight_gap_ms`) if a seam fell on a cut-off/question, breathing
    pause (`topic_gap_ms`) on a clean sentence end into a substantive new thought, and
    `default_gap_ms` otherwise.
    """
    n_clips = len(manifest.clips)
    if n_clips <= 1:
        return []
    n_turns = len(script.turns)
    gaps: list[int] = []
    for i in range(n_clips - 1):
        left = manifest.clips[i].turn_indices
        right = manifest.clips[i + 1].turn_indices
        if left and right and 0 <= left[-1] < n_turns and 0 <= right[0] < n_turns:
            penalty = boundary_penalty(script.turns[left[-1]], script.turns[right[0]])
            if penalty >= 50:
                gaps.append(tight_gap_ms)
            elif penalty < 0:
                gaps.append(topic_gap_ms)
            else:
                gaps.append(default_gap_ms)
        else:
            gaps.append(default_gap_ms)
    return gaps

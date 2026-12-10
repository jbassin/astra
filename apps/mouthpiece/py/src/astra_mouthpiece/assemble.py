"""Stage 5 — assemble: clips → one normalized `episode.mp3` + `transcript.md`
(ported from caster `assemble/`). The arg-builders + gap/concat/transcript logic
are PURE (unit-testable without ffmpeg on PATH, like scribe `audio.py`); the
`run_ffmpeg` subprocess seam is injected. "turns" mode = jittered faded per-turn
silence; "dialogue" mode = micro-faded chunks + boundary-aware room-tone gaps.
Both apply two-pass linear EBU R128 loudnorm (with single-pass fallback).
"""

from __future__ import annotations

import json
import random
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from astra_sessions import atomic_write_text

from .audio_polish import (
    DEFAULT_CHUNK_GAP_MS as DEFAULT_CHUNK_GAP_MS,
)
from .audio_polish import (
    DIALOGUE_FADE_IN_MS as DIALOGUE_FADE_IN_MS,
)
from .audio_polish import (
    DIALOGUE_FADE_OUT_MS as DIALOGUE_FADE_OUT_MS,
)
from .audio_polish import (
    LOUDNORM as LOUDNORM,
)
from .audio_polish import (
    ROOM_TONE_AMPLITUDE as ROOM_TONE_AMPLITUDE,
)
from .audio_polish import (
    TIGHT_CHUNK_GAP_MS as TIGHT_CHUNK_GAP_MS,
)
from .audio_polish import (
    TOPIC_CHUNK_GAP_MS as TOPIC_CHUNK_GAP_MS,
)
from .audio_polish import (
    LoudnormStats as LoudnormStats,
)
from .audio_polish import (
    build_loudnorm_filter as build_loudnorm_filter,
)
from .audio_polish import (
    compute_dialogue_gaps as compute_dialogue_gaps,
)
from .audio_polish import (
    loudnorm_measure_args as loudnorm_measure_args,
)
from .audio_polish import (
    make_room_tone_args as _make_room_tone_args,
)
from .audio_polish import (
    parse_loudnorm_stats as parse_loudnorm_stats,
)
from .models import AudioManifest, Script, SpeakerId
from .timings import (
    build_clip_spans,
    estimate_turn_starts_ms,
    extract_chapters_from_brief,
    reconstruct_turn_groups,
)

#: Sidecar file written alongside `manifest.json` holding exact ffprobe clip durations + gaps.
TIMINGS_FILENAME = "timings.json"

DEFAULT_BED_GAIN = 0.22
DEFAULT_FADE_IN_MS = 10
DEFAULT_FADE_OUT_MS = 80

_BASE = ["ffmpeg", "-hide_banner", "-y"]


@dataclass(slots=True)
class AudioParams:
    sample_rate: int
    channels: int
    codec: str


@dataclass(slots=True)
class BedOptions:
    path: str
    gain: float
    total_ms: int
    start_offset_sec: float = 0.0


# ── ffmpeg arg-builders (pure) ───────────────────────────────────────────────


def probe_args(path: str) -> list[str]:
    """ffprobe argv that prints a clip's audio stream params and duration as JSON."""
    return [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels,codec_name:format=duration",
        "-of", "json", path,
    ]  # fmt: skip


def parse_duration_ms(stdout: str) -> int:
    """Parse ffprobe JSON ``format.duration`` → milliseconds (0 when absent/unparseable)."""
    try:
        seconds = float(json.loads(stdout).get("format", {}).get("duration", 0))
    except (ValueError, TypeError, AttributeError):
        return 0
    return round(seconds * 1000) if seconds > 0 else 0


def _escape_ffmeta(value: str) -> str:
    """Escape special FFMETADATA characters (`\\`, `=`, `;`, `#`, newlines)."""
    return (
        value.replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
    )


def build_ffmetadata(chapters: Sequence[tuple[str, int]], total_ms: int) -> str:
    """Render FFMETADATA1 chapter blocks for ffmpeg `-f ffmetadata` embedding."""
    ordered = sorted(
        ((title, max(0, min(total_ms, start_ms))) for title, start_ms in chapters),
        key=lambda c: c[1],
    )
    lines = [";FFMETADATA1"]
    for i, (title, start_ms) in enumerate(ordered):
        next_start = ordered[i + 1][1] if i + 1 < len(ordered) else total_ms
        end_ms = max(start_ms + 1, next_start)
        lines.extend(
            [
                "",
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={_escape_ffmeta(title)}",
            ]
        )
    return "\n".join(lines) + "\n"


def parse_probe(stdout: str) -> AudioParams:
    """Parse ffprobe JSON → AudioParams (with faerrin's defaults)."""
    streams = json.loads(stdout).get("streams") or [{}]
    s = streams[0]
    return AudioParams(
        sample_rate=int(s.get("sample_rate") or 24000),
        channels=int(s.get("channels") or 1),
        codec=s["codec_name"] if isinstance(s.get("codec_name"), str) else "mp3",
    )


def _codec_args(fmt: str, bitrate: str = "128k") -> list[str]:
    return ["-c:a", "libmp3lame", "-b:a", bitrate] if fmt == "mp3" else ["-c:a", "pcm_s16le"]


def make_silence_args(path: str, ms: int, params: AudioParams, fmt: str) -> list[str]:
    """ffmpeg argv generating a silence clip matching `params`, in `fmt`."""
    seconds = f"{ms / 1000:.3f}"
    layout = "mono" if params.channels == 1 else "stereo"
    src = f"anullsrc=channel_layout={layout}:sample_rate={params.sample_rate}"
    return [
        *_BASE, "-f", "lavfi", "-i", src, "-t", seconds,
        "-ac", str(params.channels), "-ar", str(params.sample_rate),
        *_codec_args(fmt, "48k"), path,
    ]  # fmt: skip


def make_room_tone_args(
    path: str,
    ms: int,
    params: AudioParams,
    fmt: str,
    *,
    amplitude: float = ROOM_TONE_AMPLITUDE,
) -> list[str]:
    """ffmpeg argv generating an ultra-quiet pink-noise room-tone gap matching `params`."""
    return _make_room_tone_args(
        path, ms, params.sample_rate, params.channels, _codec_args(fmt, "48k"), amplitude=amplitude
    )


def fade_args(
    src: str, dst: str, params: AudioParams, fmt: str, fade_in_ms: int, fade_out_ms: int
) -> list[str]:
    """ffmpeg argv: copy a clip with a short fade-in/out (out-fade via areverse)."""
    in_sec = f"{fade_in_ms / 1000:.3f}"
    out_sec = f"{fade_out_ms / 1000:.3f}"
    af = f"areverse,afade=t=in:st=0:d={out_sec},areverse,afade=t=in:st=0:d={in_sec}"
    return [
        *_BASE, "-i", src, "-af", af,
        "-ac", str(params.channels), "-ar", str(params.sample_rate), *_codec_args(fmt), dst,
    ]  # fmt: skip


def bed_filter(bed: BedOptions, loudnorm_stats: LoudnormStats | None = None) -> str:
    """filter_complex mixing a low ambient bed UNDER the loudnorm'd dialogue."""
    fade_out_start = f"{max(0.0, bed.total_ms / 1000 - 3):.3f}"
    ln = build_loudnorm_filter(loudnorm_stats)
    return (
        f"[0:a]{ln},aresample=44100,aformat=channel_layouts=stereo[spx];"
        f"[1:a]aresample=44100,aformat=channel_layouts=stereo,volume={bed.gain},"
        f"afade=t=in:st=0:d=2,afade=t=out:st={fade_out_start}:d=3[bed];"
        f"[spx][bed]amix=inputs=2:duration=first:normalize=0[mix];"
        f"[mix]alimiter=limit=0.85[out]"
    )


def concat_loudnorm_args(
    list_path: str,
    out_path: str,
    bed: BedOptions | None = None,
    metadata_path: str | None = None,
    loudnorm_stats: LoudnormStats | None = None,
) -> list[str]:
    """ffmpeg argv: concat the list + EBU R128 loudnorm → 128 kbps mp3 (bed + chapters optional)."""
    ln = build_loudnorm_filter(loudnorm_stats)
    if bed is None:
        meta = (
            ["-f", "ffmetadata", "-i", metadata_path, "-map_metadata", "1"] if metadata_path else []
        )
        return [
            *_BASE, "-f", "concat", "-safe", "0", "-i", list_path, *meta,
            "-af", ln, "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", out_path,
        ]  # fmt: skip
    off = f"{bed.start_offset_sec:.3f}"
    meta = ["-f", "ffmetadata", "-i", metadata_path, "-map_metadata", "2"] if metadata_path else []
    return [
        *_BASE, "-f", "concat", "-safe", "0", "-i", list_path, "-ss", off, "-i", bed.path, *meta,
        "-filter_complex", bed_filter(bed, loudnorm_stats), "-map", "[out]",
        "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", out_path,
    ]  # fmt: skip


# ── gaps + concat list (pure) ────────────────────────────────────────────────


@dataclass(slots=True)
class GapOptions:
    within_ms: int = 200
    change_ms: int = 400
    jitter_ms: int = 100
    quantize_ms: int = 50
    min_ms: int = 100
    max_ms: int = 800


DEFAULT_GAP_OPTIONS = GapOptions()


def compute_gaps(
    speakers: list[SpeakerId],
    opts: GapOptions = DEFAULT_GAP_OPTIONS,
    rng: Callable[[], float] | None = None,
) -> list[int]:
    """Inter-turn gap (ms) after each turn except the last — shorter within a
    speaker's run, longer on a change, with quantized jitter. `rng` injectable."""
    roll = rng if rng is not None else random.random
    gaps: list[int] = []
    for i in range(len(speakers) - 1):
        changed = speakers[i + 1] != speakers[i]
        base = opts.change_ms if changed else opts.within_ms
        jitter = (roll() * 2 - 1) * opts.jitter_ms
        quantized = round((base + jitter) / opts.quantize_ms) * opts.quantize_ms
        gaps.append(max(opts.min_ms, min(opts.max_ms, quantized)))
    return gaps


def _esc(path: str) -> str:
    return path.replace("'", "'\\''")


def build_concat_list(
    clip_paths: list[str], gap_ms: list[int], silence_path: Callable[[int], str]
) -> str:
    """ffmpeg concat-demuxer list interleaving clips with silence segments."""
    lines: list[str] = []
    for i, clip in enumerate(clip_paths):
        lines.append(f"file '{_esc(clip)}'")
        if i < len(gap_ms):
            lines.append(f"file '{_esc(silence_path(gap_ms[i]))}'")
    return "\n".join(lines) + "\n"


# ── transcript (pure) ────────────────────────────────────────────────────────


_SEAT_C_ROLES = {"Pip": "the Instigator", "Nell": "the Newcomer"}


def render_transcript(script: Script) -> str:
    """Render a readable Markdown transcript (delivery shown as inline v3 tags)."""

    def name_of(s: SpeakerId) -> str:
        return script.hosts.by_id(s).name

    hosts = script.hosts
    byline = [f"{hosts.a.name} (the Recapper)", f"{hosts.b.name} (the grounded foil)"]
    if hosts.c is not None:
        role = _SEAT_C_ROLES.get(hosts.c.name, "the third chair")
        byline.append(f"{hosts.c.name} ({role})")
    lines = [f"# {script.title}", "", f"*Hosts: {' · '.join(byline)}*", ""]
    for turn in script.turns:
        text = f"[{turn.emotion}] {turn.text}" if turn.emotion else turn.text
        lines.append(f"**{name_of(turn.speaker)}:** {text}")
        lines.append("")
    return "\n".join(lines)


def bed_offset(session_id: str) -> int:
    """Deterministic seek (seconds) into the bed from the session id."""
    h = 0
    for ch in session_id:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return h % 7000


# ── orchestration (subprocess injected) ──────────────────────────────────────


def run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run an ffmpeg/ffprobe argv. ffmpeg is a runtime dep (local + Dagster image)."""
    return subprocess.run(args, capture_output=True, text=True, check=True)


FfmpegRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _prepare_chapters_file(
    work: Path,
    manifest: AudioManifest,
    script: Script,
    clip_durations_ms: Sequence[int],
    gaps: Sequence[int],
    chapters: Sequence[tuple[str, int]] | None,
    brief_data: Mapping[str, object] | None,
) -> str | None:
    """Resolve chapter markers and write `chapters.ffmeta` when chapters exist."""
    total_ms = sum(clip_durations_ms) + sum(gaps)
    if total_ms <= 0:
        return None
    resolved = list(chapters) if chapters is not None else []
    if not resolved and brief_data is not None:
        raw_turns = [(t.speaker, t.text) for t in script.turns]
        turn_groups = (
            [c.turn_indices for c in manifest.clips]
            if all(c.turn_indices is not None for c in manifest.clips)
            else reconstruct_turn_groups(raw_turns, len(manifest.clips), mode=manifest.mode)
        )
        spans = build_clip_spans(clip_durations_ms, gaps, [g for g in turn_groups if g is not None])
        turn_starts = estimate_turn_starts_ms(raw_turns, total_ms=total_ms, clip_spans=spans)
        resolved = extract_chapters_from_brief(brief_data, raw_turns, turn_starts)
    if not resolved:
        return None
    meta_file = work / "chapters.ffmeta"
    meta_file.write_text(build_ffmetadata(resolved, total_ms), encoding="utf-8")
    return str(meta_file)


def _prepare_faded_clips_and_gaps(
    work: Path,
    manifest: AudioManifest,
    script: Script,
    files: list[str],
    params: AudioParams,
    *,
    gap_options: GapOptions,
    fade_in_ms: int,
    fade_out_ms: int,
    chunk_gap_ms: int,
    rng: Callable[[], float] | None,
    run: FfmpegRunner,
) -> tuple[list[str], list[int]]:
    """Build gap clips and faded audio clips inside ``work`` for either render mode."""
    fmt = manifest.format

    def gap_path(ms: int) -> str:
        return str(work / f"gap-{ms}.{fmt}")

    if manifest.mode == "dialogue":
        gaps = compute_dialogue_gaps(manifest, script, default_gap_ms=chunk_gap_ms)
        for ms in set(gaps):
            run(make_room_tone_args(gap_path(ms), ms, params, fmt))
        in_ms, out_ms = DIALOGUE_FADE_IN_MS, DIALOGUE_FADE_OUT_MS
    else:
        gaps = compute_gaps([c.speaker for c in manifest.clips], gap_options, rng)
        for ms in set(gaps):
            run(make_silence_args(gap_path(ms), ms, params, fmt))
        in_ms, out_ms = fade_in_ms, fade_out_ms

    clip_paths: list[str] = []
    for i, clip_file in enumerate(files):
        faded = str(work / f"clip-{i + 1:03d}.{fmt}")
        run(fade_args(clip_file, faded, params, fmt, in_ms, out_ms))
        clip_paths.append(faded)
    return clip_paths, gaps


def assemble_episode(
    manifest: AudioManifest,
    script: Script,
    *,
    out_dir: Path | str,
    clips_root: Path | str | None = None,
    bed: BedOptions | None = None,
    gap_options: GapOptions = DEFAULT_GAP_OPTIONS,
    fade_in_ms: int = DEFAULT_FADE_IN_MS,
    fade_out_ms: int = DEFAULT_FADE_OUT_MS,
    chunk_gap_ms: int = DEFAULT_CHUNK_GAP_MS,
    chapters: Sequence[tuple[str, int]] | None = None,
    brief_data: Mapping[str, object] | None = None,
    rng: Callable[[], float] | None = None,
    run: FfmpegRunner = run_ffmpeg,
) -> tuple[Path, Path]:
    """Stitch a session's clips into one normalized episode + write a transcript +
    ``timings.json``. Returns (episode_path, transcript_path). Requires ffmpeg/ffprobe on PATH."""
    if not manifest.clips:
        raise ValueError(f"No clips to assemble for {manifest.session_id}.")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    episode_path = out / f"{manifest.session_id}.episode.mp3"
    transcript_path = out / f"{manifest.session_id}.transcript.md"
    base = Path(clips_root) if clips_root is not None else out
    files = [str(c.resolve(base)) for c in manifest.clips]

    with tempfile.TemporaryDirectory() as work_str:
        work = Path(work_str)
        first_probe = run(probe_args(files[0])).stdout
        params = parse_probe(first_probe)
        probed_ms = [
            parse_duration_ms(first_probe),
            *(parse_duration_ms(run(probe_args(f)).stdout) for f in files[1:]),
        ]
        clip_durations_ms = [
            dur if dur > 0 else clip.duration_ms
            for dur, clip in zip(probed_ms, manifest.clips, strict=True)
        ]
        clip_paths, gaps = _prepare_faded_clips_and_gaps(
            work,
            manifest,
            script,
            files,
            params,
            gap_options=gap_options,
            fade_in_ms=fade_in_ms,
            fade_out_ms=fade_out_ms,
            chunk_gap_ms=chunk_gap_ms,
            rng=rng,
            run=run,
        )
        list_path = work / "concat.txt"
        list_path.write_text(
            build_concat_list(
                clip_paths, gaps, lambda ms: str(work / f"gap-{ms}.{manifest.format}")
            ),
            encoding="utf-8",
        )
        metadata_path = _prepare_chapters_file(
            work, manifest, script, clip_durations_ms, gaps, chapters, brief_data
        )
        resolved_bed = _resolve_bed(manifest, clip_durations_ms, gaps, bed)
        measure = run(loudnorm_measure_args(str(list_path), str(work / "loudnorm.null")))
        ln_stats = parse_loudnorm_stats(measure.stderr or "")
        run(
            concat_loudnorm_args(
                str(list_path), str(episode_path), resolved_bed, metadata_path, ln_stats
            )
        )

    timings_payload = {"clip_durations_ms": clip_durations_ms, "gaps_ms": gaps}
    atomic_write_text(out / TIMINGS_FILENAME, json.dumps(timings_payload, indent=2) + "\n")
    transcript_path.write_text(render_transcript(script), encoding="utf-8")
    return episode_path, transcript_path


def _resolve_bed(
    manifest: AudioManifest,
    clip_durations_ms: Sequence[int],
    gaps: list[int],
    bed: BedOptions | None,
) -> BedOptions | None:
    """Fill a requested bed's episode-length + per-session seek (or None)."""
    if bed is None or not Path(bed.path).exists():
        return None
    clip_ms = sum(clip_durations_ms)
    return BedOptions(
        path=str(Path(bed.path).resolve()),
        gain=bed.gain,
        total_ms=clip_ms + sum(gaps),
        start_offset_sec=bed_offset(manifest.session_id),
    )

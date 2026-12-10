"""Unit tests for audio timing estimation, chapter alignment, and wiki-link extraction."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from astra_mouthpiece.assemble import (
    TIMINGS_FILENAME,
    assemble_episode,
    build_ffmetadata,
    concat_loudnorm_args,
    parse_duration_ms,
)
from astra_mouthpiece.episodes_index import build_index, discover_sessions
from astra_mouthpiece.models import (
    AudioManifest,
    HostConfig,
    HostPersona,
    Script,
    ScriptTurn,
    TtsClip,
    VoiceConfig,
)
from astra_mouthpiece.timings import (
    build_clip_spans,
    estimate_turn_starts_ms,
    extract_chapters_from_brief,
    extract_wiki_links_from_brief,
    reconstruct_turn_groups,
)

HOSTS = HostConfig(
    a=HostPersona(name="Bram", persona="x", voice_id="va"),
    b=HostPersona(name="Maeve", persona="x", voice_id="vb"),
    c=HostPersona(name="Nell", persona="x", voice_id="vc"),
)


def test_estimate_turn_starts_with_clip_spans() -> None:
    turns = [
        ("A", "one two"),
        ("B", "three four five six"),
        ("C", "[sighs]"),  # tag-only skipped turn
        ("A", "seven eight"),
    ]
    spans = build_clip_spans([3000, 2000], [300], [[0, 1], [3]])
    starts = estimate_turn_starts_ms(turns, total_ms=5300, clip_spans=spans)
    assert starts[0] == 0
    # Turn 0 has 2 words, turn 1 has 4 words inside a 3000ms clip → turn 1 starts at 1000ms.
    assert starts[1] == 1000
    # Tag-only turn 2 inherits turn 1's timestamp.
    assert starts[2] == 1000
    # Clip 2 starts after 3000 + 300 = 3300ms.
    assert starts[3] == 3300


def test_estimate_turn_starts_proportional_fallback() -> None:
    turns = [("A", "one two"), ("B", "three four")]
    assert estimate_turn_starts_ms(turns, total_ms=0) == []
    assert estimate_turn_starts_ms(turns, total_ms=10_000) == [0, 5000]


def test_reconstruct_turn_groups_turns_and_dialogue() -> None:
    turns = [("A", "hello there"), ("B", "[pause]"), ("C", "general kenobi")]
    assert reconstruct_turn_groups(turns, 2, mode="turns") == [[0], [2]]
    assert reconstruct_turn_groups(turns, 1, mode="dialogue") == [[0, 2]]


def test_extract_chapters_and_wiki_links_from_brief() -> None:
    turns = [
        ("A", "So they walk into the clockwork cathedral at midnight."),
        ("B", "Right, and the firmament turns out to be two nested spheres."),
        ("C", "Wait, voidward actually goes inward toward the core?"),
        ("A", "Meanwhile, later on, the locator demands a follower's body for the ritual."),
        ("B", "That whole crusade bargain with the Sever shook the table."),
    ]
    starts = [0, 20_000, 35_000, 120_000, 150_000]
    brief = {
        "moments": [
            {
                "title": "The Locator Demands a Body",
                "anchor": "locator demands a follower's body for the ritual",
            },
            {
                "title": "The Firmament Is Two Spheres",
                "anchor": "firmament nested spheres voidward inward",
            },
            {
                "title": "Unmentioned Phantom Scene",
                "anchor": "quantum unicorn spaceship laser",
            },
        ],
        "lore": [
            {"name": "The Sever", "page": "Org/The Sever", "note": "Ancient order."},
            {"name": "Sever dup", "page": "Org/The Sever", "note": "Duplicate page skipped."},
            {"name": "Unwritten NPC", "page": None, "note": "No page yet."},
            {"name": "Hallia", "page": "Geography/Hallia", "note": "Port city."},
        ],
    }
    chapters = extract_chapters_from_brief(brief, turns, starts)
    assert chapters == [
        ("The Firmament Is Two Spheres", 20_000),
        ("The Locator Demands a Body", 120_000),
    ]
    links = extract_wiki_links_from_brief(brief)
    assert links == [
        ("The Sever", "Org/The Sever", "Ancient order."),
        ("Hallia", "Geography/Hallia", "Port city."),
    ]


def test_build_ffmetadata_and_concat_args_with_chapters() -> None:
    meta = build_ffmetadata([("Intro = Part #1", 0), ("Climax; Final", 60_000)], 120_000)
    assert ";FFMETADATA1" in meta
    assert "START=0\nEND=60000\ntitle=Intro \\= Part \\#1" in meta
    assert "START=60000\nEND=120000\ntitle=Climax\\; Final" in meta
    args = concat_loudnorm_args("list.txt", "out.mp3", metadata_path="ch.ffmeta")
    assert "-f" in args and "ffmetadata" in args and "-map_metadata" in args


def test_assemble_writes_timings_and_embeds_chapters(tmp_path: Path) -> None:
    (tmp_path / "clips").mkdir()
    c1 = tmp_path / "clips" / "a.mp3"
    c2 = tmp_path / "clips" / "b.mp3"
    c1.write_bytes(b"mp3-a")
    c2.write_bytes(b"mp3-b")
    script = Script(
        session_id="000.s.2026-12-8",
        title="The Spheres",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="The firmament has two nested spheres."),
            ScriptTurn(speaker="B", text="Then the locator demands a follower's body."),
        ],
    )
    manifest = AudioManifest(
        session_id="000.s.2026-12-8",
        mode="dialogue",
        format="mp3",
        voices=VoiceConfig(a="va", b="vb", c="vc"),
        clips=[
            TtsClip(index=1, speaker="A", path="clips/a.mp3", duration_ms=60000, turn_indices=[0]),
            TtsClip(index=2, speaker="B", path="clips/b.mp3", duration_ms=60000, turn_indices=[1]),
        ],
    )
    brief = {
        "moments": [
            {"title": "Two Spheres", "anchor": "firmament nested spheres"},
            {"title": "Locator Bargain", "anchor": "locator demands follower's body"},
        ]
    }
    seen_ffmpeg: list[list[str]] = []

    def fake_run(args: list[str]) -> subprocess.CompletedProcess[str]:
        seen_ffmpeg.append(args)
        if args[0] == "ffprobe":
            dur = "30.0" if args[-1].endswith("a.mp3") else "45.0"
            return subprocess.CompletedProcess(
                args,
                0,
                stdout=json.dumps(
                    {
                        "streams": [{"sample_rate": "24000", "channels": 1, "codec_name": "mp3"}],
                        "format": {"duration": dur},
                    }
                ),
            )
        Path(args[-1]).write_bytes(b"\x00")
        stderr = (
            '{"input_i": "-18.2", "input_tp": "-1.9", "input_lra": "6.5", '
            '"input_thresh": "-28.4", "target_offset": "0.1"}'
            if "print_format=json" in " ".join(args)
            else ""
        )
        return subprocess.CompletedProcess(args, 0, stdout="", stderr=stderr)

    assemble_episode(manifest, script, out_dir=tmp_path, brief_data=brief, run=fake_run)
    timings = json.loads((tmp_path / TIMINGS_FILENAME).read_text())
    assert timings == {"clip_durations_ms": [30_000, 45_000], "gaps_ms": [300]}
    concat_call = seen_ffmpeg[-1]
    assert "ffmetadata" in concat_call
    assert "measured_I=-18.2" in " ".join(concat_call) and "linear=true" in " ".join(concat_call)
    assert any("anoisesrc=color=pink" in " ".join(c) for c in seen_ffmpeg)
    assert any("afade" in " ".join(c) for c in seen_ffmpeg)
    assert parse_duration_ms('{"format":{"duration":"12.345"}}') == 12_345


def test_discover_sessions_populates_timings_chapters_wiki_links(
    tmp_path: Path, monkeypatch
) -> None:
    import astra_mouthpiece.episodes_index as ei

    sid = "000.through-a-song-darkly.2026-12-8"
    ep_dir = tmp_path / "2026-12-8"
    ep_dir.mkdir()
    script = Script(
        session_id=sid,
        title="The Spheres",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="The firmament has two nested spheres."),
            ScriptTurn(speaker="B", text="Then the locator demands a follower's body."),
        ],
    )
    (ep_dir / "script.json").write_text(script.model_dump_json())
    (ep_dir / "digest.json").write_text(json.dumps({"synopsis": "A test synopsis."}))
    (ep_dir / f"{sid}.episode.mp3").write_bytes(b"1234567890")
    (ep_dir / "manifest.json").write_text(
        AudioManifest(
            session_id=sid,
            mode="dialogue",
            format="mp3",
            voices=VoiceConfig(a="va", b="vb", c="vc"),
            clips=[
                TtsClip(
                    index=1, speaker="A", path="clips/a.mp3", duration_ms=60000, turn_indices=[0]
                ),
                TtsClip(
                    index=2, speaker="B", path="clips/b.mp3", duration_ms=60000, turn_indices=[1]
                ),
            ],
        ).model_dump_json()
    )
    (ep_dir / TIMINGS_FILENAME).write_text(
        json.dumps({"clip_durations_ms": [30_000, 45_000], "gaps_ms": [300]})
    )
    (ep_dir / "brief.json").write_text(
        json.dumps(
            {
                "moments": [
                    {"title": "Two Spheres", "anchor": "firmament nested spheres"},
                    {"title": "Locator Bargain", "anchor": "locator demands follower's body"},
                ],
                "lore": [{"name": "The Sever", "page": "Org/The Sever", "note": "Ancient order."}],
            }
        )
    )
    monkeypatch.setattr(
        ei, "_probe_duration_ms", lambda p: 75_300 if p.name.endswith(".episode.mp3") else 0
    )

    sessions = discover_sessions(tmp_path)
    assert len(sessions) == 1
    s = sessions[0]
    assert s.audio_bytes == 10
    assert s.turn_starts_ms == (0, 30_300)
    assert s.chapters == (("Two Spheres", 0), ("Locator Bargain", 30_300))
    assert s.wiki_links == (("The Sever", "Org/The Sever", "Ancient order."),)

    idx = build_index(
        sessions,
        arc_titles={"through-a-song-darkly": "Through a Song, Darkly"},
        arc_main={"through-a-song-darkly": True},
        hosts={},
    )
    wire = json.loads(idx.model_dump_json(by_alias=True))["episodes"][0]
    assert wire["audioBytes"] == 10
    assert wire["transcript"][1]["startMs"] == 30_300
    assert wire["chapters"] == [
        {"title": "Two Spheres", "startMs": 0},
        {"title": "Locator Bargain", "startMs": 30_300},
    ]
    assert wire["wikiLinks"] == [
        {"name": "The Sever", "page": "Org/The Sever", "note": "Ancient order."}
    ]

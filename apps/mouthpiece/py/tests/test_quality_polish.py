"""Unit tests for the stylistic, structural, and audio-production quality upgrades."""

from __future__ import annotations

import re

from astra_mouthpiece.assemble import (
    AudioParams,
    LoudnormStats,
    build_loudnorm_filter,
    compute_dialogue_gaps,
    concat_loudnorm_args,
    loudnorm_measure_args,
    make_room_tone_args,
    parse_loudnorm_stats,
)
from astra_mouthpiece.exemplar import exemplar_count, render_spoken_exemplar
from astra_mouthpiece.lint import compute_metrics
from astra_mouthpiece.models import (
    AudioManifest,
    HostConfig,
    HostPersona,
    Script,
    ScriptTurn,
    TtsClip,
    VoiceConfig,
)
from astra_mouthpiece.prompts import build_improv_system_prompt
from astra_mouthpiece.schemas import script_tool
from astra_mouthpiece.tts import apply_pronunciations, chunk_turns
from astra_mouthpiece.tts.pronunciation import unmatched_lore_terms

HOSTS = HostConfig(
    a=HostPersona(name="Bram", persona="fluent but imprecise", voice_id="va"),
    b=HostPersona(name="Maeve", persona="precise but terse", voice_id="vb"),
    c=HostPersona(name="Nell", persona="eager, asks, never guesses", voice_id="vc"),
)
VOICES = VoiceConfig(a="va", b="vb", c="vc")


def test_exemplar_pool_rotates_deterministically_and_stays_calm() -> None:
    seen = {
        render_spoken_exemplar("Bram", "Maeve", "Nell", seed=f"000.show.2026-12-{d}")
        for d in range(1, 30)
    }
    assert len(seen) == exemplar_count()
    assert render_spoken_exemplar("Bram", "Maeve", "Nell", seed="s1") == render_spoken_exemplar(
        "Bram", "Maeve", "Nell", seed="s1"
    )
    for i in range(1, 20):
        p = build_improv_system_prompt(HOSTS, exemplar_seed=f"seed-{i}")
        caps_words = set(re.findall(r"\b[A-Z]{2,}\b", p))
        assert caps_words <= {"HP", "GM", "NPC", "DC"}
    text_desc = script_tool.input_schema["properties"]["turns"]["items"]["properties"]["text"][
        "description"
    ]
    assert "ALL-CAPS" not in text_desc


def test_lint_measures_three_way_rotation_and_short_turns() -> None:
    carousel = Script(
        session_id="s",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker=s, text="A longer turn with plenty of words here.")
            for s in ("A", "B", "C", "A", "B", "C")
        ],
    )
    riff = Script(
        session_id="s",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="Longer setup about the guard on the pier."),
            ScriptTurn(speaker="B", text="Mm."),
            ScriptTurn(speaker="A", text="And then he checks the lantern seal."),
            ScriptTurn(speaker="B", text="Right."),
            ScriptTurn(speaker="A", text="Total accident."),
            ScriptTurn(speaker="C", text="Oh no."),
        ],
    )
    cm = compute_metrics(carousel)
    rm = compute_metrics(riff)
    assert cm.three_way_rotation_ratio == 1.0 and cm.short_turn_ratio == 0.0
    assert rm.three_way_rotation_ratio < 0.5 and rm.short_turn_ratio >= 0.5


def test_apply_pronunciations_folds_ligatures_and_diacritics() -> None:
    lex = {"Faerrin": "ˈfɛə.rɪn", "Anaïs": "ɑ.nɑ.ˈis"}
    assert apply_pronunciations("Back on Færrin with Anais [Færrin].", lex) == (
        "Back on /ˈfɛə.rɪn/ with /ɑ.nɑ.ˈis/ [Færrin]."
    )
    missing = unmatched_lore_terms(
        ["Færrin", "The Faerrin", "Anais (the guide)", "Thessians", "Thessians"], lex
    )
    assert missing == ["Thessians"]


def test_chunk_turns_avoids_mid_interruption_and_qa_splits() -> None:
    turns = [
        ScriptTurn(speaker="A", text="A" * 180 + "."),
        ScriptTurn(speaker="B", text="B" * 180 + "."),
        ScriptTurn(
            speaker="C",
            text=(
                "Then they walked straight through the iron gates without checking the roof at all."
            ),
        ),
        ScriptTurn(speaker="A", text="And he raised a helmet shaped like a " + "x" * 90 + "—"),
        ScriptTurn(speaker="B", text="[interrupts] Like a hawk, right?"),
        ScriptTurn(speaker="C", text="Wait, why a hawk?"),
    ]
    chunks = chunk_turns(turns, budget=560)
    assert len(chunks) == 2
    assert chunks[0][-1].text.endswith(".")
    assert any("helmet shaped" in t.text for t in chunks[1])
    assert any("[interrupts]" in t.text for t in chunks[1])


def test_room_tone_two_pass_loudnorm_and_dynamic_dialogue_gaps() -> None:
    params = AudioParams(sample_rate=24000, channels=1, codec="mp3")
    rt = " ".join(make_room_tone_args("g.mp3", 300, params, "mp3"))
    assert "anoisesrc=color=pink:sample_rate=24000" in rt and "afade=t=out" in rt
    assert "print_format=json" in " ".join(loudnorm_measure_args("list.txt", "null"))

    stderr = (
        "[Parsed_loudnorm_0 @ 0x1]\n{\n"
        '  "input_i": "-18.40", "input_tp": "-2.10", "input_lra": "7.20",\n'
        '  "input_thresh": "-28.50", "target_offset": "0.15"\n}\n'
    )
    stats = parse_loudnorm_stats(stderr)
    assert stats == LoudnormStats("-18.40", "-2.10", "7.20", "-28.50", "0.15")
    assert "linear=true" in build_loudnorm_filter(stats)
    assert "measured_I=-18.40" in " ".join(
        concat_loudnorm_args("list.txt", "out.mp3", loudnorm_stats=stats)
    )
    inf_json = (
        '{"input_i":"-inf","input_tp":"-70","input_lra":"0",'
        '"input_thresh":"-70","target_offset":"inf"}'
    )
    assert parse_loudnorm_stats(inf_json) is None
    assert parse_loudnorm_stats("") is None

    script = Script(
        session_id="s",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="Wait, did they—"),
            ScriptTurn(
                speaker="B",
                text="[interrupts] Yep. Anyway that wrapped up the whole bridge.",
            ),
            ScriptTurn(
                speaker="C",
                text=(
                    "Meanwhile on the far side of the citadel they spotted "
                    "six masked guards on the wall."
                ),
            ),
            ScriptTurn(speaker="A", text="Short reply."),
        ],
    )
    manifest = AudioManifest(
        session_id="s",
        mode="dialogue",
        format="mp3",
        voices=VOICES,
        clips=[
            TtsClip(index=1, speaker="A", path="clips/1.mp3", duration_ms=1000, turn_indices=[0]),
            TtsClip(index=2, speaker="B", path="clips/2.mp3", duration_ms=1000, turn_indices=[1]),
            TtsClip(index=3, speaker="C", path="clips/3.mp3", duration_ms=1000, turn_indices=[2]),
            TtsClip(index=4, speaker="A", path="clips/4.mp3", duration_ms=1000, turn_indices=[3]),
        ],
    )
    assert compute_dialogue_gaps(manifest, script) == [120, 450, 300]

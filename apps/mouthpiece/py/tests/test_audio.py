"""Stage 4/5 tests — TTS render + ffmpeg assembly — hermetic.

No live ElevenLabs and no ffmpeg-on-PATH: the mock provider produces silent WAVs,
ffmpeg is a fake runner that just touches output files, and the arg-builders are
pure. The end-to-end `produce_episode` runs digest→script→clips→episode with a
stubbed LLM client + mock TTS + fake ffmpeg.
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path
from typing import Any

import pytest
from astra_llm import TextRequest, ToolCallRequest
from astra_mouthpiece.assemble import (
    BedOptions,
    GapOptions,
    bed_filter,
    build_concat_list,
    compute_gaps,
    concat_loudnorm_args,
    fade_args,
    make_silence_args,
    parse_probe,
    probe_args,
    render_transcript,
)
from astra_mouthpiece.models import (
    DigestStats,
    HostConfig,
    HostPersona,
    Script,
    ScriptTurn,
    SessionDigest,
    SpeakerId,
    VoiceConfig,
)
from astra_mouthpiece.session import produce_episode
from astra_mouthpiece.tts import (
    MockTTSProvider,
    apply_pronunciations,
    chunk_turns,
    render_delivery,
    strip_audio_tags,
    synthesize_script,
)
from astra_mouthpiece.tts.mock import silent_wav

HOSTS = HostConfig(
    a=HostPersona(name="Bram", persona="x", voice_id="va"),
    b=HostPersona(name="Maeve", persona="x", voice_id="vb"),
    c=HostPersona(name="Pip", persona="x", voice_id="vc"),
)
VOICES = VoiceConfig(a="va", b="vb", c="vc")


# ── tags + pronunciation (verbatim ports) ──────────────────────────────────
def test_strip_audio_tags() -> None:
    assert strip_audio_tags("[warm] Hey — [laughs] big week.") == "Hey — big week."
    assert (
        strip_audio_tags("end [sighs] .") == "end."
    )  # punctuation not stranded after a removed tag


def test_render_delivery_v3_vs_plain() -> None:
    assert render_delivery("[warm] hi", "amused", v3=True) == "[amused] [warm] hi"
    assert render_delivery("[warm] hi", None, v3=False) == "hi"


def test_apply_pronunciations_first_occurrence_skips_tags() -> None:
    out = apply_pronunciations("Faerrin and Faerrin [Faerrin] done", {"Faerrin": "ˈfɛrɪn"})
    # First spoken occurrence wrapped; second left; inside [tag] untouched.
    assert out == "/ˈfɛrɪn/ and Faerrin [Faerrin] done"


def test_apply_pronunciations_case_insensitive_longest_first_and_ipa_safe() -> None:
    lex = {
        "Phlogiston": "flə.ˈdʒɪs.tɒn",
        "phlogiston": "flə.ˈdʒɪs.tɒn",
        "Anzu": "ˈɑn.zu",
        "Anzu Vex": "ˈɑn.zu vɛks",
        # A short term whose letters appear inside an IPA string must never rewrite the IPA.
        "zu": "ˈzuː",
    }
    out = apply_pronunciations(
        "The phlogiston and Phlogiston burned near Anzu Vex and Anzu.",
        lex,
    )
    assert out == "The /flə.ˈdʒɪs.tɒn/ and Phlogiston burned near /ˈɑn.zu vɛks/ and /ˈɑn.zu/."


# ── dialogue chunking ──────────────────────────────────────────────────────
def test_chunk_turns_respects_budget() -> None:
    turns = [ScriptTurn(speaker="A", text="x" * 40) for _ in range(5)]
    chunks = chunk_turns(turns, budget=100)
    assert [len(c) for c in chunks] == [2, 2, 1]  # 40+40 ≤100, third would overflow


# ── mock provider ──────────────────────────────────────────────────────────
def test_silent_wav_is_valid(tmp_path: Path) -> None:
    p = tmp_path / "s.wav"
    p.write_bytes(silent_wav(500))
    with wave.open(str(p)) as w:
        assert w.getnchannels() == 1 and w.getframerate() == 8000


def test_synthesize_script_mock_writes_clips(tmp_path: Path) -> None:
    script = Script(
        session_id="sid",
        title="t",
        hosts=HOSTS,
        turns=[ScriptTurn(speaker="A", text="hello"), ScriptTurn(speaker="B", text="hi there")],
    )
    manifest = synthesize_script(
        script, provider=MockTTSProvider(), voices=VOICES, out_dir=tmp_path
    )
    assert manifest.mode == "turns"
    assert len(manifest.clips) == 2
    assert all(c.resolve(tmp_path).exists() for c in manifest.clips)
    # Clip paths are relative to the session dir, so a moved dir still assembles.
    assert all(c.path.startswith("clips/") for c in manifest.clips)


# ── assemble: pure arg-builders ────────────────────────────────────────────
def test_probe_parse_and_arg_builders() -> None:
    params = parse_probe('{"streams":[{"sample_rate":"24000","channels":1,"codec_name":"mp3"}]}')
    assert params.sample_rate == 24000
    assert "anullsrc=channel_layout=mono:sample_rate=24000" in " ".join(
        make_silence_args("g.mp3", 250, params, "mp3")
    )
    assert probe_args("x.mp3")[0] == "ffprobe"
    assert "loudnorm" in " ".join(concat_loudnorm_args("list.txt", "out.mp3"))
    assert "amix=inputs=2:duration=first:normalize=0" in bed_filter(
        BedOptions(path="b.mp3", gain=0.22, total_ms=10000)
    )
    assert "afade" in " ".join(fade_args("a.mp3", "b.mp3", params, "mp3", 10, 80))


def test_compute_gaps_changes_vs_within() -> None:
    gaps = compute_gaps(["A", "A", "B"], GapOptions(jitter_ms=0))
    assert gaps == [200, 400]  # within-run, then a speaker change


def test_build_concat_list_interleaves_silence() -> None:
    out = build_concat_list(["c1.mp3", "c2.mp3"], [250], lambda ms: f"gap-{ms}.mp3")
    assert out == "file 'c1.mp3'\nfile 'gap-250.mp3'\nfile 'c2.mp3'\n"


def test_render_transcript() -> None:
    script = Script(
        session_id="s", title="The Ep", hosts=HOSTS, turns=[ScriptTurn(speaker="A", text="hi")]
    )
    md = render_transcript(script)
    assert md.startswith("# The Ep")
    assert "**Bram:** hi" in md


# ── end-to-end: produce_episode (digest → episode) with fakes ──────────────
class StubClient:
    def __init__(self, text: str, tool: dict[str, Any]) -> None:
        self._text, self._tool = text, tool

    def call_text(self, req: TextRequest) -> str:
        return self._text

    def call_tool(self, req: ToolCallRequest) -> dict[str, Any]:
        return self._tool


def _fake_ffmpeg(args: list[str]) -> subprocess.CompletedProcess[str]:
    if args[0] == "ffprobe":
        return subprocess.CompletedProcess(
            args, 0, stdout='{"streams":[{"sample_rate":"24000","channels":1,"codec_name":"mp3"}]}'
        )
    Path(args[-1]).write_bytes(b"\x00")  # ffmpeg writes its output path
    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


def test_produce_episode_end_to_end(tmp_path: Path) -> None:
    digest = SessionDigest(
        session_id="sid",
        synopsis="syn",
        wiki_refs=[],
        kept_ranges=[(1, 1)],
        stats=DigestStats(lines=1, kept_lines=1, windows=1, dropped_windows=0),
    )
    cleaned_turns = [(1, "Archie", "a thing happened")]
    client = StubClient(
        text="Bram: hey\nMaeve: hi\nPip: what",
        tool={
            "title": "The Episode",
            "turns": [
                {"speaker": "A", "text": "hey"},
                {"speaker": "B", "text": "hi"},
                {"speaker": "C", "text": "what"},
            ],
        },
    )
    result = produce_episode(
        client,
        digest,
        cleaned_turns,
        [],  # no grounding pages
        HOSTS,
        out_dir=tmp_path,
        provider=MockTTSProvider(),
        voices=VOICES,
        run=_fake_ffmpeg,
    )
    assert result["title"] == "The Episode"
    assert Path(result["episode"]).exists()
    assert Path(result["transcript"]).exists()
    assert "**Bram:** hey" in Path(result["transcript"]).read_text()


# ── tag-only turns + deterministic rejections (the 2026-9-7 render failure) ──
def test_synthesize_skips_tag_only_turns_in_turns_mode(tmp_path: Path) -> None:
    script = Script(
        session_id="sid",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="hello"),
            ScriptTurn(speaker="C", text="[stunned silence]"),
            ScriptTurn(speaker="B", text="[sighs] hi there"),
        ],
    )
    manifest = synthesize_script(
        script, provider=MockTTSProvider(), voices=VOICES, out_dir=tmp_path
    )
    assert [c.speaker for c in manifest.clips] == ["A", "B"]


def test_dialogue_chunks_never_send_an_empty_input() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider

    bodies: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        bodies.append(json)
        return b"audio", {}

    script = Script(
        session_id="sid",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="It's Argyle."),
            ScriptTurn(speaker="C", text="[stunned silence]"),
            ScriptTurn(speaker="A", text="[soft] You had to be there."),
        ],
    )
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        manifest = synthesize_script(
            script, provider=ElevenLabsTTSProvider("k", post=fake_post), voices=VOICES, out_dir=d
        )
    assert manifest.mode == "dialogue" and len(bodies) == 1
    texts = [i["text"] for i in bodies[0]["inputs"]]
    assert texts == ["It's Argyle.", "[soft] You had to be there."]
    assert bodies[0]["model_id"] == "eleven_v4"


def test_httpx_post_surfaces_4xx_body_as_client_error(monkeypatch) -> None:
    import httpx
    from astra_mouthpiece.tts import elevenlabs
    from astra_mouthpiece.tts.provider import TtsClientError

    def fake_post(url, headers=None, json=None, timeout=None):
        return httpx.Response(
            400, json={"detail": "text must not be empty"}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(TtsClientError) as ei:
        elevenlabs._httpx_post("https://x/v1/text-to-dialogue", {}, {})
    assert ei.value.status == 400 and "text must not be empty" in str(ei.value)


def test_elevenlabs_dialogue_budget_follows_the_model() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider

    assert ElevenLabsTTSProvider("k").dialogue_budget == 1800  # eleven_v4 default
    assert ElevenLabsTTSProvider("k", model_id="eleven_v3").dialogue_budget == 1800
    assert ElevenLabsTTSProvider("k", model_id="eleven_future").dialogue_budget == 1800


@pytest.mark.parametrize(("model_id", "requests"), [("eleven_v4", 3), ("eleven_v3", 3)])
def test_dialogue_chunking_uses_the_provider_budget(
    tmp_path: Path, model_id: str, requests: int
) -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider

    bodies: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        bodies.append(json)
        return b"audio", {}

    # 5 distinct turns × 800 chars: both models pack two per request (≤1,800) → 3. The
    # turns differ so no chunk repeats another (a repeated chunk is a clip-cache hit).
    speakers: tuple[SpeakerId, SpeakerId] = ("A", "B")
    turns = [ScriptTurn(speaker=speakers[i % 2], text=f"{i}" + "x" * 799) for i in range(5)]
    script = Script(session_id="sid", title="t", hosts=HOSTS, turns=turns)
    provider = ElevenLabsTTSProvider("k", post=fake_post, model_id=model_id)
    synthesize_script(script, provider=provider, voices=VOICES, out_dir=tmp_path)
    assert len(bodies) == requests
    assert all(b["model_id"] == model_id for b in bodies)


def test_elevenlabs_sends_the_configured_stability() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider
    from astra_mouthpiece.tts.provider import DialogueInput, DialogueRequest, SynthesisRequest

    bodies: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        bodies.append(json)
        return b"audio", {}

    provider = ElevenLabsTTSProvider("k", post=fake_post, stability=0.0)
    provider.synthesize_dialogue(DialogueRequest(inputs=[DialogueInput(text="hi", voice="v")]))
    provider.synthesize(SynthesisRequest(text="hi", voice="v"))
    assert bodies[0]["settings"] == {"stability": 0.0}
    assert bodies[1]["voice_settings"] == {"stability": 0.0}

    # Unset sends no settings, so the API default applies.
    bodies.clear()
    plain = ElevenLabsTTSProvider("k", post=fake_post)
    plain.synthesize_dialogue(DialogueRequest(inputs=[DialogueInput(text="hi", voice="v")]))
    plain.synthesize(SynthesisRequest(text="hi", voice="v"))
    assert "settings" not in bodies[0] and "voice_settings" not in bodies[1]


def test_stability_is_part_of_the_clip_cache_identity() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider

    identities = {
        ElevenLabsTTSProvider("k").cache_identity,
        ElevenLabsTTSProvider("k", stability=0.0).cache_identity,
        ElevenLabsTTSProvider("k", stability=0.5).cache_identity,
    }
    assert len(identities) == 3
    assert ElevenLabsTTSProvider("k").cache_identity == "elevenlabs:eleven_v4:mp3"


def test_elevenlabs_returns_the_request_id_and_links_previous_requests() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider
    from astra_mouthpiece.tts.provider import DialogueInput, DialogueRequest, SynthesisRequest

    bodies: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        bodies.append(json)
        return b"audio", {"Request-Id": f"id-{len(bodies)}"}

    provider = ElevenLabsTTSProvider("k", post=fake_post)
    line = [DialogueInput(text="hi", voice="v")]
    first = provider.synthesize_dialogue(DialogueRequest(inputs=line))
    second = provider.synthesize_dialogue(
        DialogueRequest(inputs=line, previous_request_ids=[first.request_id or ""])
    )
    single = provider.synthesize(SynthesisRequest(text="hi", voice="v"))
    assert (first.request_id, second.request_id, single.request_id) == ("id-1", "id-2", "id-3")
    assert "previous_request_ids" not in bodies[0]
    assert bodies[1]["previous_request_ids"] == ["id-1"]


def test_elevenlabs_retries_unlinked_when_a_previous_request_id_is_rejected() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider
    from astra_mouthpiece.tts.provider import DialogueInput, DialogueRequest, TtsClientError

    bodies: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        bodies.append(dict(json))
        if "previous_request_ids" in json:
            raise TtsClientError(400, url, "unknown request id")
        return b"audio", {"request-id": "fresh"}

    provider = ElevenLabsTTSProvider("k", post=fake_post)
    line = [DialogueInput(text="hi", voice="v")]
    result = provider.synthesize_dialogue(
        DialogueRequest(inputs=line, previous_request_ids=["stale"])
    )
    assert result.request_id == "fresh"
    assert [("previous_request_ids" in b) for b in bodies] == [True, False]


def test_elevenlabs_unlinked_4xx_still_raises() -> None:
    from astra_mouthpiece.tts.elevenlabs import ElevenLabsTTSProvider
    from astra_mouthpiece.tts.provider import DialogueInput, DialogueRequest, TtsClientError

    calls: list[dict] = []

    def fake_post(url: str, headers: dict[str, str], json: dict) -> tuple[bytes, dict]:
        calls.append(json)
        raise TtsClientError(400, url, "tag-only turn")

    provider = ElevenLabsTTSProvider("k", post=fake_post)
    with pytest.raises(TtsClientError):
        provider.synthesize_dialogue(DialogueRequest(inputs=[DialogueInput(text="x", voice="v")]))
    assert len(calls) == 1


def test_httpx_post_returns_the_body_and_headers(monkeypatch) -> None:
    import httpx
    from astra_mouthpiece.tts import elevenlabs

    def fake_post(url, headers=None, json=None, timeout=None):
        return httpx.Response(
            200,
            content=b"mp3",
            headers={"request-id": "abc"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    body, headers = elevenlabs._httpx_post("https://x/v1/text-to-dialogue", {}, {})
    assert body == b"mp3" and elevenlabs._request_id(headers) == "abc"

"""astra-llm unit tests — mirror @faerrin/llm's client.test.ts via a stub completion_fn.

No network: a fake litellm-shaped response is injected, so the contract (truncation
guard, forced-tool parse, cost pricing) is exercised offline.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from astra_llm import (
    LiteLLMClient,
    LlmError,
    TextRequest,
    ToolCallRequest,
    ToolSpec,
    cost_usd,
)
from astra_llm.client import TokenCounts, _extract_usage
from pydantic import BaseModel


def _usage(prompt: int = 0, completion: int = 0, cache_read: int = 0, cache_write: int = 0) -> Any:
    return SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
        prompt_tokens_details=None,
    )


def _response(
    *,
    content: str | None = "",
    tool_args: dict[str, Any] | None = None,
    tool_name: str = "record_thing",
    finish_reason: str = "stop",
    usage: Any | None = None,
) -> Any:
    tool_calls = None
    if tool_args is not None:
        fn = SimpleNamespace(name=tool_name, arguments=json.dumps(tool_args))
        tool_calls = [SimpleNamespace(function=fn)]
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(finish_reason=finish_reason, message=message)
    return SimpleNamespace(choices=[choice], usage=usage)


def _client(response: Any) -> LiteLLMClient:
    return LiteLLMClient(completion_fn=lambda **_: response)


TOOL = ToolSpec(
    name="record_thing",
    description="record",
    input_schema={"type": "object", "properties": {}, "additionalProperties": True},
)
TOOL_REQ = ToolCallRequest(system="sys", user_content="content", tool=TOOL)


# --- call_tool -------------------------------------------------------------------------
def test_call_tool_returns_forced_input() -> None:
    client = _client(_response(tool_args={"ok": True}, finish_reason="tool_calls"))
    assert client.call_tool(TOOL_REQ) == {"ok": True}


def test_call_tool_raises_on_truncation() -> None:
    client = _client(_response(tool_args={"partial": True}, finish_reason="length"))
    with pytest.raises(LlmError, match="max_tokens"):
        client.call_tool(TOOL_REQ)


def test_call_tool_raises_when_tool_not_called() -> None:
    client = _client(_response(content="nope", finish_reason="stop"))
    with pytest.raises(LlmError, match="did not call the forced tool"):
        client.call_tool(TOOL_REQ)


# --- call_structured (forced-tool → Pydantic) -----------------------------------------
class _Beat(BaseModel):
    title: str
    order: int


def test_call_structured_returns_validated_model() -> None:
    client = _client(
        _response(tool_args={"title": "The Voidheart", "order": 1}, finish_reason="tool_calls")
    )
    beat = client.call_structured(_Beat, system="sys", user_content="hi")
    assert isinstance(beat, _Beat)
    assert beat.title == "The Voidheart" and beat.order == 1


def _sequence_client(*responses: Any) -> tuple[LiteLLMClient, list[int]]:
    """A client returning `responses` in order; the list counts completions made."""
    calls: list[int] = []
    queue = list(responses)

    def completion(**_: Any) -> Any:
        calls.append(1)
        return queue.pop(0)

    return LiteLLMClient(completion_fn=completion), calls


def test_call_structured_retries_a_reply_that_fails_validation() -> None:
    # 2026-10-12 chronicle: a list field arrived as a JSON-encoded string + a field dropped
    bad = _response(tool_args={"title": "x", "order": "not-an-int"}, finish_reason="tool_calls")
    good = _response(tool_args={"title": "The Voidheart", "order": 1}, finish_reason="tool_calls")
    client, calls = _sequence_client(bad, good)
    beat = client.call_structured(_Beat, system="sys", user_content="hi")
    assert beat.order == 1 and len(calls) == 2


def test_call_structured_gives_up_with_a_typed_error() -> None:
    bad = _response(tool_args={"title": "x"}, finish_reason="tool_calls")  # order missing
    client, calls = _sequence_client(bad, bad, bad)
    with pytest.raises(LlmError, match="failed validation after 3 attempts") as exc:
        client.call_structured(_Beat, system="sys", user_content="hi")
    assert len(calls) == 3
    assert exc.value.__cause__ is not None  # chained to the last ValidationError


# --- call_text -------------------------------------------------------------------------
def test_call_text_returns_text() -> None:
    client = _client(_response(content="Bram: uh— Maeve: the Voidheart.", finish_reason="stop"))
    assert client.call_text(TextRequest(user_content="hi")) == "Bram: uh— Maeve: the Voidheart."


def test_call_text_raises_when_empty() -> None:
    client = _client(_response(content="", finish_reason="stop"))
    with pytest.raises(LlmError, match="no text"):
        client.call_text(TextRequest(user_content="hi"))


def test_call_text_raises_on_truncation() -> None:
    client = _client(_response(content="Bram: half a tra", finish_reason="length"))
    with pytest.raises(LlmError, match="max_tokens"):
        client.call_text(TextRequest(user_content="hi"))


# --- usage + pricing -------------------------------------------------------------------
def test_usage_buckets_are_disjoint() -> None:
    # prompt_tokens is reported inclusive of cache; uncached input is the remainder.
    usage = _extract_usage(_usage(prompt=100, completion=30, cache_read=20, cache_write=10))
    assert usage.input_tokens == 70
    assert usage.cache_read_tokens == 20
    assert usage.cache_write_tokens == 10
    assert usage.output_tokens == 30


def test_cost_known_model_and_unknown_zero() -> None:
    # GLM 5.2 via OpenRouter (mouthpiece default): $0.95/1M in, $3.00/1M out.
    glm = "openrouter/z-ai/glm-5.2"
    assert cost_usd(glm, TokenCounts(1_000_000, 0, 0, 0)) == pytest.approx(0.95)
    assert cost_usd(glm, TokenCounts(0, 0, 0, 1_000_000)) == pytest.approx(3.0)
    # GLM 5.3 via OpenRouter (mouthpiece.model): $0.0699/1M in, $1.40/1M out (2026-10-26).
    glm53 = "openrouter/z-ai/glm-5.3"
    assert cost_usd(glm53, TokenCounts(1_000_000, 0, 0, 0)) == pytest.approx(0.0699)
    assert cost_usd(glm53, TokenCounts(0, 0, 0, 1_000_000)) == pytest.approx(1.40)
    # Kimi `kimi-k3.1-pro` (the script model until 2026-12-01): $2.00/1M in, $10.00/1M out.
    kimi = "openrouter/moonshotai/kimi-k3.1-pro"
    assert cost_usd(kimi, TokenCounts(1_000_000, 0, 0, 0)) == pytest.approx(2.0)
    assert cost_usd(kimi, TokenCounts(0, 0, 0, 1_000_000)) == pytest.approx(10.0)
    # Gemini 4 Neon (mouthpiece.script-model): $3.00/1M in, $15.00/1M out (2026-12-01).
    neon = "openrouter/google/gemini-4-neon"
    assert cost_usd(neon, TokenCounts(1_000_000, 0, 0, 0)) == pytest.approx(3.0)
    assert cost_usd(neon, TokenCounts(0, 0, 0, 1_000_000)) == pytest.approx(15.0)
    assert cost_usd("no-such-model", TokenCounts(1_000_000, 0, 0, 0)) == 0.0


# --- transcription seam (scribe) -------------------------------------------------------
def test_transcribe_normalizes_verbose_json_segments(tmp_path: Any) -> None:
    from astra_llm import Segment, transcribe

    audio = tmp_path / "chunk.flac"
    audio.write_bytes(b"")
    captured: dict[str, Any] = {}

    class _Resp:
        segments = [
            {"start": 0.0, "end": 1.2, "text": "hi", "no_speech_prob": 0.1},
            {"start": 1.5, "end": 2.0, "text": "there"},
        ]

    def fake_transcription(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return _Resp()

    segs = transcribe(audio, transcription_fn=fake_transcription)

    assert segs == [
        Segment(start=0.0, end=1.2, text="hi", no_speech_prob=0.1),
        Segment(start=1.5, end=2.0, text="there"),
    ]
    assert captured["model"] == "groq/whisper-large-v3"
    assert captured["response_format"] == "verbose_json"  # segments only; words dropped


def test_transcribe_parses_no_speech_prob_and_avg_logprob(tmp_path: Any) -> None:
    """Both hallucination-gate fields parse from dict AND attr-shaped segments; absent →
    None, never raised on."""
    from astra_llm import Segment, transcribe

    audio = tmp_path / "chunk.flac"
    audio.write_bytes(b"")

    class _AttrSeg:
        start = 3.0
        end = 4.0
        text = "you"
        no_speech_prob = 0.95
        avg_logprob = -1.5

    class _Resp:
        segments = [
            {
                "start": 0.0,
                "end": 1.0,
                "text": "hi",
                "no_speech_prob": 0.05,
                "avg_logprob": -0.2,
            },
            _AttrSeg(),
            {"start": 5.0, "end": 6.0, "text": "bye"},  # both fields absent
        ]

    segs = transcribe(audio, transcription_fn=lambda **_kw: _Resp())

    assert segs == [
        Segment(start=0.0, end=1.0, text="hi", no_speech_prob=0.05, avg_logprob=-0.2),
        Segment(start=3.0, end=4.0, text="you", no_speech_prob=0.95, avg_logprob=-1.5),
        Segment(start=5.0, end=6.0, text="bye"),
    ]
    assert segs[2].no_speech_prob is None
    assert segs[2].avg_logprob is None


def test_default_completion_sets_num_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real litellm path retries transient provider blips (529 Overloaded / 429 /
    timeout) via litellm's backoff; an explicit num_retries still wins."""
    import litellm
    from astra_llm.client import _default_completion

    captured: dict[str, Any] = {}
    monkeypatch.setattr(litellm, "completion", lambda **kw: captured.update(kw) or "ok")

    assert _default_completion(model="x", messages=[]) == "ok"
    assert captured["num_retries"] == 5

    captured.clear()
    _default_completion(model="x", messages=[], num_retries=0)
    assert captured["num_retries"] == 0


def test_make_dspy_lm_passes_kwargs_and_class() -> None:
    import dspy
    from astra_llm import make_dspy_lm

    plain = make_dspy_lm("openrouter/z-ai/glm-5.2", max_tokens=123)
    assert type(plain) is dspy.LM and plain.cache is True
    assert plain.kwargs["max_tokens"] == 123
    assert plain.model == "openrouter/z-ai/glm-5.2"  # passed through verbatim

    class Sub(dspy.LM):
        pass

    lm = make_dspy_lm("openrouter/x/y", max_tokens=7, lm_class=Sub, cache=False)
    assert type(lm) is Sub and lm.cache is False and lm.kwargs["max_tokens"] == 7

"""Pass A's split into two continuation calls and its non-dialogue filter (2026-12-01).

Hermetic: the LLM client is a stub implementing the `LlmClient` protocol.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from astra_llm import TextRequest, ToolCallRequest
from astra_mouthpiece.models import DigestStats, HostConfig, HostPersona, SessionDigest
from astra_mouthpiece.script import generate_script

HOSTS = HostConfig(
    a=HostPersona(name="Bram", persona="fluent but imprecise", voice_id="va"),
    b=HostPersona(name="Maeve", persona="precise but terse", voice_id="vb"),
    c=HostPersona(name="Nell", persona="eager, asks, never guesses", voice_id="vc"),
)


def _digest(session_id: str = "sid", wiki_refs: list[str] | None = None) -> SessionDigest:
    return SessionDigest(
        session_id=session_id,
        synopsis="syn",
        wiki_refs=wiki_refs or [],
        kept_ranges=[(1, 1)],
        stats=DigestStats(lines=1, kept_lines=1, windows=1, dropped_windows=0),
    )


def test_sanitize_pass_a_drops_leaked_meta_lines_and_normalizes_labels() -> None:
    from astra_mouthpiece.script import ScriptParseError, sanitize_pass_a_transcript

    raw = (
        "Heading that should be dropped\n"
        "**Bram:** First real line.\n"
        "maeve: Second real line.\n"
        "Wait—hold on, let me pause and count how many words I wrote!\n"
        "Nell: Third real line.\n"
    )
    cleaned = sanitize_pass_a_transcript(raw, HOSTS)
    assert cleaned == ("Bram: First real line.\nMaeve: Second real line.\nNell: Third real line.")
    with pytest.raises(ScriptParseError, match="no speaker-labeled turns"):
        sanitize_pass_a_transcript("just unlabelled reasoning text", HOSTS)


def test_generate_script_splits_pass_a_for_full_sessions_with_shared_prefix(
    tmp_path: Path,
) -> None:
    from astra_mouthpiece.script import PASS_A_SPLIT_MIN_WORDS
    from astra_mouthpiece.script_cache import ScriptPassCache

    # Build a cleaned transcript above PASS_A_SPLIT_MIN_WORDS.
    n_turns = PASS_A_SPLIT_MIN_WORDS // 10 + 10
    long_turns = [(i + 1, "Archie", "word " * 10 + f"turn{i}") for i in range(n_turns)]

    class TwoPartClient:
        def __init__(self, *, fail_part2: bool = False) -> None:
            self.text_reqs: list[str] = []
            self.tool_inputs: list[str] = []
            self.fail_part2 = fail_part2

        def call_text(self, req: TextRequest) -> str:
            self.text_reqs.append(req.user_content)
            if len(self.text_reqs) == 1:
                return (
                    "Bram: opening line\n"
                    "Maeve: midpoint line\n"
                    "Unlabelled reasoning leak that must not survive"
                )
            if self.fail_part2:
                raise RuntimeError("part 2 transient error")
            # Echo the last line of Part 1 to verify seam deduplication.
            return "Maeve: midpoint line\nNell: second half line"

        def call_tool(self, req: ToolCallRequest) -> dict[str, Any]:
            self.tool_inputs.append(req.user_content)
            return {"title": "Split Ep", "turns": [{"speaker": "A", "text": "ok"}]}

    cache = ScriptPassCache(tmp_path / "script-cache")
    first = TwoPartClient(fail_part2=True)
    with pytest.raises(RuntimeError, match="part 2 transient error"):
        generate_script(first, _digest(), long_turns, [], HOSTS, cache=cache)
    assert len(first.text_reqs) == 2

    # Shared prefix (including midpoint marker) is identical across Part 1 and Part 2.
    p1, p2 = first.text_reqs
    assert "--- MIDPOINT OF SESSION ---" in p1
    marker = "\n\n---\n\nPART "
    assert p1.split(marker, 1)[0] == p2.split(marker, 1)[0]
    assert "Maeve: midpoint line" in p2
    assert "Unlabelled reasoning leak" not in p2

    # Retry reuses cached Part 1 and only calls Part 2 + Pass B.
    class ResumeClient(TwoPartClient):
        def call_text(self, req: TextRequest) -> str:
            self.text_reqs.append(req.user_content)
            return "Maeve: midpoint line\nNell: second half line"

    retry = ResumeClient()
    script = generate_script(retry, _digest(), long_turns, [], HOSTS, cache=cache)
    assert len(retry.text_reqs) == 1  # Part 1 came from cache
    assert "PART 2 OF 2" in retry.text_reqs[0]
    assert script.title == "Split Ep"
    dressed_input = "\n".join(retry.tool_inputs)
    # Part 1 + deduplicated Part 2 joined cleanly, without the leaked line or duplicate seam.
    assert dressed_input.count("Maeve: midpoint line") == 1
    assert "Bram: opening line" in dressed_input
    assert "Nell: second half line" in dressed_input
    assert "Unlabelled reasoning leak" not in dressed_input

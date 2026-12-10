"""mouthpiece-backend unit tests — hermetic.

No live ElevenLabs/OpenRouter call and no ffmpeg-on-PATH: the LLM client is a stub
implementing the `LlmClient` protocol (`call_text`/`call_tool`), grounding runs on
injected pages, and the golden fixtures are the committed faerrin `out/` pairs
(script-side only — 0024 replaced the beat-driven digest shape, so the `*.digest.json`
fixtures are read raw by episodes_index/snapshot tests, never parsed into a
`SessionDigest` here).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from astra_llm import TextRequest, ToolCallRequest
from astra_mouthpiece.grounding import (
    GroundingPage,
    folder_index_name,
    ground_digest,
    pages_from_corpus,
)
from astra_mouthpiece.hosts import load_hosts
from astra_mouthpiece.lint import compute_metrics, score_script
from astra_mouthpiece.models import (
    DigestStats,
    GroundingEntry,
    HostConfig,
    HostPersona,
    Script,
    ScriptTurn,
    SessionDigest,
)
from astra_mouthpiece.prompts import (
    build_dressing_system_prompt,
    build_improv_system_prompt,
    build_script_user_content,
)
from astra_mouthpiece.script import generate_script, parse_script

GOLDEN = Path(__file__).parent / "fixtures" / "golden"
SCRIPTS = sorted(GOLDEN.glob("*.script.json"))

HOSTS = HostConfig(
    a=HostPersona(name="Bram", persona="fluent but imprecise", voice_id="va"),
    b=HostPersona(name="Maeve", persona="precise but terse", voice_id="vb"),
    c=HostPersona(name="Nell", persona="eager, asks, never guesses", voice_id="vc"),
)
# The 2026-06→2026-09 two-host config (c=None), still valid for the dressing pass.
TWO_HOSTS = HostConfig(a=HOSTS.a, b=HOSTS.b)


# ── stub LLM client (the LlmClient protocol) ───────────────────────────────
class StubClient:
    """Records calls and returns canned responses — no network."""

    def __init__(self, *, text: str = "", tool: dict[str, Any] | None = None) -> None:
        self._text = text
        self._tool = tool or {}
        self.calls: list[str] = []

    def call_text(self, req: TextRequest) -> str:
        self.calls.append("text")
        self.last_text_req = req
        return self._text

    def call_tool(self, req: ToolCallRequest) -> dict[str, Any]:
        self.calls.append("tool")
        self.last_tool_req = req
        return self._tool


def _digest(session_id: str = "sid", wiki_refs: list[str] | None = None) -> SessionDigest:
    return SessionDigest(
        session_id=session_id,
        synopsis="syn",
        wiki_refs=wiki_refs or [],
        kept_ranges=[(1, 1)],
        stats=DigestStats(lines=1, kept_lines=1, windows=1, dropped_windows=0),
    )


def _cleaned_turns() -> list[tuple[int, str, str]]:
    return [(1, "Archie", "they did a thing")]


# ── prompts (load-bearing lines + interpolation; three hosts, two friends + newcomer) ──
def test_improv_prompt_is_the_two_friends_recap_prompt() -> None:
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    assert "recorded podcast recap between three co-hosts" in flat
    # Two friends building on each other + trading theories — NOT the retired debate
    # rhythm (propose / object / repeat), which over-tuned Maeve into a contrarian.
    assert "Build on each other" in flat
    assert "Trade theories" in flat
    assert "Disagreement is seasoning, not structure" in flat
    assert "DEBATE" not in p
    assert "Pushback is the rhythm" not in p
    # Host names interpolate into the speaker-label example, all three seats.
    assert "Bram: what they said" in p
    assert "Maeve: what they said" in p
    assert "Nell: what they said" in p
    assert "Bram, Maeve, and Nell" in p
    assert "Pip" not in p


def test_improv_prompt_newcomer_asks_and_is_never_wrong() -> None:
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    # The newcomer seat: asks (not guesses), owns the game read, is never corrected —
    # Bram stays the only host who misremembers (the stakeholder's one exclusion).
    assert "Nell asks; she never guesses" in flat
    assert "never wrong about a fact and is never corrected" in flat
    assert "Bram stays the only host who misremembers" in flat
    assert "Don't talk in a circle" in flat
    assert "Keep the three voices distinct" in flat
    assert "Maeve knows them; Nell asks" in flat


def test_improv_prompt_gives_each_host_a_fingerprint_and_bans_caps() -> None:
    import re

    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    # 2026-12-01: Gemini 4 Neon mirrored all-caps prompt shouting and overused named tics.
    assert "Keep the three voices distinct by syntax and job, not by catchphrases" in flat
    assert "These are tendencies, not a checklist" in flat
    assert 'do not open turn after turn with "Wait," or "Hold on,"' in flat
    assert "No shouting on the page" in flat
    assert "WAIT—" not in p
    # The prompt itself stays calm: only real acronyms (HP, GM, NPC, DC) appear in all-caps.
    caps_words = set(re.findall(r"\b[A-Z]{2,}\b", p))
    assert caps_words <= {"HP", "GM", "NPC", "DC"}


def test_dressing_prompt_normalizes_caps_and_caps_tag_habits() -> None:
    from astra_mouthpiece.prompts import build_dressing_system_prompt

    flat = " ".join(build_dressing_system_prompt(HOSTS).split())
    assert "single-word CAPS" not in flat
    assert "Write any word in capitals for emphasis in normal case" in flat
    assert 'Normalize "?!" or "!?" to "?"' in flat
    assert "at most once or twice per speaker in this segment" in flat


def test_improv_prompt_requires_three_hosts() -> None:
    import pytest

    with pytest.raises(ValueError, match="three hosts"):
        build_improv_system_prompt(TWO_HOSTS)


def test_improv_prompt_frames_the_transcript_not_a_digest() -> None:
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    assert "digest" not in flat.lower()
    assert "session transcript below" in flat
    assert "no beat list" in flat.lower()
    assert "not in the transcript below" in flat


def test_improv_prompt_has_narrative_mechanics_instruction() -> None:
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    assert "Narrative mechanics" in flat
    assert "never recite" in flat.lower()
    assert "die result" in flat.lower() and "DC" in flat and "HP arithmetic" in flat
    # Must not contradict "They weren't at the table" with "people who were AT the table".
    assert "who were AT the table" not in flat


def test_improv_prompt_steers_away_from_direct_quotes() -> None:
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    assert "Quoting:" in flat
    assert "hosts retell, they never recite" in flat
    assert "two or three brief phrases in the whole episode" in flat
    assert 'no "quote ... end quote"' in flat


def test_improv_prompt_asks_for_speech_not_prose() -> None:
    # The 2026-10-27 listening test + 2026-12-01 Neon refinement: short spoken turns,
    # an unrelated spoken exemplar, anti-narration / anti-essay rules, ~45 min target.
    p = build_improv_system_prompt(HOSTS)
    flat = " ".join(p.split())
    assert "Ordinary spoken punctuation only" not in flat
    assert "Spoken, not written:" in flat
    assert "Short turns and backchannels" in flat
    assert "Natural disfluency" in flat
    assert "React, don't narrate" in flat
    assert "Plain spoken register, not podcast-essay prose" in flat
    assert "no turn runs past ~65 words" in flat
    assert "never copy sentences or long phrases from the producer's notes" in flat
    assert "Maeve carries at least a quarter of the words" in flat
    assert "They weren't at the table" in flat
    assert "One name, one character" in flat
    # Backchannel turns must stay speakable (ElevenLabs 400s on tag-only turns).
    assert "at least one real spoken word" in flat
    assert "Bram tells in loose, additive sentences" in flat
    assert "Maeve speaks in crisp, plain one-to-two-sentence turns" in flat
    assert "Nell leans forward with plain, direct questions" in flat
    # Unrelated spoken exemplar + ~45-minute runtime target + anti-CoT-leak rule.
    assert "Example of the spoken rhythm" in flat
    assert "~45 minutes across the two parts" in flat
    assert "never pause to count words or emit meta-commentary" in flat.lower()


def test_dressing_prompt_tags_sparingly_and_keeps_the_mess() -> None:
    flat = " ".join(build_dressing_system_prompt(HOSTS).split())
    assert "SPARINGLY. Most turns get no tag at all" in flat
    assert "Never give a host the same tag on two of their turns in a row" in flat
    assert "Prefer the non-verbal sounds real speech has" in flat
    assert "every turn keeps at least one spoken word" in flat
    assert 'Preserve every filler ("uh", "um", "like", "you know")' in flat


def test_dressing_prompt_forbids_polishing() -> None:
    p = build_dressing_system_prompt(HOSTS)
    assert "You are a careful transcript FORMATTER, not a writer." in p
    assert "DO NOT improve the dialogue." in p
    # Provider-neutral delivery tags (ElevenLabs passes them through).
    assert "ElevenLabs" not in p and "recapping" in p
    assert "Bram → A, Maeve → B, Nell → C" in p and "3 co-hosts (Bram, Maeve, Nell)" in p
    assert "Pip" not in p
    # A two-host config (the 2026-06→09 episodes) still dresses with a two-seat map.
    two = build_dressing_system_prompt(TWO_HOSTS)
    assert "Bram → A, Maeve → B." in two and "→ C" not in two and "2 co-hosts" in two
    # Quotation marks stay punctuation — never spoken "quote"/"end quote".
    flat = " ".join(p.split())
    assert 'NEVER verbalize them as the words "quote" / "end quote"' in flat


# ── grounding (akasha seam, pure over injected pages; flat wiki_refs) ──
def test_ground_digest_matches_by_title_and_basename() -> None:
    pages = [
        GroundingPage(path="Geography/Calaria/Wrenford", title="Wrenford", text="A town."),
        GroundingPage(path="People/Iridescent Host", title="The Iridescent Host", text="A god."),
        GroundingPage(path="unused/Nowhere", title="Nowhere", text="x"),
    ]
    digest = _digest(wiki_refs=["Wrenford", "the iridescent host", "Wrenford", "Unmatched NPC"])
    entries = ground_digest(digest, pages)
    # Two distinct pages, in first-appearance order; Wrenford deduped; NPC dropped.
    assert [e.path for e in entries] == ["Geography/Calaria/Wrenford", "People/Iridescent Host"]
    assert entries[0].refs == ["Wrenford"]  # deduped across the flat ref list
    assert entries[1].title == "The Iridescent Host"


def test_folder_index_pages_title_by_parent_and_dont_collide() -> None:
    # 45/141 akasha pages are `…/index` folder-notes; they must title + match by the
    # PARENT folder name (faerrin folderIndexName), not collapse onto "index".
    from types import SimpleNamespace

    assert folder_index_name("Geography/Quiet Below/index") == "Quiet Below"
    assert folder_index_name("index") is None  # root index — no parent
    assert folder_index_name("Geography/Wrenford") is None  # not an index page

    def fake(path: str, title: str | None = None) -> SimpleNamespace:
        return SimpleNamespace(
            path=path,
            source="body text",
            metadata=SimpleNamespace(frontmatter=SimpleNamespace(title=title)),
        )

    pages = pages_from_corpus(
        [fake("Geography/Quiet Below/index"), fake("Divinity/index"), fake("Geography/Wrenford")]
    )
    titles = {p.path: p.title for p in pages}
    assert titles["Geography/Quiet Below/index"] == "Quiet Below"
    assert titles["Divinity/index"] == "Divinity"
    assert titles["Geography/Wrenford"] == "Wrenford"

    digest = _digest(wiki_refs=["Quiet Below", "Divinity"])
    entries = ground_digest(digest, pages)
    # Both folder-index pages resolve by parent-folder name — no "index" collision.
    assert {e.path for e in entries} == {"Geography/Quiet Below/index", "Divinity/index"}


# ── user content (ordering, id-stripping, roster omission) ─────────────────────
def test_script_user_content_orders_sections_and_strips_line_ids() -> None:
    digest = _digest(session_id="000.x.2025-1-1")
    cleaned = [(5, "Bram", "hello"), (6, "Maeve", "hi")]
    grounding = [GroundingEntry(refs=["r"], title="Page", path="page", text="lore")]

    content = build_script_user_content(digest, cleaned, "", grounding, "")
    assert content.index("SESSION — 000.x.2025-1-1") < content.index("Bram: hello")
    assert content.index("Bram: hello") < content.index("WIKI EXCERPTS")
    assert "5\tBram" not in content and "6\tMaeve" not in content  # ids stripped
    assert "Bram: hello" in content and "Maeve: hi" in content
    assert "THE TABLE" not in content  # empty roster omitted cleanly

    withr = build_script_user_content(digest, cleaned, "THE TABLE:\n- x", grounding, "")
    assert "THE TABLE:" in withr
    assert withr.index("THE TABLE:") < withr.index("Bram: hello")

    withc = build_script_user_content(digest, cleaned, "", grounding, "PREVIOUSLY: stuff")
    assert "PREVIOUSLY: stuff" in withc
    assert withc.index("PREVIOUSLY: stuff") < withc.index("Bram: hello")


# ── two-pass script generation ─────────────────────────────────────────────
def test_generate_script_calls_text_then_tool() -> None:
    client = StubClient(
        text="Bram: hey\nMaeve: hi",
        tool={"title": "The Episode", "turns": [{"speaker": "A", "text": "hey"}]},
    )
    script = generate_script(client, _digest(), _cleaned_turns(), [], HOSTS)
    assert client.calls == ["text", "tool"]  # Pass A (free-text) then Pass B (tool)
    assert script.title == "The Episode"
    assert script.turns[0].speaker == "A"
    assert script.hosts.a.name == "Bram"  # hosts come from ontology-being, not the model
    # Pass B dressed Pass A's transcript.
    assert "Bram: hey" in client.last_tool_req.user_content


def test_generate_script_dresses_on_its_own_model() -> None:
    # Kimi writes Pass A; GLM typesets Pass B (Kimi skipped the forced tool call in tests).
    client = StubClient(
        text="Bram: hey", tool={"title": "T", "turns": [{"speaker": "A", "text": "hey"}]}
    )
    generate_script(client, _digest(), _cleaned_turns(), [], HOSTS, model="kimi", dress_model="glm")
    assert client.last_text_req.model == "kimi"
    assert client.last_tool_req.model == "glm"
    # Without a dress_model both passes use `model`.
    generate_script(client, _digest(), _cleaned_turns(), [], HOSTS, model="kimi")
    assert client.last_tool_req.model == "kimi"


def test_generate_script_passes_roster_block_into_pass_a() -> None:
    client = StubClient(
        text="Bram: hey\nMaeve: hi",
        tool={"title": "T", "turns": [{"speaker": "A", "text": "hey"}]},
    )
    generate_script(client, _digest(), _cleaned_turns(), [], HOSTS, roster_block="THE TABLE:\n- x")
    assert "THE TABLE:" in client.last_text_req.user_content


def test_split_transcript_single_segment_under_limit() -> None:
    from astra_mouthpiece.script import PASS_B_CHUNK_WORDS, _split_transcript

    t = "Bram: hey\nMaeve: hi there"
    assert _split_transcript(t, PASS_B_CHUNK_WORDS) == [t]  # short → one segment, verbatim


def test_split_transcript_breaks_only_on_line_boundaries() -> None:
    from astra_mouthpiece.script import _split_transcript

    # 6 lines of 2 words each; cap 4 words/segment → 3 segments of 2 whole lines.
    t = "\n".join(f"Bram: word{i}" for i in range(6))
    segs = _split_transcript(t, 4)
    assert len(segs) == 3
    assert "\n".join(segs) == t  # no utterance split; rejoin reproduces the input
    assert all(ln.startswith("Bram: word") for s in segs for ln in s.splitlines())


def test_generate_script_chunks_long_transcript() -> None:
    # A long Pass A transcript is typeset in multiple Pass B calls, turns concatenated.
    long_text = "\n".join("Bram: word here" for _ in range(1500))  # 3 words × 1500 = 4500
    client = StubClient(
        text=long_text,
        tool={"title": "The Title", "turns": [{"speaker": "A", "text": "hey"}]},
    )
    script = generate_script(client, _digest(), _cleaned_turns(), [], HOSTS)
    n_tool = client.calls.count("tool")
    assert client.calls[0] == "text"  # Pass A once
    assert n_tool >= 2  # Pass B ran per segment
    assert len(script.turns) == n_tool  # one canned turn per chunk, concatenated
    assert script.title == "The Title"  # title taken from the first chunk


def test_parse_script_rejects_bad_speaker() -> None:
    from astra_mouthpiece.script import ScriptParseError

    with pytest.raises(ScriptParseError):
        parse_script("sid", {"title": "t", "turns": [{"speaker": "Z", "text": "x"}]}, HOSTS)


# ── lint (verbatim metrics) ────────────────────────────────────────────────
def _script_from_fixture(path: Path) -> Script:
    raw = json.loads(path.read_text())
    turns = [ScriptTurn(speaker=t["speaker"], text=t["text"]) for t in raw["turns"]]
    return Script(session_id=raw["sessionId"], title=raw["title"], hosts=load_hosts(), turns=turns)


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_lint_metrics_finite_on_every_reference_script(path: Path) -> None:
    report = score_script(_script_from_fixture(path))
    assert 0 <= report.mechanical_subtotal <= 10
    m = report.metrics
    assert m.turns > 0
    assert 0.0 <= m.disfluency_ratio <= 1.0
    assert 0.0 <= m.clean_line_ratio <= 1.0
    assert 0.0 <= m.vocab_spread <= 1.0


def test_lint_distinguishes_clean_from_tavern() -> None:
    clean = Script(
        session_id="s",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker=s, text="This is a perfectly clean complete sentence.")
            for s in "ABC"
        ],
    )
    tavern = Script(
        session_id="s",
        title="t",
        hosts=HOSTS,
        turns=[
            ScriptTurn(speaker="A", text="—no but wait, the thing is they just—"),
            ScriptTurn(speaker="B", text="No."),
            ScriptTurn(speaker="C", text="I mean... maybe? but the green one — no, the blue—"),
        ],
    )
    cm = compute_metrics(clean)
    tm = compute_metrics(tavern)
    assert cm.clean_line_ratio > tm.clean_line_ratio
    assert tm.disfluency_ratio > cm.disfluency_ratio


# ── roster (ontology-being is the single source; 2026-09 newcomer seat) ───────
def test_load_hosts_carries_the_three_seat_roster() -> None:
    hosts = load_hosts()
    assert (hosts.a.name, hosts.b.name) == ("Bram", "Maeve")
    assert hosts.c is not None and hosts.c.name == "Nell"
    # The voices the stakeholder picked in the 2026-10-27 listening test.
    assert hosts.a.voice_id == "3jR9BuQAOPMWUjWpi0ll"
    assert hosts.b.voice_id == "ufIE5LzEQaxC6o6nZyLw"  # ElevenLabs "Veda"
    assert hosts.c.voice_id == "eXpIbVcVbLo8ZJQDlDnl"  # ElevenLabs "Siren"
    assert "never bluffs" in hosts.c.persona


# ── producer brief seam ──────────────────────────────────────────────────────
def _golden_inputs() -> tuple[SessionDigest, list[tuple[int, str, str]], list[GroundingEntry]]:
    digest = SessionDigest(
        session_id="000.x.2025-1-1",
        synopsis="The party fought a thing.",
        wiki_refs=["Page"],
        kept_ranges=[(5, 6)],
        stats=DigestStats(lines=2, kept_lines=2, windows=1, dropped_windows=0),
    )
    grounding = [
        GroundingEntry(refs=["Page"], title="Page", path="page", text="lore about the page"),
        GroundingEntry(refs=["Other"], title="Other", path="other", text="more lore"),
    ]
    return digest, [(5, "Bram", "hello"), (6, "Maeve", "hi")], grounding


def test_script_user_content_without_brief_is_byte_identical_to_pre_0034() -> None:
    digest, cleaned, grounding = _golden_inputs()
    golden = (Path(__file__).parent / "fixtures/golden/script_user_content.txt").read_text(
        encoding="utf-8"
    )
    content = build_script_user_content(
        digest,
        cleaned,
        "THE TABLE:\n- Bram plays Argyle",
        grounding,
        "PREVIOUSLY ON THE SHOW:\n- ep 1",
    )
    assert content == golden
    assert content == build_script_user_content(
        digest,
        cleaned,
        "THE TABLE:\n- Bram plays Argyle",
        grounding,
        "PREVIOUSLY ON THE SHOW:\n- ep 1",
        brief_block="   ",
    )


def test_brief_replaces_continuity_and_wiki_in_the_continuity_slot() -> None:
    digest, cleaned, grounding = _golden_inputs()
    content = build_script_user_content(
        digest,
        cleaned,
        "THE TABLE:\n- x",
        grounding,
        "PREVIOUSLY ON THE SHOW:\n- ep 1",
        brief_block="PRODUCER NOTES:\n- a moment",
    )
    assert "PREVIOUSLY ON THE SHOW" not in content
    assert "WIKI EXCERPTS" not in content and "lore about the page" not in content
    assert content.index("Synopsis:") < content.index("PRODUCER NOTES:")
    assert content.index("PRODUCER NOTES:") < content.index("THE TABLE:")
    assert content.index("THE TABLE:") < content.index("Bram: hello")
    assert content.index("Maeve: hi") < content.index("Before you start, keep these habits steady")


def test_generate_script_threads_the_brief_into_pass_a() -> None:
    client = StubClient(
        text="Bram: hey",
        tool={"title": "T", "turns": [{"speaker": "A", "text": "hey"}]},
    )
    generate_script(client, _digest(), _cleaned_turns(), [], HOSTS, brief_block="NOTES: x")
    assert "NOTES: x" in client.last_text_req.user_content

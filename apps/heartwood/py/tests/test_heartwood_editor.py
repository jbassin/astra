"""Tests for the post-RLM editorial pass and write_page style warnings."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from astra_config import load_config
from astra_config.models import HeartwoodConfig
from astra_heartwood.agent.editor import polish_touched_pages
from astra_heartwood.agent.rlm import MeteringMixin
from astra_heartwood.agent.run import run_session
from astra_heartwood.agent.tools import HeartwoodTools, style_warnings
from astra_heartwood.agent.workspace import Workspace
from astra_ontology import Resolution
from astra_ontology.models import Being, Campaign
from dspy.utils.dummies import DummyLM

TARGET = "2025-8-28"

PAGES = {
    "index": "---\ntitle: Home\ndate: 2026-06-05T16:40:21-04:00\n---\n\n"
    "See [[Geography/Hallia/index|Hallia]].\n",
    "Geography/Hallia/index": "---\ndate: 2026-06-05T16:40:21-04:00\ntags: []\n---\n\n"
    "Hallia is a sprawling port city -- loud and bright.\n",
    "Divinity/The Compelled": "---\ndate: 2026-06-05T16:40:21-04:00\n---\n\n"
    "The Compelled was the patron deity of Raelion.\n\n"
    '@deity "The Compelled"\n| category: Outer God\n{\n  body\n}\n',
}

TRANSCRIPTS = {
    "000.song.2025-8-28.txt": "000001\tGamemaster: Hallia has a new harbor warden.\n",
}


class MeteredDummyLM(MeteringMixin, DummyLM):
    pass


def _being() -> Being:
    camp = Campaign(slug="song", name="song", edition="pf2e", main=False, world="faerrin", roles=[])
    return Being(
        players=[],
        guest_color="#000000",
        astra_worlds=["faerrin"],
        campaigns=[camp],
        weal_hosts=[],
        podcast_personas=[],
    )


def _resolver(_name: str) -> Resolution:
    return Resolution("unknown", None, [], 0.0)


def _marker_validator(directory: str) -> str | None:
    for f in Path(directory).rglob("*.vellum"):
        if "BAD-MARKER" in f.read_text(encoding="utf-8"):
            return f"✖ {f.relative_to(directory).as_posix()}  (sigil collisions)"
    return None


@pytest.fixture
def workspace_env(tmp_path: Path) -> tuple[Workspace, Path, Path]:
    live = tmp_path / "live"
    for key, text in PAGES.items():
        f = live / f"{key}.vellum"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    tdir = tmp_path / "transcripts"
    tdir.mkdir()
    for name, text in TRANSCRIPTS.items():
        (tdir / name).write_text(text, encoding="utf-8")
    ws = Workspace.create(TARGET, content_dir=live, artifacts_root=tmp_path / "art", run_id="r1")
    return ws, live, tdir


# ── style_warnings & write_page feedback ──
def test_style_warnings_flags_new_dashes_length_and_missing_headings() -> None:
    old = "---\ntags: []\n---\n\nExisting line -- kept.\n"
    new_with_dash = "---\ntags: []\n---\n\nExisting line -- kept.\nA new line — with em-dash.\n"
    notes = style_warnings("People/Argyle", old, new_with_dash)
    assert any("em-dash" in n for n in notes)

    # Keeping the existing dash without adding new ones triggers no dash warning.
    assert not any("em-dash" in n for n in style_warnings("People/Argyle", old, old))

    # Over-length person page (>300 words).
    long_person = "---\ntags: []\n---\n\n" + " ".join(["word"] * 320) + "\n"
    p_notes = style_warnings("People/Argyle", None, long_person)
    assert any("person page is 320 words" in n for n in p_notes)

    # Over-length unsectioned place page (>500 words, no ## headings).
    long_place = "---\ntags: []\n---\n\n" + " ".join(["word"] * 520) + "\n"
    g_notes = style_warnings("Geography/Hallia/index", None, long_place)
    assert any("520 words" in n for n in g_notes)
    assert any("##" in n for n in g_notes)

    # Adding ## headings clears the unsectioned warning.
    sectioned = "---\ntags: []\n---\n\nIntro.\n\n## Layout\n\n" + " ".join(["word"] * 320) + "\n"
    assert not any("##" in n for n in style_warnings("Geography/Hallia/index", None, sectioned))


def test_write_page_appends_style_notes(workspace_env) -> None:
    ws, _, tdir = workspace_env
    tools = HeartwoodTools(
        ws,
        target_date=TARGET,
        validator=_marker_validator,
        transcript_dir=tdir,
        being=_being(),
        resolver=_resolver,
    )
    out = tools.write_page(
        "People/Warden",
        "---\ntags: []\n---\n\nThe warden — a tall guard — watches the docks.\n",
    )
    assert out.startswith("created People/Warden")
    assert "style notes:" in out
    assert "em-dash" in out


# ── post-RLM editor pass ──
def test_editor_polishes_created_and_updated_pages_and_preserves_frontmatter(workspace_env) -> None:
    ws, _, _ = workspace_env
    ws.write(
        "People/Warden",
        "---\ntags:\n  - Human\ndate: 2025-08-28T00:00:00-04:00\ncampaigns: []\n---\n\n"
        "He goes robed and masked near the docks of [[Geography/Hallia/index|Hallia]].\n",
    )
    lm = MeteredDummyLM(
        [
            {
                "edited_body": "He wears a robe and mask near the docks of "
                "[[Geography/Hallia/index|Hallia]]."
            }
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == ["People/Warden"]
    assert report.fallback == {}
    text = ws.file("People/Warden").read_text(encoding="utf-8")
    assert "tags:\n  - Human\ndate: 2025-08-28T00:00:00-04:00\ncampaigns: []" in text
    assert "He wears a robe and mask" in text


def test_editor_retries_on_new_em_dash_and_accepts_clean_retry(workspace_env) -> None:
    ws, _, _ = workspace_env
    ws.write(
        "People/Warden",
        "---\ntags: []\ndate: 2025-08-28T00:00:00-04:00\n---\n\nHe watches the docks.\n",
    )
    lm = MeteredDummyLM(
        [
            {"edited_body": "He watches the docks — day and night."},
            {"edited_body": "He watches the docks day and night."},
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == ["People/Warden"]
    assert lm.meter.calls == 2
    assert "—" not in ws.file("People/Warden").read_text(encoding="utf-8")


def test_editor_retries_on_dropped_directive(workspace_env) -> None:
    ws, _, _ = workspace_env
    ws.write(
        "Divinity/The Compelled",
        "---\ndate: 2026-06-05T16:40:21-04:00\n---\n\n"
        "The Compelled was the patron deity of Raelion. He stands against the Host.\n\n"
        '@deity "The Compelled"\n| category: Outer God\n{\n  body\n}\n',
    )
    lm = MeteredDummyLM(
        [
            {"edited_body": "The Compelled opposes the Host."},
            {
                "edited_body": "The Compelled opposes the Host.\n\n"
                '@deity "The Compelled"\n| category: Outer God\n{\n  body\n}'
            },
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == ["Divinity/The Compelled"]
    assert lm.meter.calls == 2
    assert '@deity "The Compelled"' in ws.file("Divinity/The Compelled").read_text(encoding="utf-8")


def test_editor_retries_on_broken_link(workspace_env) -> None:
    ws, _, _ = workspace_env
    ws.write(
        "People/Warden",
        "---\ntags: []\ndate: 2025-08-28T00:00:00-04:00\n---\n\n"
        "Works in [[Geography/Hallia/index|Hallia]].\n",
    )
    lm = MeteredDummyLM(
        [
            {"edited_body": "Works in [[Nonexistent/Place]]."},
            {"edited_body": "Works in [[Geography/Hallia/index|Hallia]]."},
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert "Nonexistent" not in ws.file("People/Warden").read_text(encoding="utf-8")
    assert report.fallback == {}
    assert lm.meter.calls == 2


def test_editor_falls_back_to_rlm_draft_on_double_validation_failure(workspace_env) -> None:
    ws, _, _ = workspace_env
    draft = "---\ntags: []\ndate: 2025-08-28T00:00:00-04:00\n---\n\nDraft text.\n"
    ws.write("People/Warden", draft)
    lm = MeteredDummyLM(
        [
            {"edited_body": "BAD-MARKER attempt 1"},
            {"edited_body": "BAD-MARKER attempt 2"},
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == []
    assert "People/Warden" in report.fallback
    assert ws.file("People/Warden").read_text(encoding="utf-8") == draft


def test_editor_falls_back_on_litellm_api_error(workspace_env) -> None:
    import litellm

    ws, _, _ = workspace_env
    draft = "---\ntags: []\ndate: 2025-08-28T00:00:00-04:00\n---\n\nDraft text.\n"
    ws.write("People/Warden", draft)

    class FailingLM(MeteredDummyLM):
        def forward(self, prompt=None, messages=None, **kwargs):
            raise litellm.exceptions.APIError(
                status_code=402,
                message="402 in_flight_budget_exhausted",
                llm_provider="openrouter",
                model="openrouter/google/gemini-4-neon",
            )

    lm = FailingLM([], role="editor")
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == []
    assert "APIError" in report.fallback["People/Warden"]
    assert ws.file("People/Warden").read_text(encoding="utf-8") == draft


def test_editor_allows_existing_baseline_dashes_to_remain(workspace_env) -> None:
    ws, _, _ = workspace_env
    # Baseline Geography/Hallia/index already has one ` -- `.
    ws.write(
        "Geography/Hallia/index",
        "---\ndate: 2026-06-05T16:40:21-04:00\ntags: []\n---\n\n"
        "Hallia is a sprawling port city -- loud and bright. It now has a new harbor warden.\n",
    )
    lm = MeteredDummyLM(
        [
            {
                "edited_body": "Hallia is a sprawling port city -- loud and bright. "
                "A new harbor warden runs the docks."
            }
        ],
        role="editor",
    )
    report = polish_touched_pages(ws, editor_lm=lm, validator=_marker_validator, max_workers=1)
    assert report.edited == ["Geography/Hallia/index"]
    assert report.fallback == {}


def test_run_session_wires_editor_pass_and_meters_it(tmp_path: Path) -> None:
    live = tmp_path / "live"
    for key, text in PAGES.items():
        f = live / f"{key}.vellum"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    tdir = tmp_path / "transcripts"
    tdir.mkdir()
    for name, text in TRANSCRIPTS.items():
        (tdir / name).write_text(text, encoding="utf-8")

    built: dict[str, MeteredDummyLM] = {}

    def factory(model: str, role: str) -> MeteredDummyLM:
        answers: list[dict[str, str]]
        if role == "main":
            answers = [
                {
                    "reasoning": "write and finish",
                    "code": 'write_page("People/Warden", "---\\ntags: []\\n---\\n\\n'
                    'He goes masked.")\nSUBMIT(changelog="- created Warden")',
                }
            ]
        elif role == "editor":
            answers = [{"edited_body": "He wears a mask at the harbor."}]
        else:
            answers = []
        lm = MeteredDummyLM(answers, role=role)
        built[role] = lm
        return lm

    class WritingFakeInterpreter:
        def __init__(self) -> None:
            self.tools: dict[str, Callable[..., str]] = {}
            self.output_fields: list[dict[str, object]] | None = None

        def execute(self, code: str, variables: dict[str, object] | None = None) -> object:
            from dspy.primitives.code_interpreter import FinalOutput

            self.tools["write_page"]("People/Warden", "---\ntags: []\n---\n\nHe goes masked.")
            return FinalOutput({"changelog": "- created Warden"})

        def shutdown(self) -> None:
            pass

    base = load_config().heartwood.model_dump()
    config = HeartwoodConfig.model_validate(
        {**base, "model": "dummy/main", "sub_model": "dummy/sub", "editor_model": "dummy/editor"}
    )
    res = run_session(
        TARGET,
        config=config,
        lm_factory=factory,
        interpreter_factory=WritingFakeInterpreter,
        validator=_marker_validator,
        content_dir=live,
        artifacts_root=tmp_path / "art",
        transcript_dir=tdir,
        being=_being(),
        resolver=_resolver,
        run_id="r-ed",
    )
    assert res.status == "ok"
    assert "editor" in built
    assert res.summary["editor_model"] == "dummy/editor"
    assert res.summary["editor"]["calls"] == 1
    assert res.summary["editor_report"]["edited"] == ["People/Warden"]
    final_page = (res.run_dir / "content" / "People" / "Warden.vellum").read_text(encoding="utf-8")
    assert "He wears a mask at the harbor." in final_page
    assert "campaigns: [song]" in final_page

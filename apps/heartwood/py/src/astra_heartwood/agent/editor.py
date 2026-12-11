"""Post-RLM editorial pass over pages touched by a heartwood run.

The RLM loop runs on a fast, cheap model (`heartwood.model`) that handles ~50 turns of
transcript search, entity resolution, and link wiring well, but tends to produce stiff,
overlong prose. Once the RLM succeeds, this pass runs one focused editorial call per
created or updated page on `heartwood.editor_model` (Gemini 4 Neon) to tighten length,
cut ephemeral scene trivia, and match the wiki's modern human voice.

Safety invariants:
- Frontmatter is re-attached verbatim from the RLM draft (`date`, `campaigns`, `tags`,
  `aliases`, `img` can never be altered or dropped).
- Every `@directive` block name present in the draft (e.g. `@deity`, `@handout`) must
  survive intact.
- Output is checked with the same vellum `validator`, plus checks for newly added
  em-dashes/` -- ` and newly broken `[[links]]`.
- One retry is attempted with the exact rejection feedback; on a second failure or any
  LM error, the RLM draft is kept untouched so the pass can never break a run.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import dspy
from dspy.utils.exceptions import AdapterParseError
from openai import OpenAIError

from .telemetry import log
from .tools import _DASH_PUNCT, _FRONTMATTER, _prose_body
from .validate import Validator
from .workspace import PAGE_SUFFIX, Workspace

_FENCE = re.compile(r"\A```[a-zA-Z0-9_-]*\n(.*?)\n```\s*\Z", re.S)
_DIRECTIVE_NAME = re.compile(r"^@([a-zA-Z0-9_-]+)\b", re.M)
# Run sequentially: OpenRouter reserves max_tokens * output_price per in-flight call,
# so concurrent Neon requests can trip 402 in_flight_budget_exhausted.
_MAX_WORKERS = 1


class EditWikiPage(dspy.Signature):
    """You are the copy editor for the setting wiki of a tabletop RPG campaign. A fast
    research agent just created or updated one wiki page from a session transcript. Your
    job is to edit the page's body (below frontmatter) so it reads like a crisp, well-edited
    human wiki entry.

    Voice and style:
    - Natural, modern, direct English. Contractions ("it's", "doesn't", "he's") are good.
    - Match the crisp, grounded tone of the wiki's human pages. If `baseline_body` is
      present and contains well-written human sentences (especially the opening paragraphs
      or `@handout`/`@deity` blocks), preserve their voice and keep `@directive { ... }`
      blocks verbatim. If the page addresses the reader as "you", keep that person.
    - NEVER use em-dashes (—) or ` -- ` in newly written or rewritten prose. Use commas,
      periods, colons, or parentheses instead. Only leave dashes that already appeared in
      `baseline_body`.
    - Eliminate faux-archaic fantasy chronicle phrasing ("sits the throne", "goes robed and
      masked", "a body that steps", "a listener who puts an ear", "tells on it fully",
      "outlasts most of what is dealt it", "near three thousand in all", "counts the
      interior dangerous", "let lapse", "dream true").
    - Eliminate AI slop: no "not X, but Y", no filler lists of three, no stock words
      (testament, tapestry, delve, whispers of, steeped in, looms, enigmatic, ever-shifting,
      intricate, vibrant, palpable, vast, expansive, numerous, various), no moralizing
      closers, and no breathless 4-clause run-on sentences chained with commas and "and".

    Editorial triage and structure:
    - Cut ephemeral dungeon-crawl and session trivia: tactical room geometry (skylights,
      sightlines, service stair placement, room numbers 101-128), minor props (cones,
      motorless pallets, elevator button labels), temporary logistics (exact fuel barrel
      counts, berth numbers, banquet reservation rules, how to hook up a fuel tank), and
      step-by-step investigative clue chains.
    - Keep every lasting canon fact, major relationship, origin, goal, and current state
      from `draft_body` (especially anything new compared to `baseline_body`). Never invent
      facts not in `draft_body` or `baseline_body`.
    - Setting glossary: in Færrin, a **Divine Raiment** (`raiment`) is an aura or halo of
      divine light, never physical clothing, robes, a cloak, a garment, or fabric. Always
      keep the word "raiment" accurately instead of paraphrasing it as clothing.
    - Never mention sessions, campaigns, or game mechanics (resistances, HP, AC, levels,
      conditions as rules terms, dice, shop prices).
    - Length targets:
      * People (`People/...` or `.../People/...`): 150-250 words, stay under 300 words.
      * Small places, minor orgs, stubs: 80-200 words (a tight 2-sentence stub is fine).
      * Major hubs, large places, orgs, phenomena: 250-500 words; add clear `##` headings
        once a page exceeds ~250-300 words so it is scannable.
      * Bestiary pages (`Bestiary/...`): keep one concise `##` section per creature
        (~60-120 words each).
    - Preserve existing valid `[[Target]]` / `[[Target|label]]` wiki links for every
      subject still mentioned in the edited body; never invent new link targets that were
      not in `draft_body` or `baseline_body`.
    - Return ONLY the edited body (no YAML `---` frontmatter, no markdown code fences, no
      commentary)."""

    page_path: str = dspy.InputField(desc="wiki path, e.g. People/Argyle or Org/The Accord")
    baseline_body: str = dspy.InputField(
        desc="the page body before this session (empty string if newly created)"
    )
    draft_body: str = dspy.InputField(
        desc="the RLM agent's draft body after incorporating the new session"
    )
    feedback: str = dspy.InputField(
        desc="empty on first attempt; validation or style issues to fix on retry"
    )
    edited_body: str = dspy.OutputField(
        desc="the clean, edited vellum page body (no YAML frontmatter, no code fences)"
    )


@dataclass
class EditorReport:
    """Summary of one post-RLM editorial pass."""

    edited: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    fallback: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "edited": list(self.edited),
            "unchanged": list(self.unchanged),
            "fallback": dict(self.fallback),
        }


def _split_frontmatter(text: str) -> tuple[str, str]:
    """Return ``(frontmatter_block, body)`` preserving frontmatter verbatim."""
    m = _FRONTMATTER.match(text)
    if m is None:
        return "", text
    return text[: m.end()], text[m.end() :]


def _clean_output(raw: str) -> str:
    """Strip stray fences and any accidental frontmatter the model echoed back."""
    text = raw.strip()
    m = _FENCE.match(text)
    if m is not None:
        text = m.group(1).strip()
    _, body = _split_frontmatter(text)
    return body.strip()


def _directive_counts(body: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name in _DIRECTIVE_NAME.findall(body):
        counts[name] = counts.get(name, 0) + 1
    return counts


def _validate_candidate(
    key: str,
    candidate: str,
    *,
    baseline_body: str,
    draft_body: str,
    validator: Validator,
) -> str | None:
    """Return an error message if ``candidate`` violates any editorial safety check."""
    _, body = _split_frontmatter(candidate)
    if not body.strip():
        return "edited body is empty"

    # Preserve any @deity / @handout / etc. directives from the draft.
    expected_dirs = _directive_counts(draft_body)
    actual_dirs = _directive_counts(body)
    missing = [f"@{name}" for name, n in expected_dirs.items() if actual_dirs.get(name, 0) < n]
    if missing:
        return f"dropped vellum directive block(s): {', '.join(missing)}"

    # Strictly forbid newly introduced em-dashes / ' -- ' compared to the pre-session baseline.
    baseline_dashes = len(_DASH_PUNCT.findall(_prose_body(baseline_body)))
    new_dashes = len(_DASH_PUNCT.findall(_prose_body(body)))
    if new_dashes > baseline_dashes:
        added = new_dashes - baseline_dashes
        return (
            f"contains {added} newly added em-dash/' -- ' punctuation mark(s); "
            "replace them with commas, periods, colons, or parentheses"
        )

    with tempfile.TemporaryDirectory(prefix="heartwood-editor-") as tmp:
        probe = Path(tmp) / f"{key}{PAGE_SUFFIX}"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(candidate, encoding="utf-8")
        report = validator(tmp)
        if report is not None:
            return f"vellum validator rejected page: {report.replace(tmp + '/', '').strip()}"
    return None


def _edit_one(
    key: str,
    *,
    frontmatter: str,
    baseline_body: str,
    draft_body: str,
    editor_lm: object,
    validator: Validator,
    unresolved_before: set[str],
    check_unresolved: Callable[[str, str], set[str]] | None,
) -> tuple[str, str | None, str | None]:
    """Run up to two attempts on one page. Returns ``(key, accepted_text, fallback_reason)``."""
    predict = dspy.Predict(EditWikiPage)
    feedback = ""
    last_error = "unknown error"

    for attempt in range(2):
        try:
            with dspy.context(lm=editor_lm):
                pred = predict(
                    page_path=key,
                    baseline_body=baseline_body,
                    draft_body=draft_body,
                    feedback=feedback,
                )
            raw = str(getattr(pred, "edited_body", "") or "")
        except (
            AdapterParseError,
            OpenAIError,
            RuntimeError,
            ValueError,
            OSError,
            TimeoutError,
        ) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            log.warning(
                "heartwood editor failed on %s (attempt %d): %s",
                key,
                attempt + 1,
                last_error,
            )
            return key, None, last_error

        cleaned = _clean_output(raw)
        sep = "\n" if frontmatter and not frontmatter.endswith("\n\n") else ""
        candidate = f"{frontmatter}{sep}{cleaned}\n"

        err = _validate_candidate(
            key,
            candidate,
            baseline_body=baseline_body,
            draft_body=draft_body,
            validator=validator,
        )
        if err is None and check_unresolved is not None:
            new_broken = sorted(check_unresolved(key, candidate) - unresolved_before)
            if new_broken:
                err = "introduced unresolved link(s): " + ", ".join(new_broken)

        if err is None:
            return key, candidate, None

        last_error = err
        feedback = f"Fix this issue from your previous draft: {err}"
        log.info("heartwood editor retry on %s: %s", key, err)

    log.warning("heartwood editor fell back to RLM draft on %s: %s", key, last_error)
    return key, None, last_error


def _collect_targets(ws: Workspace) -> list[tuple[str, str | None]]:
    """Return sorted ``(staging_path, baseline_path | None)`` pairs touched by the RLM."""
    cs = ws.changeset()
    targets: list[tuple[str, str | None]] = [
        *((path, None) for path in cs.created),
        *((path, path) for path in cs.updated),
        *((mv.dst, mv.src) for mv in cs.moved if mv.edited),
    ]
    targets.sort(key=lambda item: item[0])
    return targets


def _make_link_checker(ws: Workspace) -> Callable[[str, str], set[str]]:
    """Build a thread-safe unresolved-link checker from staging's current page set."""
    from astra_akasha_backend.corpus import load_corpus
    from astra_akasha_backend.crossref import index_pages, resolve_target
    from astra_vellum_lang import extract_metadata

    by_path, by_stem = index_pages(load_corpus(ws.content_dir))

    def check_unresolved(_key: str, candidate_text: str) -> set[str]:
        meta = extract_metadata(candidate_text)
        return {
            f"[[{ref.target}]]"
            for ref in meta.crossrefs
            if resolve_target(ref.target, by_path, by_stem) is None
        }

    return check_unresolved


@dataclass(frozen=True)
class _EditJob:
    key: str
    draft_text: str
    frontmatter: str
    baseline_body: str
    draft_body: str
    unresolved_before: set[str]


def _snapshot_jobs(
    ws: Workspace,
    targets: list[tuple[str, str | None]],
    check_unresolved: Callable[[str, str], set[str]],
) -> list[_EditJob]:
    jobs: list[_EditJob] = []
    for key, base_key in targets:
        draft_text = ws.file(key).read_text(encoding="utf-8")
        fm, draft_body = _split_frontmatter(draft_text)
        baseline_body = ""
        if base_key is not None:
            base_file = ws.baseline_dir / f"{base_key}{PAGE_SUFFIX}"
            if base_file.is_file():
                _, baseline_body = _split_frontmatter(base_file.read_text(encoding="utf-8"))
        jobs.append(
            _EditJob(
                key=key,
                draft_text=draft_text,
                frontmatter=fm,
                baseline_body=baseline_body,
                draft_body=draft_body,
                unresolved_before=check_unresolved(key, draft_text),
            )
        )
    return jobs


def polish_touched_pages(
    ws: Workspace,
    *,
    editor_lm: object,
    validator: Validator,
    max_workers: int = _MAX_WORKERS,
) -> EditorReport:
    """Run the post-RLM editorial pass over every page created or updated in ``ws``.

    Writes accepted edits back into ``ws`` via ``ws.write`` in deterministic sorted order.
    """
    targets = _collect_targets(ws)
    report = EditorReport()
    if not targets:
        return report

    check_unresolved = _make_link_checker(ws)
    jobs = _snapshot_jobs(ws, targets, check_unresolved)

    def run_job(job: _EditJob) -> tuple[str, str | None, str | None]:
        return _edit_one(
            job.key,
            frontmatter=job.frontmatter,
            baseline_body=job.baseline_body,
            draft_body=job.draft_body,
            editor_lm=editor_lm,
            validator=validator,
            unresolved_before=job.unresolved_before,
            check_unresolved=check_unresolved,
        )

    draft_by_key = {j.key: j.draft_text for j in jobs}
    if len(jobs) == 1 or max_workers <= 1:
        results = [run_job(j) for j in jobs]
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(jobs))) as pool:
            results = list(pool.map(run_job, jobs))

    for key, accepted, fallback_reason in results:
        if fallback_reason is not None or accepted is None:
            report.fallback[key] = fallback_reason or "empty output"
        elif accepted == draft_by_key[key]:
            report.unchanged.append(key)
        else:
            ws.write(key, accepted)
            report.edited.append(key)

    return report

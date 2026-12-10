"""Pure helpers supporting ``prompts.py``: scene-boundary midpoint selection and
multi-segment Pass B user-content assembly.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .models import GroundingEntry

#: ~chars of wiki text to include, most-central first.
GROUNDING_BUDGET = 24_000


def render_cleaned_transcript(
    turns: list[tuple[int, str, str]],
    *,
    include_midpoint: bool = False,
    midpoint_line_ids: Sequence[int] | None = None,
) -> str:
    if not include_midpoint or len(turns) < 2:
        return "\n".join(f"{speaker}: {text}" for _, speaker, text in turns)
    split_idx = find_midpoint_turn_index(turns, midpoint_line_ids)
    lines: list[str] = []
    for i, (_, speaker, text) in enumerate(turns):
        if i == split_idx:
            lines.append("\n--- MIDPOINT OF SESSION ---\n")
        lines.append(f"{speaker}: {text}")
    return "\n".join(lines)


def prepare_user_sections(
    grounding: list[GroundingEntry],
    continuity_block: str,
    brief_block: str,
) -> tuple[str, str | None]:
    if brief_block.strip() != "":
        return f"{brief_block.strip()}\n\n---\n\n", None
    wiki_parts: list[str] = []
    used = 0
    for g in grounding:
        if used >= GROUNDING_BUDGET:
            break
        excerpt = g.text[: max(0, GROUNDING_BUDGET - used)]
        if excerpt.strip() == "":
            continue
        wiki_parts.append(f"### {g.title}\n{excerpt}")
        used += len(excerpt)
    wiki = (
        "\n\n".join(wiki_parts)
        if wiki_parts
        else "(no matching wiki pages for this session's references)"
    )
    continuity = "" if continuity_block.strip() == "" else f"{continuity_block.strip()}\n\n---\n\n"
    return continuity, wiki


def find_midpoint_turn_index(
    turns: Sequence[tuple[int, str, str]],
    moment_line_ids: Sequence[int] | None = None,
) -> int:
    """Choose the turn index where ``--- MIDPOINT OF SESSION ---`` should be inserted.

    When ``moment_line_ids`` (the starting line ids of producer-brief moments) are given,
    prefers the moment boundary closest to 50% of total transcript words within the
    35%–65% band so Part 1 ends cleanly between scenes rather than mid-fight. Falls back
    to the first turn at or past 50% of total words.
    """
    if len(turns) < 2:
        return 0
    word_counts = [len(text.split()) for _, _, text in turns]
    total_words = sum(word_counts)
    half = total_words / 2

    cum_before: list[int] = []
    seen = 0
    for wc in word_counts:
        cum_before.append(seen)
        seen += wc

    if moment_line_ids and total_words > 0:
        low, high = total_words * 0.35, total_words * 0.65
        best_idx: int | None = None
        best_dist = float("inf")
        for target_lid in moment_line_ids:
            idx = next((i for i, (lid, _, _) in enumerate(turns) if lid >= target_lid), None)
            if idx is None or idx == 0 or idx >= len(turns):
                continue
            words_before = cum_before[idx]
            if low <= words_before <= high:
                dist = abs(words_before - half)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
        if best_idx is not None:
            return best_idx

    for i in range(1, len(turns)):
        if cum_before[i] >= half:
            return i
    return len(turns) - 1


def build_dressing_user_content(
    transcript: str,
    *,
    used_tags: Mapping[str, Mapping[str, int]] | None = None,
    prior_titles: Sequence[str] | None = None,
    title_context: str = "",
    is_final_segment: bool = False,
) -> str:
    """Wrap Pass A's raw transcript as the user content for a Pass B dressing call.

    For multi-segment Pass B runs:
    - ``used_tags`` carries per-speaker tag counts already emitted in earlier segments so
      tag habits stay varied across the whole episode instead of resetting per segment.
    - On the final segment (``is_final_segment=True`` with ``prior_titles``), instructs
      the typesetter to choose one evocative title for the WHOLE episode, given earlier
      segment titles and optional ``title_context`` (synopsis + key moments).
    """
    notes: list[str] = []
    if used_tags:
        lines = []
        for speaker, counts in used_tags.items():
            if not counts:
                continue
            summary = ", ".join(
                f"{tag}×{n}" for tag, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            )
            lines.append(f"- {speaker}: {summary}")
        if lines:
            notes.append(
                "TAGS ALREADY USED IN EARLIER SEGMENTS (keep tags varied — avoid repeating "
                "overused direction tags for the same speaker):\n" + "\n".join(lines)
            )
    if is_final_segment and prior_titles:
        title_lines = [
            "FINAL SEGMENT — TITLE FOR THE WHOLE EPISODE:",
            "Choose the single best short, evocative title covering the WHOLE episode "
            "(you may pick or refine an earlier segment's candidate or invent a stronger "
            "one from the later scenes).",
            "Earlier segment title candidates: " + " | ".join(f'"{t}"' for t in prior_titles),
        ]
        if title_context.strip():
            title_lines.append(title_context.strip())
        notes.append("\n".join(title_lines))

    prefix = ("\n\n".join(notes) + "\n\n---\n\n") if notes else ""
    return f"{prefix}RAW TRANSCRIPT (format this as-is; do not improve it):\n\n{transcript}"

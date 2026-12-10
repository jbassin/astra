"""Dialogue chunking — dialogue-aware packing for ElevenLabs Text-to-Dialogue.

ElevenLabs Text-to-Dialogue caps chars/request per model (~2,000 on v3; 1,800 configured
for both v3 and v4), so a full episode is split into chunks. Rather than blindly cutting at
the last turn under budget — which can drop a chunk seam right in the middle of an
em-dash cut-off, an `[interrupts]` cue, or a question-and-answer pair — `chunk_turns`
searches the tail window of each chunk (65%–100% of budget) for the cleanest conversational
boundary, breaking ties toward fuller chunks.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ..models import ScriptTurn
from .tags import strip_audio_tags

DEFAULT_DIALOGUE_BUDGET = 1800

#: Minimum fraction of ``budget`` a chunk must fill before searching for a cleaner split.
_MIN_FILL_RATIO = 0.65
#: Budgets smaller than this use pure greedy packing (keeps tiny test budgets predictable).
_SMART_SPLIT_MIN_BUDGET = 400

_CUTOFF_END_RE = re.compile(r"(?:—|–|--|-)\s*$")
_ELLIPSIS_END_RE = re.compile(r"(?:\.\.\.|…)\s*$")
_OVERLAP_START_RE = re.compile(r"^\s*\[(?:interrupts|overlapping)\]", re.IGNORECASE)


def boundary_penalty(prev: ScriptTurn, nxt: ScriptTurn) -> int:
    """Heuristic cost of placing a TTS chunk seam between ``prev`` and ``nxt``.

    Lower is better:
    - +100 for cutting mid-interruption (trailing dash on ``prev`` or ``[interrupts]`` on ``nxt``)
    - +50 for splitting a direct question from its answer
    - +25 for detaching a short <=3-word backchannel from what it reacts to
    - +10 for splitting on a trailing ellipsis
    - -15 bonus for a clean sentence end followed by a substantive new thought (>=12 words)
    """
    prev_spoken = strip_audio_tags(prev.text).strip()
    nxt_spoken = strip_audio_tags(nxt.text).strip()
    nxt_words = len(nxt_spoken.split())

    penalty = 0
    if _CUTOFF_END_RE.search(prev_spoken) or _OVERLAP_START_RE.search(nxt.text):
        penalty += 100
    if prev_spoken.endswith("?"):
        penalty += 50
    if 0 < nxt_words <= 3:
        penalty += 25
    if _ELLIPSIS_END_RE.search(prev_spoken):
        penalty += 10
    if penalty == 0 and prev_spoken.endswith((".", "!")) and nxt_words >= 12:
        penalty -= 15
    return penalty


def chunk_turns(
    turns: list[ScriptTurn],
    budget: int = DEFAULT_DIALOGUE_BUDGET,
    length_of: Callable[[ScriptTurn], int] | None = None,
) -> list[list[ScriptTurn]]:
    """Group consecutive turns into chunks under ``budget`` chars, preserving order.

    A single over-budget turn becomes its own chunk (turns are never split). For realistic
    budgets (>= 400 chars), searches the chunk's tail window (65%–100% of budget) for the
    cleanest dialogue boundary via :func:`boundary_penalty`, preferring fuller chunks on ties.
    """
    if not turns:
        return []
    measure = length_of if length_of is not None else (lambda t: len(t.text))
    lengths = [measure(t) for t in turns]
    n = len(turns)
    min_fill = budget * _MIN_FILL_RATIO
    smart = budget >= _SMART_SPLIT_MIN_BUDGET

    chunks: list[list[ScriptTurn]] = []
    start = 0
    while start < n:
        # Greedily advance to the furthest turn that fits within `budget` (at least 1 turn).
        used = lengths[start]
        max_end = start + 1
        while max_end < n and used + lengths[max_end] <= budget:
            used += lengths[max_end]
            max_end += 1

        # Remaining turns all fit in this final chunk — emit as-is.
        if max_end == n or not smart or max_end - start < 2:
            chunks.append(turns[start:max_end])
            start = max_end
            continue

        # Search candidate cut points inside [min_fill, budget] for the cleanest boundary.
        best_end = max_end
        best_key = (boundary_penalty(turns[max_end - 1], turns[max_end]), -used)
        acc = 0
        for end in range(start + 1, max_end):
            acc += lengths[end - 1]
            if acc < min_fill:
                continue
            cand_key = (boundary_penalty(turns[end - 1], turns[end]), -acc)
            if cand_key < best_key:
                best_key = cand_key
                best_end = end

        chunks.append(turns[start:best_end])
        start = best_end

    return chunks

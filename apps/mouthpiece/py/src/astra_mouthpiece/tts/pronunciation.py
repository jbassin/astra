"""Pronunciation lexicon — ported verbatim from caster `tts/pronunciation.ts`.

Maps an invented proper noun (Faerrin/Pathfinder names TTS mangles) → its IPA,
injected inline as `/…/`, which ElevenLabs honors. Only meaningful on the dialogue
path — the mock would read the slashes aloud. The terms are the `ipa=` properties
of the canonical-names `defs.kdl` (`astra_lexicon.load_pronunciations`).
"""

from __future__ import annotations

import re

#: term → IPA.
Lexicon = dict[str, str]


_TAG_SPAN = re.compile(r"(\[[^\]]*\])")


def apply_pronunciations(text: str, lexicon: Lexicon) -> str:
    """Wrap known terms in inline IPA (`/ipa/`) for v3/v4. Each term once per turn
    (first whole-word occurrence, case-insensitive, longest term first); never rewrites
    text inside existing `[audio tags]` or inside an already-substituted `/ipa/` span."""
    if not lexicon:
        return text

    # Normalize keys case-insensitively (longest first so multi-word terms win over
    # substrings; first-seen entry wins when the lexicon has case duplicates).
    ipa_by_cf: dict[str, str] = {}
    ordered_terms: list[str] = []
    for term in sorted(lexicon.keys(), key=len, reverse=True):
        cf = term.casefold()
        if cf not in ipa_by_cf:
            ipa_by_cf[cf] = lexicon[term]
            ordered_terms.append(term)

    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(t) for t in ordered_terms) + r")\b",
        re.IGNORECASE,
    )

    # Split on [..] tag spans; with a capturing group, tag spans land on odd
    # indices and are left untouched. Single-pass regex substitution per segment
    # guarantees already-emitted `/ipa/` text is never re-scanned.
    parts = _TAG_SPAN.split(text)
    applied: set[str] = set()

    def _replace(match: re.Match[str]) -> str:
        cf = match.group(0).casefold()
        if cf in applied:
            return match.group(0)
        applied.add(cf)
        return f"/{ipa_by_cf[cf]}/"

    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = pattern.sub(_replace, parts[i])
    return "".join(parts)

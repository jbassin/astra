"""Pronunciation lexicon — ported from caster `tts/pronunciation.ts` and hardened.

Maps an invented proper noun (Faerrin/Pathfinder names TTS mangles) → its IPA,
injected inline as `/…/`, which ElevenLabs honors. Only meaningful on the dialogue
path — the mock would read the slashes aloud. The terms are the `ipa=` properties
of the canonical-names `defs.kdl` (`astra_lexicon.load_pronunciations`).

Hardening (2026-12): ligature/diacritic folding (`Færrin` matches `Faerrin`,
`Anais` matches `Anaïs`) and a diagnostic helper reporting `brief.lore` terms that
still lack an `ipa=` entry in `defs.kdl`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

#: term → IPA.
Lexicon = dict[str, str]


_TAG_SPAN = re.compile(r"(\[[^\]]*\])")

_LIGATURE_MAP = str.maketrans(
    {
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "ß": "ss",
    }
)


def _fold_term(text: str) -> str:
    """Fold case, ligatures (`æ`→`ae`, `œ`→`oe`), and combining diacritics for matching."""
    expanded = text.translate(_LIGATURE_MAP)
    decomposed = unicodedata.normalize("NFKD", expanded)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold()


def _term_pattern_fragment(term: str) -> str:
    """Build a case-insensitive regex fragment for ``term`` that also matches ligature
    variants (`ae` ↔ `æ`, `oe` ↔ `œ`) and accented/unaccented Latin letters."""
    folded = _fold_term(term)
    out: list[str] = []
    i = 0
    n = len(folded)
    while i < n:
        pair = folded[i : i + 2]
        if pair == "ae":
            out.append("(?:ae|æ)")
            i += 2
            continue
        if pair == "oe":
            out.append("(?:oe|œ)")
            i += 2
            continue
        ch = folded[i]
        if ch.isalpha():
            # Match the ASCII base letter plus common precomposed/combining accented forms.
            out.append(_accent_class(ch))
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


_ACCENT_VARIANTS: dict[str, str] = {
    "a": "[aàáâãäå]",
    "e": "[eèéêë]",
    "i": "[iìíîï]",
    "o": "[oòóôõö]",
    "u": "[uùúûü]",
    "c": "[cç]",
    "n": "[nñ]",
    "y": "[yýÿ]",
}


def _accent_class(ch: str) -> str:
    return _ACCENT_VARIANTS.get(ch, re.escape(ch))


def apply_pronunciations(text: str, lexicon: Lexicon) -> str:
    """Wrap known terms in inline IPA (`/ipa/`) for v3/v4. Each term once per turn
    (first whole-word occurrence, case/diacritic/ligature-insensitive, longest term first);
    never rewrites text inside existing `[audio tags]` or inside an already-substituted
    `/ipa/` span."""
    if not lexicon:
        return text

    # Normalize keys by folded form (longest first so multi-word terms win over
    # substrings; first-seen entry wins when the lexicon has case/ligature duplicates).
    ipa_by_fold: dict[str, str] = {}
    ordered_terms: list[str] = []
    for term in sorted(lexicon.keys(), key=len, reverse=True):
        folded = _fold_term(term)
        if folded and folded not in ipa_by_fold:
            ipa_by_fold[folded] = lexicon[term]
            ordered_terms.append(term)
    if not ordered_terms:
        return text

    pattern = re.compile(
        r"\b(?:" + "|".join(_term_pattern_fragment(t) for t in ordered_terms) + r")\b",
        re.IGNORECASE,
    )

    # Split on [..] tag spans; with a capturing group, tag spans land on odd
    # indices and are left untouched. Single-pass regex substitution per segment
    # guarantees already-emitted `/ipa/` text is never re-scanned.
    parts = _TAG_SPAN.split(text)
    applied: set[str] = set()

    def _replace(match: re.Match[str]) -> str:
        folded = _fold_term(match.group(0))
        if folded in applied:
            return match.group(0)
        ipa = ipa_by_fold.get(folded)
        if ipa is None:
            return match.group(0)
        applied.add(folded)
        return f"/{ipa}/"

    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = pattern.sub(_replace, parts[i])
    return "".join(parts)


def unmatched_lore_terms(names: Iterable[str], lexicon: Lexicon) -> list[str]:
    """Return unique lore names from ``names`` that have no matching entry in ``lexicon``
    (after ligature/diacritic folding and stripping parenthetical glosses/leading 'The ')."""
    covered = {_fold_term(k) for k in lexicon}
    missing: list[str] = []
    seen: set[str] = set()
    for raw in names:
        clean = re.sub(r"\s*\([^)]*\)\s*", " ", raw).strip()
        if not clean:
            continue
        folded = _fold_term(clean)
        bare = folded.removeprefix("the ").strip()
        if folded in covered or bare in covered:
            continue
        if folded in seen:
            continue
        seen.add(folded)
        missing.append(clean)
    return missing

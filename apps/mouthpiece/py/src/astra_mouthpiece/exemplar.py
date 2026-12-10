"""Unrelated mid-conversation dialogue exemplars Pass A copies its spoken rhythm from.

A pool of distinct mid-scene snippets (never cold-opens or closing formulas) selected
deterministically per session so Gemini 4 Neon matches the spoken texture — short turns,
1-to-3-word backchannels, two-host stretches where the third sits out, natural hand-offs,
and occasional brief disagreement — without cloning one opening choreography every week.
"""

from __future__ import annotations

import hashlib


def _exemplar_0(a: str, b: str, c: str) -> str:
    """Two-host riff (A + B for 6 turns before C jumps in), backchannels, mild disagreement."""
    return "\n".join(
        (
            f"{a}: ...so he walks straight up to the, uh, the lantern post holding this soggy "
            "salt permit, boots still dripping from the canal.",
            f"{b}: Coal permit.",
            f"{a}: Coal permit, right, and there's just this puddle growing around his ankles "
            "while he squints into the fog like he works there.",
            f"{b}: He rolled terrible on the disguise and committed anyway.",
            f"{a}: Honestly I respect it. If you're already wet, double down.",
            f"{b}: No, that's how you get thrown in the harbor. Only reason it worked is the "
            "warden wasn't looking at the paper.",
            f"{a}: Right— he was staring at the bronze seal on Torin's coat. The one from "
            "the, uh...",
            f"{b}: Red Lantern guild.",
            f"{c}: Who are the Red Lanterns, though? Harbor police, or smugglers?",
            f"{b}: Smugglers who bought half the council twenty years back.",
            f"{a}: Basically run the east piers.",
            f"{c}: Oh no.",
            f"{b}: Mm. And the dockwarden owes them money, so his whole posture just drops.",
            f"{c}: Wait— did Torin actually plan that, or did he just forget to take the coat "
            "off? Because Mira was already down to—",
            f"{a}: One spell slot, yeah. Total accident. Best bad call they've made all month, "
            "well, top three.",
            f"{b}: Saved them a warehouse fight they were not dressed for.",
        )
    )


def _exemplar_1(a: str, b: str, c: str) -> str:
    """B + C stretch (A listens for 6 turns), quick backchannels, tactical game read."""
    return "\n".join(
        (
            f"{b}: The clever part wasn't even the lockpick. It was leaving the shutters "
            "half-latched so the watchman assumed it was the wind.",
            f"{c}: And that kept them out of initiative for the whole courtyard?",
            f"{b}: Whole courtyard.",
            f"{c}: Huge. Because if that patrol sounds the bell, they're fighting two floors "
            "at once with nobody healed up.",
            f"{b}: Right. Although I'm not convinced the watchman actually bought it.",
            f"{c}: Why? He walked past.",
            f"{b}: He paused by the drainpipe and checked his pocket watch twice. People don't "
            "check the time at a rattling shutter.",
            f"{a}: Oh, come on, you think he's on the— the magistrate's payroll, or what?",
            f"{b}: Not the magistrate. The bell-ringers.",
            f"{a}: Ohh, yeah, okay, I forgot they have their own—",
            f"{c}: Wait, who are the bell-ringers? You mentioned them last week, right, the "
            "tower union?",
            f"{b}: Guild of wardens who own the curfew bells. If they're running their own "
            "smuggling shift at midnight, the last thing that guy wants is a loud fight.",
            f"{c}: Oh, so he saw them and looked away on purpose.",
            f"{a}: Look at that, professional courtesy between burglars.",
            f"{b}: Mm.",
        )
    )


def _exemplar_2(a: str, b: str, c: str) -> str:
    """C leads mid-thought, A + C stretch, B drops crisp dry interjections, natural cut-off."""
    return "\n".join(
        (
            f"{c}: Honestly the part that stressed me out was when Vesper burned her last "
            "scroll on the bridge instead of saving it for the vault.",
            f"{a}: I mean, the bridge was actively on fire.",
            f"{c}: Sure, but they had rope! You burn a third-rank spell on a rope problem and "
            "then ten minutes later you're staring at an iron door with nothing left.",
            f"{a}: Well, yeah, except Kael was dangling off the— the splintered plank with "
            "thirty pounds of stolen candlesticks in his pack, so...",
            f"{c}: Drop the candlesticks!",
            f"{a}: Have you met Kael? He would drown clutching brass.",
            f"{b}: Silver-plated. Not even real silver.",
            f"{a}: Silver-plated, right, even worse. And Vesper just goes, fine, freeze the "
            "rafters, we're taking the idiot and the tableware.",
            f"{c}: Unbelievable.",
            f"{b}: Worked, though. The smoke hid them from the river barge.",
            f"{a}: Wait, I thought the barge already spotted—",
            f"{b}: Spotted the fire. Never spotted the rope.",
            f"{a}: Oh, right. That's actually kind of brilliant by accident.",
            f"{c}: Still cost them the scroll. They're going to feel that downstairs.",
        )
    )


def _exemplar_3(a: str, b: str, c: str) -> str:
    """A + B riffing on an NPC motive, mild pushback, C asking a sharp lore follow-up."""
    return "\n".join(
        (
            f"{a}: See, I bought the ferryman's whole act right up until he refused the gold. "
            "Nobody on the salt road turns down double fare unless—",
            f"{b}: Unless the fare isn't what he's collecting.",
            f"{a}: Exactly! He wanted the lantern. Which, fine, creepy old guy wants a fancy "
            "brass lamp, whatever—",
            f"{b}: It wasn't the lamp. He asked for the wick.",
            f"{a}: Wait, just the wick?",
            f"{b}: Just the charred bit. Didn't even touch the housing.",
            f"{a}: Oh. Yeah, okay, I completely missed that, that's way worse.",
            f"{b}: Mm.",
            f"{c}: Hold on, why is a charred wick worse? Is that a ritual focus thing, or is "
            "the oil in that lamp from somewhere specific?",
            f"{b}: Tallow from the drowned abbey. Burns once, remembers who lit it.",
            f"{c}: So whoever holds the wick can track whoever lit the lamp.",
            f"{a}: Which was Rowan. Rowan lit it in the cellar.",
            f"{c}: Oh god.",
            f"{a}: And Rowan's just sitting in the boat tipping his hat like he got a bargain.",
            f"{b}: I still think the ferryman might be trying to keep them away from the "
            "north shore, not turn them in.",
            f"{a}: No way. Nobody creeps around collecting magic ash out of kindness.",
        )
    )


_EXEMPLAR_BUILDERS = (_exemplar_0, _exemplar_1, _exemplar_2, _exemplar_3)


def exemplar_count() -> int:
    """Number of distinct mid-conversation exemplars in the pool."""
    return len(_EXEMPLAR_BUILDERS)


def render_spoken_exemplar(a: str, b: str, c: str, *, seed: str | None = None) -> str:
    """Mid-conversation dialogue showing the spoken rhythm (one turn per line).

    When ``seed`` (typically the session id) is supplied, deterministically selects one
    exemplar from the pool so back-to-back episodes do not clone the same beat pattern.
    """
    if not seed:
        return _EXEMPLAR_BUILDERS[0](a, b, c)
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(_EXEMPLAR_BUILDERS)
    return _EXEMPLAR_BUILDERS[idx](a, b, c)

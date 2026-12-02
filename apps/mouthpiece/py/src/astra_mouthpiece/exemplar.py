"""The unrelated example dialogue Pass A copies the spoken rhythm from (2026-12-01).

It shows the texture (short turns, hand-offs, a question that turns the scene) on a made-up
game, so Neon matches the rhythm without borrowing the topic.
"""

from __future__ import annotations


def render_spoken_exemplar(a: str, b: str, c: str) -> str:
    """Short unrelated dialogue showing the spoken rhythm (one turn per line)."""
    return "\n".join(
        (
            f"{a}: Okay, the part that broke me was when Torin tried to bluff the dockwarden "
            "with a forged salt permit. Just walked right up to the, uh, the lantern post "
            "holding this soggy piece of parchment.",
            f"{b}: Coal permit.",
            f"{a}: Coal permit, right, and he's doing the whole squinting-into-the-fog routine "
            "like he works there, except his boots are still dripping from the canal, so there's "
            "just this puddle growing around his ankles while he talks.",
            f"{c}: Nobody checked his boots before he walked up?",
            f"{b}: Nobody thought of it. He rolled terrible on the disguise and just committed "
            "anyway.",
            f"{c}: Oh no.",
            f"{a}: No, it's better than that, because the warden isn't even looking at the paper, "
            "he's staring at the— the bronze seal on Torin's coat. The one from the, uh...",
            f"{b}: The Red Lantern guild.",
            f"{a}: Yeah, and Torin completely forgot he was still wearing it. Best bad call "
            "they've made all month. Well, top three.",
            f"{c}: Who are the Red Lanterns, though? Are they like harbor police, or criminals?",
            f"{b}: Neither, really. Smugglers who bought half the city council twenty years back.",
            f"{a}: Yeah, they basically run the east piers.",
            f"{b}: And the dockwarden owes them money. So the second he sees that pin, his whole "
            "posture drops.",
            f"{c}: So Torin accidentally intimidated him by forgetting to take off his coat?",
            f"{b}: Pretty much. Saved them a whole warehouse fight they were definitely not "
            "dressed for.",
            f"{c}: That had to be huge for their resources, too, because Mira was already down to—",
            f"{a}: One spell slot, yeah. If that warden blows his whistle, they are swimming "
            "back out the harbor.",
            f"{b}: Mm. Probably without the compass.",
            f"{c}: Does the warden even know they're not actually with the guild, or is he going "
            "to report back to someone...",
        )
    )

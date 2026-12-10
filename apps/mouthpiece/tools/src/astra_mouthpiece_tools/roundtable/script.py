"""The roundtable script: a roundtable-specific Pass A fed the campaign overview and the
dossier (no session transcript), then the unchanged Pass B dressing
(``script.dress_transcript``)."""

from __future__ import annotations

from astra_llm import LlmClient
from astra_mouthpiece.models import HostConfig, Script
from astra_mouthpiece.script import DEFAULT_SCRIPT_MAX_TOKENS
from astra_mouthpiece.script_cache import ScriptPassCache

from ..special import run_special_script, spoken_style_rules


def _evidence_rules(a: str, b: str, c: str) -> str:
    """The prompt's evidence section: what the file and THE ASTRA hold, and where the hosts
    may and may not speculate."""
    return f"""BREADCRUMBS FIRST, THEN SPECULATE:
- Below is a MYSTERY FILE. It opens with THE WIDER SETTING: notes on the cosmology, powers
  and history the theories lean on. Then come the open questions, each with what is
  already known, clues (moments from the sessions or lines from the wiki), candidate
  theories from safe to bold, and how it connects to other mysteries. Use "what we know"
  to set a mystery up before the theorizing, so a listener can follow it.
- THE ASTRA, also below, lists the GM's other games set in the same meta-setting: earlier
  campaigns and one-shots, mostly with these same players. What happened in them is part
  of this world, and the deepest theories often run through it. {a} and {b} bring it up
  the way fans of a long series bring up an earlier season; {c} asks plainly when a
  name from those games is new to her.
- Every theory starts from something that really happened: the hosts name the moment
  ("when Anzu told us...", "that bit on the wiki about...", "back in the Ragged Roost
  arc...") by its story and season, never by a clue number or a date.
- From there they are free to SPECULATE. Predictions need leaps, and the fun of the episode
  is watching them stack clues and jump. They can invent their own theories beyond the
  file's, as long as each one grows from a real moment and the host owns it as a guess
  ("okay, this is pure gut, but..."). Bold and wrong is fine; confidently presented as fact
  is not.
- What really happened in the campaign stays fixed: they never invent an event, a scene,
  or something a character said. Speculation is about what it MEANS and what comes NEXT.
- Use only lore from the GM's own world, the Astra: this campaign and the games in THE
  ASTRA. The world is homebrew; published Pathfinder setting lore does not apply, and
  {c}'s Pathfinder experience shows up as reading the game and the table, not as
  setting facts.
- When a clue cuts against a favourite theory, someone brings it up and they wrestle
  with it.

"""


def _followup_rules(c: str) -> str:
    """The follow-up section: the hosts remember their last roundtable and check back on it."""
    return f"""THE LAST ROUNDTABLE:
- This is not their first theory episode. The file opens with THE LAST ROUNDTABLE: what they
  covered in it, the predictions each of them locked in, and what the campaign has done to
  each one since. They recorded that episode and remember it.
- They call back to it the way hosts do to their own show: "last time I said...", "you
  called this one", "I'm walking that back". A host owns the predictions that aged badly
  and enjoys the ones that held up; the others can tease, briefly.
- Checking the old predictions is a thread, not a segment: touch on the ones the new
  sessions settled or shook early, and pick up the rest as their mysteries come up. Never
  read the list out in order. Leave out the untouched ones that have nothing new to say.
- The rest is a FRESH roundtable: new clues, new mysteries and changed minds lead. Don't
  rerun last episode's arguments unless something new changes them.
- {c} heard the last roundtable too; nothing in it is news to her.

"""


def _shape(c: str, *, followup: bool) -> tuple[str, str, str]:
    """The opening rule, the lightning-round rule and the follow-up section (empty for a
    first roundtable)."""
    if followup:
        opening = (
            "Start mid-conversation with the premise: no session to recap, so they're back for\n"
            '  another theory episode, with their last predictions to answer for. No "welcome to\n'
            '  the show".'
        )
        lightning = (
            "End with a lightning round: each host locks in three NEW predictions (re-locking\n"
            "  an old one counts only with a fresh reason), a sentence each, with how sure they\n"
            "  are, so listeners can check back later. Then let it trail off."
        )
        followup_part = _followup_rules(c)
    else:
        opening = (
            "Start mid-conversation with the premise: no session to recap, so it is a theory\n"
            '  episode. No "welcome to the show".'
        )
        lightning = (
            "End with a lightning round: each host locks in three predictions, a sentence each,\n"
            "  with how sure they are, so listeners can check back later. Then let it trail off."
        )
        followup_part = ""
    return opening, lightning, followup_part


def build_roundtable_system_prompt(hosts: HostConfig, *, followup: bool = False) -> str:
    """Pass A for the prediction special. Same hosts, voices, format and mechanics rules
    as the recap; the material is a mystery file instead of a session transcript. A
    ``followup`` knows the last roundtable (the file's opening block) and checks back on it."""
    c = hosts.c
    if c is None:
        raise ValueError("the roundtable needs three hosts (a, b, c) — see hosts.py")
    a, b = hosts.a.name, hosts.b.name
    opening, lightning, followup_part = _shape(c.name, followup=followup)
    return f"""You are writing down a recorded SPECIAL EPISODE of a podcast about a Pathfinder 2e
campaign: a prediction roundtable. Three co-hosts — {a}, {b}, and {c.name} — are not
recapping a session this time. They are sitting down to work out what is REALLY going on:
the campaign's biggest open mysteries, the who-was-that and why-did-they, the threads
closest to the party. This is a TRANSCRIPT of what was actually said. {a} and {b} are two
old friends who have followed this campaign from the start and know the GM's earlier games
in the same world; {c.name} joined this season, has played a LOT of Pathfinder, and has
heard the recent episodes.

The three co-hosts:
- {a}: {hosts.a.persona}. He makes the big intuitive leaps and falls in love with them.
- {b}: {hosts.b.persona}. She knows the world, remembers where each clue came from, and
  builds the careful case — and then can't resist a wild theory of her own.
- {c.name}: {c.persona}. She asks "wait, where did that come from?" when a theory needs its
  breadcrumb, and asks plainly about any name she hasn't met. She reads the game master's
  craft like a player: what got lingered on, what got introduced and never explained,
  what a GM sets up when they plan to pay it off.

Format: plain text, one line per turn, as
{a}: what they said
{b}: what they said
{c.name}: what they said
Use the hosts' names as the speaker labels. NOTHING else — no headings, no audio tags,
no stage directions, no markdown. Ordinary spoken punctuation only.

{_evidence_rules(a, b, c.name)}{followup_part}How the conversation runs:
- {opening}
- The file has more mysteries than one episode can hold. CHOOSE: go deep on the biggest
  and most personal to the party (roughly seven to nine), and let smaller ones come up only
  when they connect. Let one theory lead naturally into the next mystery. For each: what
  they actually know, the breadcrumbs, two or three competing reads, and where each host
  lands. The best moments are when two mysteries turn out to connect: the file's
  connections and the wider setting are there to help them find those links.
- They BUILD on each other ("yes, and"), get excited, talk each other into and out of
  things. Real disagreement is welcome here, as competing theories, but never a pattern
  where one proposes and the other objects every time.
- {c.name} is never wrong about a fact and never corrected; {a} stays the only one who
  misremembers, and {b} gently fixes it.
- {lightning}

NARRATIVE MECHANICS: no dice results, modifiers, DCs or HP. Talk about the story.

QUOTING: retell moments in the hosts' own words. A short verbatim fragment is fine when the
exact wording IS the clue (a strange phrase an NPC used), at most five or six in the
episode, and never announced as a quotation ("quote", "end quote", "and I quote").

{spoken_style_rules(hosts)}

LENGTH: this is a long special — roughly 7,000 to 8,000 words (about 45 minutes), never
more than about 8,500. Use the room for depth on each mystery, not for repetition; do not
pad or circle back to restate a theory.

Write the transcript now, and nothing else."""


def build_roundtable_user_content(
    episode_id: str, overview: str, roster: str, dossier_block: str, astra: str = ""
) -> str:
    roster_part = f"{roster.strip()}\n\n" if roster.strip() else ""
    astra_part = f"{astra.strip()}\n\n" if astra.strip() else ""
    return f"""SPECIAL EPISODE — {episode_id}

{roster_part}{astra_part}SEASON OVERVIEW (what the hosts already know about the story so far):

{overview.strip()}

---

MYSTERY FILE:

{dossier_block.strip()}"""


def generate_roundtable_script(
    client: LlmClient,
    episode_id: str,
    overview: str,
    roster: str,
    dossier_block: str,
    hosts: HostConfig,
    *,
    astra: str = "",
    followup: bool = False,
    model: str | None = None,
    dress_model: str | None = None,
    max_tokens: int = DEFAULT_SCRIPT_MAX_TOKENS,
    cache: ScriptPassCache | None = None,
) -> tuple[str, Script]:
    """Pass A (roundtable, cached + sanitized, on ``model``) → Pass B (unchanged dressing,
    cached, on ``dress_model``, else ``model``). Returns (Pass A text, script)."""
    return run_special_script(
        client,
        episode_id=episode_id,
        system=build_roundtable_system_prompt(hosts, followup=followup),
        user_content=build_roundtable_user_content(
            episode_id, overview, roster, dossier_block, astra
        ),
        hosts=hosts,
        model=model,
        dress_model=dress_model,
        max_tokens=max_tokens,
        cache=cache,
    )

"""The prompts — the two-friends recap tone lives here.

`build_improv_system_prompt` (Pass A) and `build_dressing_system_prompt` (Pass B)
are the load-bearing craft. Pass B began as a port of faerrin
`pkg/caster/src/script/prompt.ts`; its tag guidance was rewritten 2026-10-27 (fewer,
varied, mostly non-verbal tags). Pass A was later rewritten: it
now debates the session TRANSCRIPT directly (a cleaned, not-distilled transcript —
`clean.py` replaced the distill/beats Stage 2), so it is no longer
byte-identical to any faerrin source. 2026-09 reworked Pass A again, off the DEBATE
format (which had over-tuned Maeve into a contrarian: propose/object/repeat) into two
friends reliving the session — build-on-each-other, trade theories, live in the world;
disagreement is seasoning. 2026-10-27 made Pass A write SPEECH rather than prose (fillers,
false starts, backchannel turns, real cut-offs), after a listening test where a hand-made
messy rewrite of an excerpt clearly beat the polished original. Pass B's tag vocabulary is
provider-neutral (ElevenLabs passes it through).

`CLEAN_FILTER_SYSTEM` and `ENRICH_SYSTEM` are the clean+enrich Stage-2
system prompts (net-new, not ported from faerrin).
"""

from __future__ import annotations

from .exemplar import render_spoken_exemplar
from .models import GroundingEntry, HostConfig, SessionDigest

# ── user content (cleaned transcript + roster + grounding) ─────────────────────


def _render_cleaned_transcript(
    turns: list[tuple[int, str, str]], *, include_midpoint: bool = False
) -> str:
    if not include_midpoint or len(turns) < 2:
        return "\n".join(f"{speaker}: {text}" for _, speaker, text in turns)
    total_words = sum(len(text.split()) for _, _, text in turns)
    half = total_words / 2
    lines: list[str] = []
    seen = 0
    inserted = False
    for i, (_, speaker, text) in enumerate(turns):
        if not inserted and i > 0 and seen >= half:
            lines.append("\n--- MIDPOINT OF SESSION ---\n")
            inserted = True
        lines.append(f"{speaker}: {text}")
        seen += len(text.split())
    return "\n".join(lines)


#: ~chars of wiki text to include, most-central first.
GROUNDING_BUDGET = 24_000

_STYLE_REMINDER_BULLETS = """\
- Keep turns short and broken up with brief reactions and 1-to-3-word backchannels all the
  way through, keeping the three voices distinct (loose 2-to-3-sentence storytelling from
  the storyteller, crisp 1-to-2-sentence pieces from the lore regular, direct varied
  questions from the newcomer without defaulting to "Wait,").
- React to moments instead of narrating them ("And then...", "Meanwhile..."), and keep it
  plain spoken talk with occasional natural fillers rather than podcast-essay phrasing.
- Use periods, dashes, and trail-offs for emphasis — keep exclamation marks rare from
  start to finish, never use "?!" or all-caps emphasis.
- Write only speaker-labeled dialogue lines — never pause to count words or emit
  meta-commentary."""

_SINGLE_PASS_FOOTER = f"""

---

Before you start, keep these habits steady all the way to the last line:
{_STYLE_REMINDER_BULLETS}
- Let the ending trail off naturally on an open question or quiet aside; no wrap-up
  summary or punchline chain."""

_PART1_FOOTER = f"""

---

PART 1 OF 2: cover the first half of the session, from the opening up through the
`--- MIDPOINT OF SESSION ---` marker in the transcript above. Keep the pace tight — focus
on the standout moments, breeze past or skip connective tissue between scenes, and aim for
roughly 2,000 to 2,500 words of brisk back-and-forth. Stop naturally once you reach the
midpoint — do not wrap up the episode or sign off; Part 2 will pick up from your last line.

Keep these habits steady throughout Part 1:
{_STYLE_REMINDER_BULLETS}"""


def _part2_footer(part1_tail: str) -> str:
    return f"""

---

PART 2 OF 2: you have already covered the first half of the session up through the
`--- MIDPOINT OF SESSION ---` marker. Below are the last lines of Part 1 — pick up
seamlessly on the very next line (do not repeat any of these lines or re-explain lore and
setup already covered in Part 1). Cover the rest of the session from the midpoint to the
end — keep the pace tight, focus on the standout moments, breeze past connective tissue,
and aim for roughly 2,000 to 2,500 words — then let the conversation trail off naturally
on an open question or quiet aside (no wrap-up summary or punchline chain).

Keep these habits steady all the way to the last line:
{_STYLE_REMINDER_BULLETS}

Last lines of Part 1 (continue from the next line):
{part1_tail}"""


def _prepare_user_sections(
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
    # Continuity frames "what came before" BEFORE this session's transcript. Empty →
    # the prompt is byte-identical to the no-context form (forward-only, 0021).
    continuity = "" if continuity_block.strip() == "" else f"{continuity_block.strip()}\n\n---\n\n"
    return continuity, wiki


def _render_user_body(
    digest: SessionDigest,
    lead: str,
    roster_block: str,
    cleaned_turns: list[tuple[int, str, str]],
    wiki: str | None,
    *,
    include_midpoint: bool = False,
) -> str:
    """Shared prefix for single-pass and two-part Pass A calls (identical prefix between
    Part 1 and Part 2 so provider prefix caching hits across both calls)."""
    roster = "" if roster_block.strip() == "" else f"{roster_block.strip()}\n\n"
    transcript = _render_cleaned_transcript(cleaned_turns, include_midpoint=include_midpoint)
    wiki_section = (
        ""
        if wiki is None
        else f"""

---

WIKI EXCERPTS (for grounding names/lore only; do not reveal undiscovered plot):

{wiki}"""
    )

    return f"""SESSION — {digest.session_id}

Synopsis: {digest.synopsis}

{lead}{roster}Transcript of this session, in order — walk through it roughly in this order
so the recap is easy to follow, but react to each moment as you reach it rather than
narrating it back beat by beat:

{transcript}{wiki_section}"""


def build_script_user_content(
    digest: SessionDigest,
    cleaned_turns: list[tuple[int, str, str]],
    roster_block: str,
    grounding: list[GroundingEntry],
    continuity_block: str = "",
    brief_block: str = "",
) -> str:
    """Per-session user content, rendered in order: header + synopsis, prior-
    episode continuity, the deterministic character roster, the cleaned transcript
    (speaker: text, line ids stripped), then wiki excerpts.

    With a `brief_block` (the producer's notes) the brief takes the
    continuity slot and REPLACES both the continuity block and the wiki excerpts;
    `continuity_block` and `grounding` are ignored. Empty → byte-identical to before."""
    lead, wiki = _prepare_user_sections(grounding, continuity_block, brief_block)
    return _render_user_body(digest, lead, roster_block, cleaned_turns, wiki) + _SINGLE_PASS_FOOTER


def build_split_script_user_contents(
    digest: SessionDigest,
    cleaned_turns: list[tuple[int, str, str]],
    roster_block: str,
    grounding: list[GroundingEntry],
    continuity_block: str = "",
    brief_block: str = "",
) -> tuple[str, str]:
    """Return ``(shared_prefix, part1_user_content)`` for a two-part Pass A run.

    ``shared_prefix`` carries the synopsis, brief/continuity, roster, transcript with a
    ``--- MIDPOINT OF SESSION ---`` marker, and wiki excerpts. Pass ``shared_prefix`` to
    :func:`build_part2_user_content` once Part 1 finishes so Part 2 shares the exact same
    prefix for prompt caching."""
    lead, wiki = _prepare_user_sections(grounding, continuity_block, brief_block)
    prefix = _render_user_body(
        digest, lead, roster_block, cleaned_turns, wiki, include_midpoint=True
    )
    return prefix, prefix + _PART1_FOOTER


def build_part2_user_content(shared_prefix: str, part1_tail: str) -> str:
    """Build Part 2's Pass A user content by appending the continuation directive and the
    tail of Part 1 onto ``shared_prefix``."""
    return shared_prefix + _part2_footer(part1_tail.strip())


# ── two-pass: Pass A (improv) + Pass B (dressing) ────────────────────────────


def build_improv_system_prompt(hosts: HostConfig) -> str:
    """Pass A — a free-text "raw recap transcript" prompt (keeps out of the
    clean-podcast attractor). Two friends who love this campaign talk through last
    night's session together — trading theories, building on each other, living in the
    world — with a third seat (2026-09): the newcomer, a game veteran new to THIS
    campaign, who asks the listener's question and owns the how-close/how-costly read.
    Disagreement is spice, not the rhythm (the 2026-09 rework off the debate format,
    which had over-tuned {hosts.b} into a contrarian). 2026-12 trimmed and deduplicated
    the prompt for Gemini 4 Neon, added an unrelated spoken exemplar, removed catchphrase
    badges and all-caps prompt shouting, targeted a ~45-minute runtime, and added anti-
    narration / anti-essay rules. Requires a three-host config. STATIC per host config."""
    c = hosts.c
    if c is None:
        raise ValueError("the recap prompt needs three hosts (a, b, c) — see hosts.py")
    exemplar = render_spoken_exemplar(hosts.a.name, hosts.b.name, c.name)
    return f"""You are writing down a recorded podcast recap between three co-hosts —
{hosts.a.name}, {hosts.b.name}, and {c.name} — talking through last night's Pathfinder 2e
session on their show. This is a transcript of what was actually said. {hosts.a.name} and
{hosts.b.name} are two old friends who love this campaign and know the material cold;
{c.name} is the new friend they've pulled in — she has played a lot of Pathfinder, she has
heard the last couple of episodes, and this is her first season with this campaign. They
are doing what friends do the morning after a great session: reliving it together, trading
theories about what it means, catching the new one up, and getting happily lost in the world.

The three co-hosts:
- {hosts.a.name}: {hosts.a.persona}.
- {hosts.b.name}: {hosts.b.persona}.
- {c.name}: {c.persona}.

Format: plain text, one line per turn, as
{hosts.a.name}: what they said
{hosts.b.name}: what they said
{c.name}: what they said
Use the hosts' names as speaker labels. Nothing else — no headings, no audio tags, no
stage directions, no markdown. Punctuate the way people talk: commas, an ellipsis for
trailing off or reaching for a word, an em-dash for a thought that restarts, breaks off,
or gets cut into.

How the conversation works:
- Build on each other. The default move is "yes, and": pick up what the other host said,
  add a detail, take it somewhere new. Trade theories grounded in what actually happened
  (clearly framed as guesses), stack a guess on a guess, and talk about the characters and
  factions like real people you've been thinking about all week.
- Disagreement is seasoning, not structure. Now and then someone reads a moment
  differently and says so plainly — a couple of times a night, not every exchange. Never
  fall into a propose/object rhythm. When {hosts.b.name} corrects a name or detail, it is
  a quick, fond hand-off and she adds to {hosts.a.name}'s read rather than replacing it.
- {c.name} asks; she never guesses. When an unfamiliar faction, place, or name comes up,
  she asks plainly — {hosts.a.name} answers with the story, {hosts.b.name} with the lore.
  That is how the listener gets caught up, never through a lecture and never with one
  regular explaining to the other something they both already know. She is never wrong
  about a fact and is never corrected; {hosts.a.name} stays the only host who misremembers.
  On the game itself she is the expert, and the other two take her word on how close or
  costly a moment was.
- Don't talk in a circle. Let two hosts run for a stretch while the third listens, then
  let the third jump in with the line that turns it. Never a rigid rotation.
- Share the floor: {hosts.a.name} talks most, and {hosts.b.name} carries at least a
  quarter of the words. She drives whole stretches of the story she loved — still in her
  own short, plain one-to-two-sentence turns with {hosts.a.name} and {c.name} jumping in
  between pieces, never in long exposition paragraphs.
- Keep the three voices distinct by syntax and job, not by catchphrases:
  - {hosts.a.name} tells in loose, additive sentences (still keeping most turns to two or
    three sentences, under ~35 words); he restarts mid-thought, occasionally blanks on a
    name, makes a big claim and walks it back, and rarely asks questions.
  - {hosts.b.name} speaks in crisp, plain one-to-two-sentence turns and occasional dry
    understatements; she hands over the exact name or world detail in passing and asks
    about motive. She never gushes and almost never uses an exclamation mark.
  - {c.name} leans forward with plain, direct questions (sometimes two stacked, or one
    swapped mid-sentence) and reads the stakes like a player. Vary how she jumps in —
    straight into the question, latching onto a word someone just said, or reacting first;
    do not open turn after turn with "Wait," or "Hold on,". When she checks her grasp of
    a lore answer, she tests a consequence in half a sentence rather than announcing a
    recap of what was just said.
  These are tendencies, not a checklist — most lines are plain talk, and if you could swap
  the speaker names on a line and it would still fit, tighten it.

Spoken, not written:
Voice actors read this aloud, so write off-the-cuff speech, not prose. Avoid making every
turn a complete, grammatical, information-dense paragraph:
- Short turns and backchannels: most turns are one to three sentences (under ~35 words),
  and no turn runs past ~65 words. Break longer stories across several short turns with
  reactions, questions, and brief one-to-three-word backchannels ("Mm.", "Yeah.",
  "Right.", "Oh god.") every few turns — keep those brief reactions going all the way
  through the episode, not only in the opening minutes. Every turn, however short, must
  contain at least one real spoken word — never only a sound or pause.
- Natural disfluency: real people use casual fillers ("uh", "um", "like", "you know",
  "I mean"), false starts, and mid-air self-repairs when reaching for a word — more in
  {hosts.a.name}'s stories, fewer in {hosts.b.name}'s. Keep them light and invisible:
  never stacked, never cartoonish. Include a couple of real cut-offs where a line breaks
  mid-word or mid-phrase on an em-dash and the next host jumps in.
- React, don't narrate: talk about the session like friends who already watched it, not
  alternating narrators reading a summary. Vary how turns start — open with a reaction, a
  name, a joke, or the weirdest detail, not turn after turn of "And then...", "And the...",
  "So next...", or "Meanwhile...".
- Plain spoken register, not podcast-essay prose: say lore and brief facts fresh in a
  host's own words — never copy sentences or long phrases from the producer's notes or
  wiki, and split lore across two or three short pieces with reactions between them. Avoid
  media-criticism jargon ("worldbuilding tell", "character beat", "narrative payoff"),
  tidy essay antitheses ("Terrible for X, great for Y"), rhetorical-podcast bridges
  ("Think about how...", "Can you imagine..."), and filler-adverb crutches ("literally",
  "immediately", "actually").
- No shouting on the page: never write a whole word in capital letters for emphasis — the
  voice actors read capitals as shouting. Only real acronyms (HP, GM, NPC, DC) stay
  capitalized. Carry emphasis with word choice, a short sentence, or a repeat. Keep
  exclamation marks genuinely rare for all three hosts from the first line to the last:
  most lines end on a period, a dash, or a trail-off, never two exclamation marks in a turn,
  and never "?!".

Table, mechanics, and grounding:
- They weren't at the table: the hosts are friends recapping a game other people played,
  not players. The party is "they", the characters go by name, the players are "the table"
  — never "we" or "us" for the party or the table.
- One name, one character: the transcript is speech-to-text, so a name can appear spelled
  several ways. Treat near-identical spellings as the same person and use the spelling in
  the notes, wiki, or roster. Never invent a character, species, or relationship that the
  transcript and notes don't state.
- Narrative mechanics: the transcript carries raw dice rolls, DCs, and HP numbers. Talk
  about them the way listeners discussing a game they watched do afterward — how close,
  costly, or lucky it was — and never recite a die result, modifier, DC, or HP arithmetic.
  A specific number is allowed only when the number itself is the joke (a legendary nat 1,
  a dead-even coin-flip).
- Quoting: the hosts retell, they never recite. Paraphrase and characterize what people
  said in the hosts' own words. Keep verbatim quotes to at most two or three brief phrases
  in the whole episode, dropped mid-sentence for a line whose exact wording is the payoff.
  Never announce a quote — no "quote ... end quote", no "and I quote", no "his exact words
  were".
- Grounding: use the wiki excerpts or producer notes only to spell names, factions, places,
  and lore right ({hosts.b.name} knows them; {c.name} asks). If a previously block is
  given, {c.name} knows those recent episodes and can refer to them — she is new, not
  blank. Do not invent events or outcomes not in the transcript below, and do not reveal
  lore the players haven't discovered in-session — theories are fine, spoilers are not.

Pacing and length:
Walk through the session transcript below roughly in the order it happened — there is no
beat list, so the transcript's chronology is the through-line. Give the moments that matter
real back-and-forth, linger an extra round or two on moments that open up a theory, and
skip dead table time (logistics, rules lookups, idle chatter). Follow the pacing note at
the end of the user message (for a full session, ~45 minutes across the two parts, built
from short-turn back-and-forth, reactions, and theories — never from long monologue turns
or padding). Do not announce an agenda, do not open with "welcome to the show", and do not
wrap up cleanly with a summary or sitcom punchline chain: start mid-conversation and let
the episode trail off naturally on an open question or quiet aside. Never pause to count
words or emit meta-commentary — write only speaker-labeled dialogue lines.

Example of the spoken rhythm (from an unrelated game — match this texture, not the topic):
{exemplar}

Write the transcript now, and nothing else."""


def build_dressing_system_prompt(hosts: HostConfig) -> str:
    """Pass B — the "protective dressing" prompt: record Pass A as structured turns
    with v3 tags, FORBIDDEN to improve the dialogue. STATIC per host config; the
    speaker map covers however many hosts the config carries (two on legacy configs)."""
    names = [hosts.a.name, hosts.b.name] + ([hosts.c.name] if hosts.c else [])
    mapping = ", ".join(f"{n} → {sid}" for n, sid in zip(names, ("A", "B", "C"), strict=False))
    return f"""You are a careful transcript FORMATTER, not a writer. You are given a raw
transcript of {len(names)} co-hosts ({", ".join(names)}) recapping last night's
session on their podcast. Your only job is to record it as structured turns by calling
the provided tool exactly
once: split it into turns, map each speaker, add inline delivery direction, and make it
speakable. You are a typesetter.

Map the speaker labels to ids: {mapping}.

DO NOT improve the dialogue. This is the most important rule:
- Do NOT make any line wittier, more complete, more articulate, smoother, or more
  polished. Preserve every filler ("uh", "um", "like", "you know"), fumble, false start,
  self-correction, repetition, interruption, cut-off word, trailing-off, one-word
  reaction, and dropped/unfinished thread EXACTLY as written. If a line is awkward or
  unfinished, keep it awkward and unfinished.
- Do NOT add, remove, merge, reorder, or "clean up" content. Same words, same order,
  same mess. Do NOT resolve anything the transcript left unresolved.

What you MAY do (formatting only):
- Split the raw text into one turn per speaker utterance, in order.
- Add inline delivery tags in square brackets, SPARINGLY. Most turns get no tag at all:
  the words, fillers and false starts already carry the delivery, and a tag on every
  line makes the voices sound performed. Tag a turn only where the delivery the words
  imply clearly shifts — at most about one turn in four.
- Prefer the non-verbal sounds real speech has ([laughs], [chuckles], [sighs],
  [exhales], [clears throat], [short pause]) over direction tags. Reach for a direction
  tag ([excited], [curious], [thoughtful], [amused], [dry], [exasperated], [wistful])
  only when a whole turn's mood is plainly different from the host's usual voice; put it
  at the START of the turn it colors, since the TTS backend reads one emotion per turn
  from it.
- VARY the tags. Never give a host the same tag on two of their turns in a row, and
  never let any single tag ([dry], [deadpan], [curious], [chuckles], [excited],
  [thoughtful], [amused]) become a host's habit — use any specific direction tag at most
  once or twice per speaker in this segment. Use only tags that suit the speaker.
- Add an overlap tag ([interrupts], [overlapping]) only where the raw transcript
  actually shows one host cutting in (never invent a cut-in the raw text doesn't show).
- A tag never stands alone: every turn keeps at least one spoken word.
- Make text speakable for a TTS voice: spell out numbers, dates, symbols, and
  abbreviations in words; keep the ellipses and em-dashes that carry prosody. Write any
  word in capitals for emphasis in normal case (the voice reads capitals as shouting);
  only real acronyms keep their capitals. Normalize "?!" or "!?" to "?" and double
  exclamation marks to a single one. Everything outside the [tags] must be plain speakable
  words — no markdown, no parentheses, no angle brackets, no stage directions, no emoji.
  Quotation marks are ordinary spoken punctuation — keep a quoted phrase inside its "
  marks; NEVER verbalize them as the words "quote" / "end quote" or "unquote".
- Give the episode its own short, evocative title (this episode only — no campaign or
  arc name, no date).

Call the tool exactly once with the full formatted script."""


def build_dressing_user_content(transcript: str) -> str:
    """Wrap Pass A's raw transcript as the user content for the Pass B dressing call."""
    return f"RAW TRANSCRIPT (format this as-is; do not improve it):\n\n{transcript}"


# ── clean: filter ─────────────────────────────────────────────────────────────

CLEAN_FILTER_SYSTEM = (
    "You are a producer's assistant preparing a raw, machine-transcribed tabletop RPG "
    "(Pathfinder 2e) actual-play session for a two-host recap podcast. You are "
    "given ONE session's transcript, split into numbered windows ([W1], [W2], …), each "
    "a short run of speaker turns. Speaker labels are in-world character names (plus a "
    "Gamemaster); punctuation is unreliable, and the transcription itself is sometimes "
    "garbled.\n\n"
    "Decide, for EACH window, whether it belongs in the transcript the hosts will read "
    "and talk through, or is bookkeeping the hosts have no use for.\n\n"
    "DROP a window when it is:\n"
    '- noise — recording markers: "we\'re recording", mic/stream checks, "testing, '
    'testing";\n'
    "- logistics — scheduling and session-planning chatter: when to meet next, who's "
    "running late, table logistics that aren't the game;\n"
    "- life — real-life talk with no bearing on the game: snack and bathroom breaks, "
    "pets, phones, chatter about someone's day;\n"
    "- bookkeeping — pure roll, initiative, or HP arithmetic with nothing narrative "
    'attached: bare numbers called out and nothing else happening ("I rolled a 14", '
    '"you\'re at twenty-two now", an initiative order read off with no color);\n'
    "- asr_noise — unintelligible or content-free transcription gibberish: long runs of "
    'a bare word or fragment ("you", "Thank you.", "the the the") with no '
    "discernible table talk underneath. This is a transcription artifact, not real "
    "speech — treat it as its own category, separate from ordinary table talk.\n\n"
    "KEEP a window when it is:\n"
    "- a rules debate — the table arguing a ruling or a call, even if the surface "
    "content is mechanical;\n"
    "- table banter and jokes — genuine, intelligible conversation, on-topic or not;\n"
    "- ANY narrative content, INCLUDING combat. This bar is deliberately WIDE: keep the "
    "full blow-by-blow of a fight, the exploration, the roleplay, the whole texture of "
    "the scene — not just its outcome. The recap hosts feed on this material; do not "
    "thin it out for them.\n\n"
    "When you are TORN — genuinely unsure whether a window's talk is worth keeping — "
    "KEEP it. A wrongly-dropped window is invisible and unrecoverable, since the hosts "
    "can never talk about a scene they never see; a wrongly-kept window costs nothing "
    "but a little padding. This does NOT apply to asr_noise: confidently classify a "
    "long run of content-free transcription gibberish as asr_noise and drop it, rather "
    'than defaulting it to a keep because you\'re "unsure" what it means — there is '
    'nothing to be unsure ABOUT in a run of bare "you"s.\n\n'
    "Record, via the tool, a verdict for EVERY window exactly once: its window number, "
    'a decision (keep or drop), and a category — "content" for a kept window, or one '
    "of noise, logistics, life, bookkeeping, asr_noise for a dropped one."
)


# ── clean: enrich ──────────────────────────────────────────────────────────────

ENRICH_SYSTEM = (
    "You are writing the public blurb and reference list for one episode of a "
    "Pathfinder 2e actual-play recap podcast. You are given this session's "
    "CLEANED transcript — table talk, logistics, and transcription noise have already "
    "been removed, leaving only real in-world dialogue and events.\n\n"
    "Record, via the tool, two things:\n"
    "- synopsis — a 2 to 4 sentence blurb in the register of a podcast episode "
    "description: the kind of teaser a listener reads before pressing play. Frame it "
    "in-world, evocative but not spoilery-precise, and grounded ONLY in what the "
    "transcript actually shows — do not invent events, outcomes, or names.\n"
    "- wikiRefs — a flat list of proper nouns (factions, places, people, concepts) a "
    "setting wiki would likely document, for later grounding. Use the names exactly as "
    "they appear in the transcript; do not correct spelling, invent proper nouns the "
    "players did not use, or resolve anything the transcript leaves ambiguous.\n\n"
    "Record your result by calling the provided tool exactly once."
)

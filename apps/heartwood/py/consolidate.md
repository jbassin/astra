# Edit and consolidate a wiki page

A brief for an agent that rewrites akasha wiki pages to fix bloat, accretion, and stiff
prose. Unlike a pure reorganization pass, editorial consolidation actively cuts
ephemeral scene trivia so every page reads as a concise, grounded setting reference.

Work in your own clone of `astra-data`, never in the live clone.

## What to do with each page

1. Read the page carefully. If it began as a human-written page (original `2026-06-05`
   import or hand edits by Josh), identify which paragraphs or `@handout`/`@deity` blocks
   are human-authored and preserve their voice and structure.
2. Separate lasting setting facts from ephemeral scene trivia:
   - **Keep:** what the subject is, memorable appearance/vibe, origin/lore, goals, key
     relationships, faction ties, and current state.
   - **Cut:** tactical room geometry (skylights, sightlines, service stairs, door locks,
     numbered bunk rooms 101-128), minor props (cones, motorless pallets, elevator button
     labels), temporary logistics (fuel barrel math, berth numbers, banquet reservation
     rules, how to hook up a machine), session-by-session play-by-play or detective clue
     chains, and duplicate descriptions of things that already have their own pages (link
     them in a phrase instead).
3. Rewrite the body into clean, natural modern English. Open with what the subject is
   now. Group facts by topic so nothing is repeated.
4. For longer pages (over ~250-300 words), add clear `##` sections (e.g. `## Layout`,
   `## Leadership`, `## Current Status`) so the page is scannable instead of a wall of
   text.

## Hard rules

- **Add no facts.** Never invent details, motives, or connecting claims not supported by
  the existing page.
- **Preserve valid link targets** for every subject still mentioned on the page (drop
  duplicate links to the same target; don't invent new link targets that weren't there).
- **Contradictions:** later canon wins (the wiki's state rule), and a human edit wins
  over a heartwood edit.
- **Not a session log or rules sheet.** Recast play-by-play narration into the lasting
  state of the setting. Strip any game mechanics, statblock terms, or campaign/session
  meta-references.
- **Frontmatter and directives stay verbatim:** keep YAML frontmatter byte-for-byte
  (including `date`, `campaigns`, `tags`, `aliases`, `img`), and keep any `@deity` or
  `@handout` directive blocks intact.
- **No moves, renames, deletes or new pages** unless explicitly part of the task. Never
  edit `Timeline.vellum`.
- **Voice:** natural, modern, direct English matching the wiki's human pages (`Calaria`,
  `Detective Ellis Brooks`, `Wrenford`). Contractions are welcome. Keep good human
  sentences where they sit; keep second-person ("you") if the page already uses it.
  Eliminate faux-archaic phrasing (*"sits the throne"*, *"goes robed and masked"*, *"a
  body that steps"*, *"tells on it fully"*, *"outlasts most of what is dealt it"*, *"near
  three thousand"*, *"counts the interior dangerous"*, *"let lapse"*, *"dream true"*).
- **Strict no-dash rule:** NEVER introduce em-dashes (`—`) or ` -- ` in rewritten prose.
  Use commas, periods, colons, or parentheses instead. Leave dashes that already exist in
  preserved human paragraphs alone.
- **No AI slop:** no "not X, but Y", no filler lists of three, no stock words, no hedges,
  no closing summary lines, no breathless 4-clause run-on sentences.
- **Length targets:**
  - People (PCs included): 150-250 words (stay under 300 words).
  - Minor places, small orgs, stubs: 80-200 words (a crisp 2-sentence stub is great).
  - Major hubs, large places, orgs, phenomena: 250-500 words with `##` headings.
  - Bestiary family pages: concise `##` sections (~60-120 words per creature).

## Verify

- Validate the corpus:
  `node --import tsx libs/ts/vellum-lang/scripts/validate-corpus.ts --dir <clone>/akasha/content`
  (run from a code checkout).
- Check frontmatter preservation, directive preservation, zero newly added em-dashes/` -- `,
  and zero newly broken `[[links]]`.
- Have an independent reviewer sample and check old vs. new pages for dropped core facts,
  hallucinations, or leftover bloat before publishing.

# Now

Updated 2026-12-27.

## In flight

- **mouthpiece's special episodes are local-only (2026-12-27).** Josh asked for it. The 7 specials
  show only from the home network and Tailscale; everyone else gets no card, feed entry, page or
  audio. The server filters per request, and the catalog no longer ships in the browser bundle
  ([`apps/mouthpiece/web/README.md`](../apps/mouthpiece/web/README.md)). Their transcripts are
  still in the public astra-data repo.
- **An answer-key follow-up to the 2026-12-22 roundtable is live (2026-12-27).** The hosts open the
  GM's answers and score their predictions. Josh asked for it and approved the script before the
  render. It was a one-off: a hand-written answer file and prompt run through
  `special.run_special_script` and `special.render_special`, with no new command. Published as
  `000.through-a-song-darkly.2026-12-22-special-roundtable-answers` (52.9 min, 51 MB, 30 dialogue
  clips, $0.59 for the script, `astra-data` `e0328bd`). The id needs its own suffix because
  `roundtable script` would reuse the 2026-12-22 one and overwrite it. The script was edited by
  hand (108 exclamation marks before, 9 after); `script.original.json` is the unedited one. Run
  folder: `mouthpiece/experiments/answers-2026-12-22/20261227T064628Z`.
- **A standalone prediction roundtable is live (2026-12-22).** Josh asked for one with no context
  from the earlier roundtables, so `prepare` ran without `--previous`. Through `2026-12-22` (54
  sessions): a subagent wrote the dossier (17 mysteries, 169 clues, 77 theories, 15 setting notes;
  every quote checked against its source), and Gemini 4 Neon and GLM 5.3 wrote the script ($0.72):
  570 turns, 13,974 words (Bram 31%, Maeve 31%, Nell 37%). The script was edited by hand before
  the render (lint 4/10 before, 3/10 after; see the backlog); `script.original.json` is the unedited
  one. Published as `000.through-a-song-darkly.2026-12-22-special-roundtable` (82.2 min, 79 MB, 49
  dialogue clips, `astra-data` `13c8b38`). Run folder:
  `mouthpiece/experiments/roundtable-2026-12-22/20261223T032324Z` (the GM must not read it).
- **Second follow-up prediction roundtable is live (2026-12-16).** Through `2026-12-15` (53
  sessions, revisiting the 5 sessions since `2026-11-3` plus earlier threads), following up on
  `000.through-a-song-darkly.2026-11-3-special-roundtable`: a subagent wrote the dossier from
  `roundtable/brief.md` (16 mysteries, 93 clues, 59 theories, 14 setting notes; the 9 old
  predictions: 0 borne out, 2 gained support, 4 untouched, 1 shaken, 2 ruled out; 9 callbacks;
  no API spend), and `validate` checked it. Gemini 4 Neon (Pass A) and GLM 5.3 (Pass B) wrote
  the script ($0.73): 436 turns, 11,989 words (Bram 31%, Maeve 36%, Nell 33%, lint 7/10).
  Published as `000.through-a-song-darkly.2026-12-15-special-roundtable` (74.1 min, 68 MB,
  44 dialogue clips, `astra-data` `d4c4512`). Run folder:
  `mouthpiece/experiments/roundtable-2026-12-15/20261217T015627Z` (the GM must not read it).
- **heartwood pairs its Flash RLM with a Gemini 4 Neon editorial pass, and the wiki got a full
  editorial sweep (2026-12-10, #261).** `heartwood.editor-model` is
  `openrouter/google/gemini-4-neon` (empty `""` disables it): after the DeepSeek RLM finishes,
  `editor.py` edits only created/updated pages for modern English voice, no em-dashes/` -- `,
  editorial triage, and `##` sections on long pages, while preserving frontmatter, directives,
  and valid links (retrying once on failure, falling back to the RLM draft if rejected twice).
  `write_page` also reports non-blocking dash/length/section `style notes`, and `instructions.py`
  and `consolidate.md` reflect the same rules. All 497 Heartwood-written and hybrid wiki pages
  were swept in a private clone (125,595 → 98,873 words, -21.3%, 176 human/protected pages
  untouched, 48-page independent review with 30 fixes applied, 673 pages clean) and published in
  `astra-data` `e5bc04c`.
- **mouthpiece writes recaps on Gemini 4 Neon with a prompt tuned for it (2026-12-01).**
  `mouthpiece.script-model` is `openrouter/google/gemini-4-neon` (#255); Pass B, clean and
  enrich stay on GLM 5.3. Josh and Claude tuned the prompt over seven test scripts of 2026-12-1
  (`mouthpiece/experiments/2026-12-1/`, `-neon` through `-neon-v7`): no all-caps emphasis, rare
  exclamation marks, hosts told apart by sentence shape and job, a ~45-minute target, and Pass A
  split into two calls with a filter for non-dialogue lines after a one-call test leaked Neon's
  reasoning into the script (the mouthpiece README has the detail). v7 wrote 7,904 words for
  $0.65 and replaced the live 2026-12-1 episode as "The Concept of a Bar"; Kimi's episode is
  backed up in `mouthpiece/experiments/backup-2026-12-1-pre-neon/`. Next Monday's recap is the
  first written live on the new prompt. Roll back the model by setting the key to Kimi again.
- **portal builds and syncs PC sheets end to end (2026-11-30, #252 and the 0.6.1 follow-up).**
  ChoiceSet pickers are answered from `rulesSelections` or fail fast with `choice-required` and
  the choices listed; `delete-document` deletes any document (ADR 0045); `create-actor` makes
  characters and `create-item` takes ancestry, heritage, background, class, deity and shield.
  Used live the same day: Benny, Anzu, Johnny and Argyle synced to level 10 and their old
  parent-and-child slot gaps fixed; Marcellus Astramane (Tanner) and Brother Cassian Astramane
  (Jorge) built from scratch and added to the party; a "The Six" pantheon deity item added to the
  Deities folder. Open: Argyle's empty third rank-5 slot and Anzu's and Johnny's missing rank-4/5
  signature spells wait on the players; Cassian's Sturdy Shield goes on once 0.6.1 is live.
- **ESOTERICA's arms shimmer and shatter (2026-11-16, #243 to #245).** `ikArms.shatter.start()`
  (GM, on the "esoterica" scene) makes four of the six Implement arms shimmer with a kaleidoscope
  look. pf2e damage on a shimmering arm shatters it; the third shatter breaks all six arms and puts
  a "Shattered" effect (Weakness 10 to all damage) on every Implement, because damage reaches
  ESOTERICA through the Implements (the "ESOTERICA damage redirect" macro). The module ends the
  window itself after one full round of the combat tracker, then four new arms shimmer. The look
  was tuned with Josh in the bench page (published as a private artifact). Installed and checked
  live on 2026-11-16 outside combat: the shimmer draws, three hits shattered all six and applied
  six effects; the test was cleaned up. Not yet checked: the one-round window in a real combat,
  and a player client. Details in
  [`apps/portal/arms/README.md`](../apps/portal/arms/README.md#shatter-mechanic).
- **ik-arms arms are shader-drawn ink for the six-handed boss (2026-11-09, #225 to #229).** The
  module in `apps/portal/arms` now draws each arm as one smooth strip through its joints with a
  named shader; `shader: "ink"` arms paint into one smear buffer fixed to the map, shared by every
  ink arm, and an image pass lights it with the iridescent-ink look designed in
  `apps/portal/arms/bench/` ([`apps/portal/arms/README.md`](../apps/portal/arms/README.md)). A
  `bendPattern: "alternate"` zigzag is also available, and `hand: true` (#229) ends an ink arm in
  an upturned ink hand holding its token. Installed in the live Foundry and checked in the GM
  client: the six Implements on "esoterica" draw ink arms and hands with no errors. The module is
  still not enabled, so players don't see arms yet. Next: Josh relaunches the world, enables IK
  Arms, places the real anchors, and checks a player client.
- **ESOTERICA's Implements now have an active and an inactive set (2026-11-16).** Each threshold
  the three health bars cross (a bar at half, a bar empty) makes one random Implement inactive:
  grey token and tracker row, no initiative, turn skipped. From round 2 the top of each round
  reshuffles the sets and rerolls the active Implements' initiative. Off by default; the world
  macro "ESOTERICA: active Implements (toggle)" turns it on, alongside the damage redirect.
  Checked live on a throwaway encounter ([`apps/portal/arms/README.md`](../apps/portal/arms/README.md),
  Active Implements).
- **Character builder is live at builder.iridi.cc, with a sheet to play from (2026-11-12,
  #231 to #241).** A D&D 5e (2024) level 2 builder for Josh's one-shot with five new players:
  archetype, class, species, background and an about-you step, then an "On your turn" sheet
  with printable cards. The player makes those four picks and the builder makes the rest:
  every spell, the species sub-choice (a Wizard's Elf is a "High Elf") and every class option
  (fighting style, Divine and Primal Order, invocations, Metamagic; the first entries of each
  class's ordered shortlist in `content/classes.ts`). A class another player holds is greyed
  out ("Taken by Ada") and the server refuses it. The sheet describes each thing once, on its
  card; it never mentions a rest, because the one-shot has none, and no note says where a
  number comes from. At the table, Hit Points step down and up, spell slots and every limited
  use have pips to mark, and pressing a name opens its card; the marks save with the character
  (`play` in its file) and show on the DM page. Content comes from the 2024 entries of 5etools
  (pinned commit 87471edd) with curated shortlists, summaries and gists. The look is phone
  first: a "guild charter" identity with a heraldic hue and game-icons emblem per class, a
  sticky progress bar, and a sheet with a jump bar. The five players are invited and reach
  their characters through one group link, `/p/<phrase>`, which asks "Who are you?" and lists
  their names (#241; `just builder-party` sets the phrase, and Josh chose it); each also has a
  private link from `just builder-invite <name>`. Answers save to
  `/ruby/data/astra-state/builder/`; Josh sees everyone, and the group link, at `/dm/<token>`
  (SOPS `builder_dm_token`); `/test` runs the flow without saving. Next: Josh checks the
  builder's picks and the reworded lines (the lists in #231, #232, #236 and #238), walks
  `/test`, then sends the players the group link. Plan:
  [`thoughts/shared/research/2026-11-06-character-builder.md`](../thoughts/shared/research/2026-11-06-character-builder.md).
- **Unused web apps removed from the repo (2026-11-04): menhir, ledger, the vellum site
  and weal-overlay.** weal-bot no longer posts rolls to an overlay. Code, config, compose, Caddy,
  smoke checks and docs are gone; the live containers and edge stanzas go at the next deploy.
- **2026-11-3's session ran end to end with no intervention (2026-11-02 23:35 to 11-03 00:17
  EST).** craig-sync copied `craig_oe05tGnFZ9nL_2026-11-3_0-36-18` (966 MB) at 23:35 and ignored
  the two stub zips; scribe launched 15 s later and took 7 min; linguist (1 min), heartwood and
  mouthpiece each launched on their own, once, in order. The episode summary passed this time
  (GLM 5.2 needed 2 retries at the call level, both recovered). heartwood published with no
  command (astra-data `bd9c03d`, 3 created and 5 updated, $0.25, 20 min) and redeployed akasha.
  mouthpiece rendered "Locate the Entity": 24 clips (all with a `request_id`), 42.7 min, 41 MB,
  in 32 min; linguist-commit redeployed the mouthpiece frontend at 00:17. LLM cost from the
  `astra.llm.call` spans: $0.57 across linguist and mouthpiece (script $0.37), plus heartwood's
  $0.25. Nothing from the 2026-10-29 backlog items recurred.
- **Follow-up prediction roundtable is live (2026-11-03, #204).** The third roundtable, and the
  first that remembers the last one: `just mouthpiece-roundtable prepare --previous <id>` puts
  the 2026-10-31 roundtable's transcript in the run dir, a Claude Code subagent wrote the dossier
  from the now-committed `roundtable/brief.md` (18 mysteries, 160 clues, 77 theories, 14
  setting notes; the 9 old predictions: 6 untouched, 1 gained support, 1 shaken, 1 borne out;
  no API spend), and `validate` checked it. Kimi and GLM wrote the script ($0.38, after one
  OpenRouter 429 on the first try): 11,013 words, well over the 8,500 ceiling. Published as
  `000.through-a-song-darkly.2026-11-3-special-roundtable` (65.5 min, 39 clips, astra-data
  `7ba12c1`); new roundtables use the special id form. Run folder:
  `mouthpiece/experiments/roundtable-2026-11-3/20261104T033836Z` (the GM must not read it).
- **Villain and NPC tier-list special is live (2026-11-02, #200, #201).** A second special format:
  the hosts rank the Astra's villains by danger, then its NPCs by affection, on two S-to-D boards.
  `just mouthpiece-tierlist prepare` makes a run dir with the committed `tierlist/brief.md`; a
  Claude Code subagent wrote the cast file from it (13 villains, 22 NPCs, 135 quotes all checked
  against their sources, 13 setting notes; no API spend); `validate` checks it and prints counts
  only. Kimi and GLM wrote the script ($0.29): 5,899 words, published as
  `000.through-a-song-darkly.2026-10-29-special-tier-list` (34.7 min, 20 clips). #200 added
  that id form, `<latest>-special-<slug>`, so two specials after one session no longer collide;
  #201 moved the roundtable's render into a shared `special.render_special`. Run folder:
  `mouthpiece/experiments/tierlist-2026-10-29/20261102T040007Z` (the GM must not read it).

- **akasha pages are consolidated instead of piling up (2026-11-01, #197, astra-data
  `f5c8d81`, deployed).** Pages grew one appended paragraph per edit, so they repeated and
  contradicted themselves (Thessians: paragraphs from 8 commits). heartwood's instructions now
  require each edit to fold new facts into the page; `just heartwood-layered` lists layered
  pages; `apps/heartwood/py/consolidate.md` is the brief for rewriting them. Subagents
  consolidated the 25 listed pages plus The Broker (Althane's index needed nothing), two
  independent reviews checked every page for lost or invented facts, and their fixes are in.
  Josh's canon answers on the open calls are written in (astra-data `eeac120`, deployed).
- **Player handouts build from Markdown (2026-11-01, #188, #189, #191, #193).** `just handout
<name>` turns a Homebrewery-style `handout.md` plus its images into a PDF in the Liturgy
  book's look: several pages, several named images (column art or full-width bands), action
  glyphs, and a warning for any line that overflows its column. Sources live outside the repo in
  `/ruby/data/astra-state/handouts/` (spoilers; the repo is public): the six Vol.1 addenda and
  Josh's new two-page `the-accord`. How to write one: the assay README, "Write a new handout".
- **The Accord handout is in akasha (2026-11-01, astra-data `bf6e340`, deployed).** New pages
  `Org/The Accord` and `Geography/Færrin/Calarium`; the Providence, Far Realms and Divine Raiment
  pages gained the Accord. Josh's canon calls: the 0–12ag war on the Timeline is the first of the
  Eddic Crusade's three wars (Timeline unchanged); the Party's Providence is built on the Accord's
  lost war machine; Calarium is the Dark Ages empire over Tormeré, Calaria and Brithwyn.
- **Second prediction roundtable is live (2026-10-31, #184).** A Claude Code subagent wrote the
  dossier in place of the DeepSeek loop (16 mysteries, 128 clues, 12 wider-setting notes, 10 of
  them drawing on the earlier campaigns' pages; no API spend); Kimi wrote the dialogue and GLM
  formatted it ($0.41): 9,578 words, 56.8 min, 33 clips, published as
  `000.through-a-song-darkly.2026-10-29-recap-of-2025-8-28`. #184 gave the roundtable the
  dossier's background, connections and setting notes, the `astra.md` block of the GM's other
  Astra games, Kimi for Pass A, and a freshness check that refuses stale inputs. Run folder:
  `mouthpiece/experiments/roundtable-2026-10-29/20261101T010044Z-agent` (the GM must not read
  it). Its brief is now committed as `roundtable/brief.md` (#204).
- **linguist-commit no longer pages while heartwood runs (2026-10-31, #183).** deploy.sh exits
  14 when the host-tooling lock is busy; linguist-commit passes `HOST_TOOLING_LOCK_TIMEOUT=0`
  and defers the redeploy instead of failing. It takes effect when the deploy checkout next
  moves (any linguist-commit redeploy does that).
- **Earlier campaigns are in akasha (closed 2026-10-31, #159 to #180).** Campaign 1 (Risk of
  Ruin, Ushas), campaign 2 (Deep Eyes, Althane), the Færrin one-shots and Noah's Urth one-shots
  are registered; heartwood ingests any Astra-world campaign and has read all 27 earlier
  sessions ($9.74); pages carry a `campaigns` list shown as "Known from"; the Sessions page
  lists Deep Eyes under "Earlier campaigns" as "Campaign 2". Josh's campaign-2 vault and his
  answers on campaign 1, Deep Eyes and the Thessians are written in (wiki 531 to 660 pages,
  live astra-data `2a61402`). Plan and record:
  [`thoughts/shared/research/2026-10-30-earlier-campaigns.md`](../thoughts/shared/research/2026-10-30-earlier-campaigns.md).
  Leftovers are in the backlog.
- **akasha redesign is live (2026-10-30, #154 to #157, deployed `c5021a72`).** The stakeholders
  asked for a complete redesign. akasha now has light and dark themes (following the system, with
  a switch), Literata and Archivo instead of Caslon Antique, one colour per wiki section, a new
  header and phone menu, episode-titled transcripts with a docked player, and new home, Sessions
  and listing pages. gothic is unchanged; akasha re-themes its blocks from its own CSS. Plan and
  design system: [`thoughts/shared/research/2026-10-29-akasha-redesign.md`](../thoughts/shared/research/2026-10-29-akasha-redesign.md).
  Next: Josh shows it to the stakeholders; small follow-ups are in the backlog under Frontends.
- **2026-10-29's session ran end to end on stage automation (2026-10-29 to 10-30).** craig-sync
  copied `craig_CT9e5mbCaPsW_2026-10-29_23-38-7` (1.03 GB) at 23:35 and ignored two stub zips;
  scribe launched 4 s later and took 8 min; linguist, heartwood and mouthpiece each launched on
  their own, once, in order. Two things went wrong, both now in the backlog: GLM 5.2 returned a
  malformed `EpisodeSummary` on all 3 attempts (a fresh re-execute from failure passed), and
  linguist-commit's akasha redeploy timed out on heartwood's host-tooling lock (its next run
  redeployed). heartwood published its wiki edits with no command (gate E passed: astra-data
  `de47b83`, 6 created and 6 updated, $0.24), and `pipeline_failure_alert` logged its ERROR
  record for the linguist failure. mouthpiece rendered "The Voice Behind the Wall": 368 turns,
  23 clips (all with a `request_id`), 20 pronunciations inlined, 38 MB. Pass A on Kimi took
  11 min ($0.29, priced); Pass B took about 2.5 min per segment. LLM cost from the
  `astra.llm.call` spans: $0.77 across linguist and mouthpiece, plus heartwood's $0.24.
- **Stored text is now corrected on disk (live 2026-10-29, #147, Dagster `bee13eaf`).**
  linguist's `stored_corrections` rewrites every stored transcript, chronicle entry and
  mouthpiece script, brief and digest whenever `defs.kdl` changes; no reader corrects text any
  more (#145's slow producer path is gone). The first run took 1 h 55 min and changed 26
  transcripts, 32 chronicle entries, 32 data files and 22 scripts; linguist-commit published
  them (astra-data `5c11867`). It skipped one file whose JSON format differs: the 2026-10-19
  recap special's `digest.json`. Backups of the mouthpiece files and context scripts from
  before the run: `mouthpiece/experiments/backup-2026-10-29-pre-stored-corrections/`.
  The two hours were the replacer's flat 800-group alternation; #150 (2026-10-29) dispatches
  on the first character instead, 0.4 s per transcript with identical output, so the next run
  should take about a minute. It is live in Dagster (`040de791`, deployed 2026-10-29).
- **2026-10-19 re-rendered without the Osyluth error (2026-10-29).** A fresh brief ($0.23) and
  script were generated into a scratch data root, checked (no Ocel\*, no owl, one Osyluth, Othello
  matches the wiki), then rendered: "No, Actually, Six", 55,263 dialogue characters, 55 MB. The
  previous version is in `mouthpiece/experiments/backup-2026-10-19-pre-osyluth-fix/`.
  2026-10-12 ("No Visitors") was left alone on Josh's instruction; checked afterwards, its script
  and transcript page never mention Osyluth, so it has no such error to fix.
- **Nothing else is being built.** The tech-debt paydown 0037 is closed (status line 2026-10-26 in section
  0.1 of [`thoughts/shared/research/2026-10-22-techdebt-paydown-0037-thoughts.md`](../thoughts/shared/research/2026-10-22-techdebt-paydown-0037-thoughts.md)),
  and the agent backlog it fed was cleared the same day.
- **Live since 2026-10-26:** Dagster stage automation (three automation sensors, started after a
  clean pre-flight), resumable paid stages with one retry policy, the edge health block, the weal save guard, orator/portal/pg-migrate fixes, the vellum parity timer.
- **Live since 2026-10-28:** mouthpiece's realism changes (#137 to #140): a spoken-style recap
  prompt, Pass A on Kimi `kimi-k3.1-pro` with Pass B on GLM, ElevenLabs stability 0.0, linked
  dialogue chunks, new voices for Maeve (Ellen) and Nell (Siren), and the first `defs.kdl`
  pronunciations. The wiki renamed Ocelith to Osyluth and Macarius to Macharius. 2026-10-12 and
  2026-10-19 were re-rendered with all of it.

## Next action

Nothing is scheduled. Pick from the backlog's "Pipeline" items opened by the 2026-10-29 session,
or wait for Josh's calls below.

## Blocked or waiting

- **Josh:** the empty published transcripts (2026-8-12, 2026-8-20, 2026-9-26, which was
  transcribed from the wrong recording) — re-transcribe or remove, both paid or replacing
  published content; the codex rollback-data deletion; the SigNoz Editor key; launching the
  Foundry world so the portal module install can be confirmed; an off-LAN `/healthz` check. See
  the backlog's "Smaller calls" and "Deploy and ops".
- **Stakeholder gates** (codex gate H, weal gates D to F, the Liturgy Vol.2 review, the assay Foundry
  module, mouthpiece episode shape): waiting on Josh and the players.

# Backlog

Every open item, one line each: owner, why, pointer. Close an item by deleting its line in the
commit that finishes it. The paydown's Phase 2 and 3 work is planned in section 5 of the
[paydown plan](../thoughts/shared/research/2026-10-22-techdebt-paydown-0037-thoughts.md) and is not
repeated here; items below are the ones that plan does not already list, plus the decided deletions
so they are not forgotten.

Owners: **Josh** (a product, cost or stakeholder call, or a step only he can do) or **agent**.

## Stakeholder gates

Each gate waits on Josh or the players. Tick the boxes as they happen; delete the gate when done.

### codex gate H: consolidated review of rounds P2 to P14 (opened 2026-07-14, Josh)

Review the live site and give one round of feedback. Pointer: [`apps/codex/web/README.md`](../apps/codex/web/README.md).

- [ ] Walk the live site (browse, search, entity pages, class pages, rules, filters).
- [ ] Decide on the recorded limits: Ctrl+F and Tab only reach rendered rows, name ellipsis, the
      100 to 300 ms cold-load filter window, filters-open state not shareable, no global disclaimer.
- [ ] Decide on the content residue: about 30 duplicated class lore sections behind `action/*`
      embeds, "Description" sub-feature headings, 6 nulled class grants and 4 upstream masthead gaps,
      the eidolon crossref repoint, 40 uncertain book abbreviations and 24 dual-form PFS codes.
- [ ] Decide whether to add an override registry for upstream text errors ("Enimty", Watch Over Evil).

### weal gates D, E, F: live Discord pass for weal v2 (opened 2026-08-09, Josh then agent)

Pointer: checklist in [`thoughts/archive/RESUME.md`](../thoughts/archive/RESUME.md) (the weal v2
"NEXT" item); gate record in [`thoughts/archive/specs/0032-weal-v2-spec.md`](../thoughts/archive/specs/0032-weal-v2-spec.md) section 6.

- [ ] A rostered player types the 15-message checklist in Discord.
- [ ] Agent restarts the bot; a saved function still works; a stale `funcs_v2` row logs exactly one WARN.
- [ ] Agent confirms `weal.v2.errors` and `weal.v2.fuel_aborts` appear in SigNoz.

### Liturgy Vol.2 book: content review (opened 2026-08-01, Josh and the stakeholder)

Pointer: [`apps/assay/py/README.md`](../apps/assay/py/README.md).

- [ ] Review the 6 trimmed chapter openers, the chapter-intro liberties and the 23 trimmed summaries.

### assay: Foundry compendium module and joint review (opened 2026-07-22, Josh)

- [ ] Decide whether the Foundry module is still wanted (no code exists; the paydown keeps scorer,
      store and book only, [ADR 0019](adr/0019-assay-scope.md)).
- [ ] If yes: decide whether the store gets a trigger field (three review notes were skipped for lack of one).
- [ ] Joint review with the co-author, using `apps/assay/py/homebrew/revisions.md`.

### mouthpiece: episode shape (opened 2026-09-08, Josh)

Pointer: [`apps/mouthpiece/py/README.md`](../apps/mouthpiece/py/README.md).

- [ ] Older episodes' audio keeps old spellings their site text no longer has:
      `stored_corrections` corrected the scripts behind the episode list (22 episodes, for
      example the 2026-10-12 recap special says "Oceloth" twice in its audio), but nothing
      re-renders audio. Re-rendering is paid and replaces published episodes — Josh.
- [ ] Listen to the two spoken-style re-renders of 2026-10-28: 2026-10-12 ("No Visitors", 41 min)
      and 2026-10-19 (re-rendered again 2026-10-29 as "No, Actually, Six", 55 MB). The pre-render
      versions are in `mouthpiece/experiments/backup-2026-{10-12,10-19}-pre-spoken/`.
- [ ] Listen to the Neon re-render of 2026-12-1 ("The Concept of a Bar", 7,904 words, the
      2026-12-01 prompt) and say whether the ~45-minute length and the three voices are right.
      Josh raised the recap target to about 45 minutes (two Pass A parts of 2,000-2,500 words,
      landing near 8,000) on 2026-12-01. Bram still takes about 44% of the words. The roundtables overshoot
      their 8,500-word ceiling too: 9,578 words (56.8 min) on 2026-10-31 and 11,013 words
      (65.5 min) on 2026-11-03, from an 18-mystery dossier. On 2026-12-22 Josh said the length of the
      2026-12-15 roundtable (74 min) is fine; the 2026-12-22 one ran 82 min. A lower mystery cap in
      `roundtable/brief.md` is the cheap lever if they grow further.
- [ ] Listen to the second (2026-10-31) and the follow-up (2026-11-03) prediction roundtables
      and say whether the subagent dossier (`prepare`/`validate`) should replace the DeepSeek
      `dossier` loop for good. (Josh decided on 2026-12-22 that a dossier may use wiki backstory
      and out-of-character talk; `roundtable/brief.md` says so.)
- [ ] Stop the roundtable script drifting from its style rules: the 2026-12-22 Pass A and B output
      had 261 exclamation marks (125 on 2026-12-15), 81 turns opening with "wait", three spellings
      of Færrin and a few invented details, all fixed by hand before the render. Options: split the
      roundtable's Pass A into parts as the recap does, or add a cleanup step in `special.py` — agent.
- [ ] Listen to the villain and NPC tier-list special (2026-11-02,
      `000.through-a-song-darkly.2026-10-29-special-tier-list`) and say whether to make it a
      recurring format. Its cast file came from a subagent following the committed
      `tierlist/brief.md`, which a roundtable dossier brief could copy.

### Smaller calls (Josh)

- [ ] Handouts: say whether any remaining differences from the Homebrewery look matter. They are
      justified, hyphenated text (Homebrewery was ragged), a flat drop cap without its backing box,
      the rule-block card sitting about 20pt lower, and copied text repeating the coloured words.
- [ ] Create a SigNoz service-account key (Editor role) and add it:
      `sops set deploy/sops/secrets.enc.yaml '["signoz_api_key"]' '"<key>"'` (merge in a PR), then
      `just signoz-rules-apply` (expect 8 new rules, 1 updated), `--yes`, `just signoz-rules-check`.
      Until then the watchdog skips the rules check (ops-4). Login lost? The MCP's `claude` service
      account (admin) can mint a reset link: `GET /api/v1/getResetPasswordToken/<user id>` with its
      `SIGNOZ-API-KEY`, then open `/password-reset?token=…` (agents are blocked from doing it).
- [ ] Check from a device off the LAN (phone on cellular) that `https://orator.iridi.cc/healthz`
      returns 404; the host itself counts as LAN and gets 200.
- [ ] Remove the old `harrow` service from `/emerald/data/experiments/docker-compose.yaml` (the
      container was removed 2026-10-26; the definition would recreate it).

## Pipeline

- GLM 5.2 (`llm.default-model`) returned a malformed `EpisodeSummary` for 2026-10-29 on all
  3 attempts (`key_beats` as a cut-off string, the later fields missing); the transcript was a
  normal size and a fresh run passed. Automation never re-requests a stage, so a failure like
  this blocks mouthpiece until someone re-executes from failure — agent; consider moving the
  summary to GLM 5.3 or retrying a validation failure once more at the run level. 2026-11-3
  passed (2 call-level retries recovered), so it is intermittent.
- The SigNoz counters read with `increase` undercount on Dagster steps: 2026-10-29 showed 0 Pass A
  misses, 21 clip misses for 23 clips and $0 for Kimi, while the `astra.llm.call` spans showed the
  real values. Read cost from the spans; find why the counters drop values — agent.
- Common-word entity aliases (`war`, `giant`, `herald`) can make heartwood link wrongly — Josh/agent; curate `entity.kdl`.
- Renaming Ocelith and Macarius Vesper (2026-10-28) broke their old akasha URLs, which now 404;
  akasha has no redirects — agent, only if someone hits them.

- Earlier-campaigns leftovers (2026-10-31) — agent unless noted:
  - Watch the next heartwood runs for spoken forms creeping back into pages ("Tech" for T3C,
    "Rhett" for the Ret, invented names like "the great ship Shoa"); fix by hand.
  - The 2024-12-9 Deep Eyes transcript says "Muriel" for Uriel once; the wiki is fixed. A
    `defs.kdl` variant would fix the stored line.
  - `Phenomena/Stillness` is an empty page that other pages link to — agent or Josh.

## Deploy and ops

- 2026-9-26 had two real recordings. The session was transcribed from
  `craig_gd2cviJRhL0Q_2026-9-26_17-43-41` (330 MB) and came out empty;
  `craig_xhzWjJp5Tga6_2026-9-26_22-44-56` (579 MB) was never transcribed and is probably the
  session. Decide, then re-transcribe (scribe README, "Second recording"; about $2 of Groq,
  plus the paid stages after it). craig_drop_sensor WARNs about it once after the next
  Dagster deploy — Josh.
- Empty transcripts already published in astra-data `linguist/data/`: 2026-8-12 and 2026-8-20
  (0 lines, from sub-MiB Craig zips that predate the stub floor) and 2026-9-26 (above). The
  2026-10-26 linguist guard stops new ones; removing these replaces published content —
  Josh.
- The edge cannot renew the non-astra hosts it also serves (plex, ntfy, qbit, annex, apex, news):
  DNS-01 times out waiting for propagation (not the old token error). astra's hosts renewed fine —
  Josh (shared edge).
- codex: delete the old flat `/ruby/data/astra-state/codex/data/{corpus,search}` (kept for a code
  rollback past cdx-4; release serving has run since 2026-10-23) — waits on Josh's yes.
- portal: refresh the five pf2e fixtures (`apps/portal/module/tests/fixtures/pf2e/`) from the live
  world; their live sides are synthesised today — agent.
- `pip-audit` flags `diskcache` (via dspy), which has no fix — agent.

## Services

- ik-arms: relaunch the Foundry world from setup and enable the IK Arms module, so the arms draw
  for players; place the real anchors with the "IK Arms: pick anchors" macro (today's are
  placeholders off the map's edge); then check a hand-dragged token and a player client, which
  the headless GM could not test. If the ink arms are slow on a player's machine, set their
  `ik-arms.bufferSize` client setting to 512 — Josh.
- ik-arms shatter: run one cycle in a real combat with all six Implements in the tracker, and
  check the Shattered window ends one round after the third shatter (the module times it from
  the combat's round and turn; moving or removing arms in the tracker mid-window shifts it).
  Every GM and player client must reload after a module install; hits are only handled by the
  active GM's client — Josh.

## Frontends

- Optional: a vellum dialogue construct so transcripts need no hand-bolded speakers; a pause or
  reduced-motion guard for strider's always-on faction tint — Josh decides.
- akasha redesign (live 2026-10-30): show the stakeholders the new site and collect their
  reaction — Josh.
- akasha's transcript linker links common words to wiki pages ("Thought" goes to Bestiary
  "Thoughts"); older than the redesign, now more visible with section-coloured underlines — agent.
- gothic still generates `graph-palette.css` and lists akasha as its user; akasha owns its graph
  palette since the redesign. Drop the file and its README row — agent.
- `defs.kdl` entries `Scale`, `Fane` and `Giant` capitalize the everyday words too ("on that
  Scale", "god-Scale"); the 2026-10-30 mouthpiece catalog refresh showed it. Narrow them or
  leave them — Josh.
- The entity seed (`astra_ontology/entity.py`) merges a `being` character into any page of the
  same name: Urth's Chuck (Mike, Cagley one-shot) marks the Harlequin NPC
  `Org/The Harlequins/People/Chuck` as `being="mike"`. Harmless until something reads `being`;
  scope the merge by campaign or world — agent.
- The Sundom page names the empire that ran Althane's experiment the Fifth Prosperous Empire,
  but in the 2026-4-6 session the GM called Sedecium's growing coalition "the fifth Sundom"
  ("there was already a fourth"). Which one is the fifth — Josh.
- Re-run `just heartwood-layered` after a few more heartwood sessions to see whether the new
  integrate rule holds; consolidate whatever it lists (brief: `apps/heartwood/py/consolidate.md`)
  — agent.
- akasha follow-ups, small: highlight the current entry in "On this page"; Pagefind shows
  transcripts by date, not episode title; `build-content.ts` sits at the 500-line ratchet limit —
  agent.

- Character builder: check the per-class species picks (the table in #231), the things that
  lost their card (the list in #232), the class options the builder now gives (the table in
  #236) and the reworded lines (the list in #238, and Repelling Blast's card, which now starts
  "When your Eldritch Blast hits"); walk `/test`; then send the players the group link (it is
  on the DM page; the five are invited) — Josh.
- Character builder polish, small: a player who opens their link straight onto the sheet sees the
  full greeting until their first move; the sticky progress band shows faintly against the page
  glow on laptops; View Transitions are checked in Chromium only, not iOS Safari — agent.
- Character builder sheet, found while cutting its text (2026-11-12): on paper most of page 1
  is blank after the "On your turn" heading; Shield's card no longer says when to cast it; a
  Warlock's gear still lists the Leather Armor although the Armor Class counts Armor of Shadows
  (13 + Dexterity, no armor on) — agent.
- Character builder cleanup, once Josh has seen the cut sheet: delete the text nothing shows now
  (spell summaries, the summaries of `applied` items, the class options' gists and their groups'
  prompts, and the engine's unread `breakdown` and `SkillLine.notes` fields) with its checks,
  and turn the `applied` species traits into `hidden` — agent.
- `scripts/ratchet.py` counts only tracked files (`git ls-files`), so a lint suppression or an
  unused export in a new, not yet added file passes a local `just ci` and fails on GitHub
  (#235, 2026-11-12). Count untracked files too; until then, `git add` before `just ci` — agent.
- The remote branch `builder-card-dialog` is left over from #235 (closed, replaced by #237);
  delete it — Josh or agent.
- `libs/ts/site-kit/src/scaffold.test.ts` hard-codes the last namespace in `models.py`, so it
  breaks on every `just new-frontend`; make it order-independent — agent.

## Docs

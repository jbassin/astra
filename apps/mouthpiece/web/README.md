# mouthpiece-frontend — the recap podcast's player website

mouthpiece-frontend lists the recap podcast episodes and plays them, with a speaker-attributed
transcript, at `https://mouthpiece.iridi.cc`. It is a TanStack Start SSR app on the strider
template (see `apps/strider/web/README.md`): Compose service `mouthpiece-frontend`, port 10366,
`service.name=astra.mouthpiece-frontend`. Routes: `/` (episode grid with Continue Listening, kind/arc filters, and sort), `/episode/$id`
(player with speed control, clickable chapters, Akasha wiki links, audio-synced searchable
transcript, and Prev/Next nav), `/episodes.json` (the date → `{link, title}` map that the wiki
and Discord link to), and `/feed.xml` (RSS 2.0 + iTunes podcast feed).

## Special episodes are local-only

Episodes of kind `special` (roundtables, the tier list) are visible only from the home network and
Tailscale. Everyone else gets no card, no Prev/Next link, no `/feed.xml` or `/episodes.json` entry,
and a 404 for the page and the audio. `recap` episodes stay public.

- The server decides per request: `src/domain/lib/clientNetwork.ts` reads the address Traefik puts
  last in `X-Forwarded-For` and checks it against the ranges of Traefik's `local-only` middleware.
  No header means public, so a direct request to the container's port shows the public view.
- `src/domain/lib/episodeData.ts` filters the catalog, and every surface reads through it. Never
  import `@/generated/episodes` or `@/generated/transcripts` as values from a component: that puts
  the specials in the public JS bundle. `ssrSmoke.test.ts` fails if any episode reaches it.
- `just dev` shows specials on the pages; the feed and the deep-link map show the public view.
- A podcast app that fetches the feed from its own servers never sees specials.
- This covers the website only. The snapshot with the specials' transcripts is still in the public
  astra-data repo ([ADR 0035](../../../docs/adr/0035-astra-data-repo.md)).

## Data

- **Catalog (baked at build):** one file, `mouthpiece/snapshot/episodes-index.json` in the
  astra-data clone. mouthpiece-backend owns all shaping (sort order, arc titles, episode numbers,
  durations, per-turn `startMs`, chapters, wiki links, audio byte size, and the stripped and
  host-named transcript); this app only reads it. `scripts/build-content.ts` emits
  `src/generated/episodes.ts` (the grid + metadata), code-split per-episode modules under
  `src/generated/transcripts/<i>.ts` with lazy loaders in `transcripts.ts`, and `site.ts` (title
  and origins). The browser gets episodes through the server functions in
  `src/domain/lib/episodeFns.ts`; `/feed.xml` and `/episodes.json` are server routes.
- **Audio (runtime):** `/audio/<id>.mp3` is served from `/ruby/data/astra-state/audio/mouthpiece`
  (config `mouthpiece-frontend.audio-dir`, mounted at `/audio`) through site-kit `staticMounts`,
  which answers Range requests so seeking works. Audio never enters the image.

## Operations

New episodes publish themselves: linguist-commit runs `just mouthpiece-publish` (regenerates the
snapshot in the astra-data clone), `just mouthpiece-seed` (copies new `<id>.episode.mp3` renders
to `<id>.mp3` in the audio dir) and `just deploy mouthpiece-frontend`. To do it by hand, run the
same three in that order.

Local dev: `just dev mouthpiece/web` builds from `fixtures/astra-data/` unless
`ASTRA_CONTENT_ROOT` points at a real clone. The fixture has no audio, so the player won't play.

## Traps

- **A plain `docker compose build mouthpiece-frontend` fails on purpose.** The build needs the
  `astra-data` build context, which only `deploy/deploy.sh` supplies. Use `just deploy`.
- **Episode ids contain dots** (`000.through-a-song-darkly.2026-5-25`). A single `episode/$id`
  segment captures them intact. Don't sort ids as strings: the backend's order (arc number, then
  numeric date) is the order.
- **The Player's listeners read live values through refs.** The audio and MediaSession listeners
  attach once at mount, so they read `scrubbingRef`/`durationRef`, not state. Reading state there
  lets `timeupdate` overwrite a scrub in progress and clamps skips to a stale duration.
- **The player's duration comes from the audio element** (`loadedmetadata`). The snapshot's
  `durationMs` can be 0 (the fixture's always is), so don't rely on it.
- **The scrub track needs `touch-action: none`**, or touch scrubbing scrolls the page.
- **MediaSession calls can throw.** Each `setPositionState`/`setActionHandler` call is wrapped in
  try/catch; keep it that way. Artwork must be PNG (the icons in `public/`), not SVG.
- **Resume position** is stored in localStorage as `caster:pos:<id>` and restored only when it is
  between 0 and duration − 1 s. Read it in an effect, never during render.
- **Host colours are the podcast hosts** (A, B, C), not the wiki's player colours.

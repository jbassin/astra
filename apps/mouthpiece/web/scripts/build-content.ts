// Pre-build content pipeline. Emits the generated modules the runtime imports
// (@/generated/*), so fs/JSON-parsing never reach the client bundle (the strider/
// akasha template). contentWatchPlugin runs this at vite buildStart + re-runs on
// edits in dev.
//
// Reads ONE committed build artifact — mouthpiece-backend's `episodes-index.json`
// (the akasha-snapshot pattern: deterministic, no live backend at build). The
// backend owns all the shaping (sort, arc titles, episode numbers, ffprobe
// duration, the stripped + name-resolved transcript); the frontend is
// a pure consumer and ports no helpers. Emits:
//   - src/generated/episodes.ts       — the lean catalog (grid + episode header);
//   - src/generated/transcripts.ts    — lazy per-episode dynamic-import thunks + line counts
//     pointing at src/generated/transcripts/<i>.ts so visiting one episode loads only its
//     own transcript (never the multi-megabyte full corpus);
//   - public/episodes.json            — the date→{link,title} deep-link map, the
//     wiki/Discord contract; vite copies public/ into dist/client;
//   - public/feed.xml                 — RSS 2.0 + iTunes podcast feed for podcast apps.

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  astraContentRoot,
  buildContent,
  defineContentSource,
  emitModule,
} from "@astra/content-build";
import { loadSiteConfig } from "@astra/site-kit";

import { renderPodcastRss } from "../src/domain/lib/rss";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.resolve(HERE, "../src/generated");
const PUBLIC_DIR = path.resolve(HERE, "../public");
// The pipeline's published data (astra-data layout): $ASTRA_CONTENT_ROOT, else the
// checked-in fixture. The Dockerfile points it at the real snapshot.
const SNAPSHOT = path.join(astraContentRoot(HERE), "mouthpiece/snapshot/episodes-index.json");

// astra's brand for the podcast surface (faerrin shipped "Caster"; the rebuild is
// "Mouthpiece"). Not a parity gate.
const SITE_TITLE = "Mouthpiece";
const SITE_DESCRIPTION = "The Færrin podcast";

interface ManifestHost {
  name: string;
  persona: string;
}
interface ManifestLine {
  speaker: string;
  name: string;
  text: string;
  startMs?: number | null;
}
interface ManifestChapter {
  title: string;
  startMs: number;
}
interface ManifestWikiLink {
  name: string;
  page: string;
  note?: string;
}
/** What an episode is (mouthpiece-backend `EpisodeKind`); only a "session" is numbered. */
type EpisodeKind = "session" | "recap" | "special";

interface ManifestEpisode {
  id: string;
  kind: EpisodeKind;
  arcNo: number;
  arcSlug: string;
  arcTitle: string;
  episodeNo: number;
  isMain: boolean;
  date: string;
  dateSortKey: number;
  title: string;
  episodeTitle: string;
  hosts: Record<string, ManifestHost>;
  synopsis: string;
  durationMs: number;
  audioBytes?: number;
  hasAudio: boolean;
  hasTranscript: boolean;
  audioVersion: string;
  chapters?: ManifestChapter[];
  wikiLinks?: ManifestWikiLink[];
  transcript: ManifestLine[];
}
interface Manifest {
  episodes: ManifestEpisode[];
}

/** Same-origin audio URL with face's `?v=` cache-bust (served off the mounted
 *  volume at /audio/<id>.mp3; the audio never enters the bundle or the image). */
function mp3Url(id: string, audioVersion: string): string {
  const base = `/audio/${id}.mp3`;
  return audioVersion ? `${base}?v=${audioVersion}` : base;
}

/** Short content hash of public/icon-512.png for iOS lock-screen artwork cache-busting. */
function computeIconVersion(): string {
  const iconPath = path.join(PUBLIC_DIR, "icon-512.png");
  try {
    return crypto.createHash("sha256").update(fs.readFileSync(iconPath)).digest("hex").slice(0, 8);
  } catch {
    return "";
  }
}

/** The lean catalog module (grid + episode header) — transcript split out. */
function emitEpisodes(
  episodes: ManifestEpisode[],
  site: { publicOrigin: string; akashaOrigin: string; iconVersion: string },
): string {
  const catalog = episodes.map(
    ({ transcript: _t, audioBytes = 0, chapters = [], wikiLinks = [], ...rest }) => ({
      ...rest,
      audioBytes,
      chapters,
      wikiLinks: wikiLinks.map((w) => ({ name: w.name, page: w.page, note: w.note ?? "" })),
      mp3Url: mp3Url(rest.id, rest.audioVersion),
    }),
  );
  const body = [
    "/** The episode catalog, read from mouthpiece-backend's episodes-index.json.",
    " *  Sorted arc-then-date with recaps as arc capstones; the backend owns all the",
    " *  shaping. Transcript lines live in ./transcripts (code-split per episode). */",
    "export interface GeneratedHost {",
    "  name: string;",
    "  persona: string;",
    "}",
    "",
    "export interface GeneratedChapter {",
    "  title: string;",
    "  startMs: number;",
    "}",
    "",
    "export interface GeneratedWikiLink {",
    "  name: string;",
    "  page: string;",
    "  note: string;",
    "}",
    "",
    "export interface GeneratedEpisode {",
    "  id: string;",
    '  /** "session" | "recap" | "special"; only a session has an episode number. */',
    '  kind: "session" | "recap" | "special";',
    "  arcNo: number;",
    "  arcSlug: string;",
    "  arcTitle: string;",
    "  episodeNo: number;",
    "  isMain: boolean;",
    "  date: string;",
    "  dateSortKey: number;",
    "  title: string;",
    "  episodeTitle: string;",
    "  hosts: Record<string, GeneratedHost>;",
    "  synopsis: string;",
    "  durationMs: number;",
    "  audioBytes: number;",
    "  hasAudio: boolean;",
    "  hasTranscript: boolean;",
    "  audioVersion: string;",
    "  chapters: GeneratedChapter[];",
    "  wikiLinks: GeneratedWikiLink[];",
    "  /** Same-origin audio URL with a content cache-bust. */",
    "  mp3Url: string;",
    "}",
    "",
    `export const SITE = ${JSON.stringify({
      title: SITE_TITLE,
      description: SITE_DESCRIPTION,
      publicOrigin: site.publicOrigin,
      akashaOrigin: site.akashaOrigin,
      iconVersion: site.iconVersion,
    })} as const;`,
    `export const EPISODES: GeneratedEpisode[] = ${JSON.stringify(catalog, null, 2)};`,
    "",
  ].join("\n");
  emitModule(OUT_DIR, "episodes.ts", body);
  return `episodes: ${catalog.length}`;
}

/** Code-split per-episode transcripts (mirrors akasha's emitTranscriptBodies pattern):
 *  one lazy module per episode under generated/transcripts/<i>.ts plus dynamic-import
 *  thunks + line counts in generated/transcripts.ts so visiting one episode loads only
 *  its own transcript. */
function emitTranscripts(episodes: ManifestEpisode[]): string {
  const dir = path.join(OUT_DIR, "transcripts");
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });

  const thunks: string[] = [];
  const counts: Record<string, number> = {};
  episodes.forEach((e, i) => {
    const normalized = e.transcript.map((line) =>
      typeof line.startMs === "number"
        ? { speaker: line.speaker, name: line.name, text: line.text, startMs: line.startMs }
        : { speaker: line.speaker, name: line.name, text: line.text },
    );
    fs.writeFileSync(
      path.join(dir, `${i}.ts`),
      `// AUTO-GENERATED by @astra/content-build. Do not edit.\nimport type { GeneratedTranscriptLine } from "../transcripts";\nconst lines: GeneratedTranscriptLine[] = ${JSON.stringify(normalized)};\nexport default lines;\n`,
    );
    thunks.push(`  ${JSON.stringify(e.id)}: () => import("./transcripts/${i}"),`);
    counts[e.id] = normalized.length;
  });

  const body = [
    "/** Episode transcripts (speaker-attributed, audio-tags stripped, host names",
    " *  resolved — all by the backend), code-split one lazy module per episode so",
    " *  opening an episode loads only its own transcript. */",
    "export interface GeneratedTranscriptLine {",
    "  speaker: string;",
    "  name: string;",
    "  text: string;",
    "  startMs?: number;",
    "}",
    "",
    "export const TRANSCRIPT_LOADERS: Record<string, () => Promise<{ default: GeneratedTranscriptLine[] }>> = {",
    ...thunks,
    "};",
    `export const TRANSCRIPT_COUNTS: Record<string, number> = ${JSON.stringify(counts)};`,
    "",
  ].join("\n");
  emitModule(OUT_DIR, "transcripts.ts", body);
  return `transcripts: ${episodes.length} episodes code-split`;
}

/** The /episodes.json deep-link map + /feed.xml podcast RSS feed. */
function emitPublicArtifacts(
  episodes: ManifestEpisode[],
  baseUrl: string,
  iconVersion: string,
): string {
  const map: Record<string, { link: string; title: string }> = {};
  for (const e of episodes) {
    map[e.date] = { link: `${baseUrl}/episode/${e.id}`, title: e.episodeTitle };
  }
  fs.mkdirSync(PUBLIC_DIR, { recursive: true });
  fs.writeFileSync(path.join(PUBLIC_DIR, "episodes.json"), JSON.stringify(map));

  const rss = renderPodcastRss(
    episodes.map((e) => ({
      ...e,
      audioBytes: e.audioBytes ?? 0,
      mp3Url: mp3Url(e.id, e.audioVersion),
    })),
    { title: SITE_TITLE, description: SITE_DESCRIPTION, baseUrl, iconVersion },
  );
  fs.writeFileSync(path.join(PUBLIC_DIR, "feed.xml"), rss);
  const audioCount = episodes.filter((e) => e.hasAudio).length;
  return `public: episodes.json (${Object.keys(map).length}), feed.xml (${audioCount} audio items) @ ${baseUrl}`;
}

const episodesSource = defineContentSource({
  name: "episodes",
  build() {
    const manifest = JSON.parse(fs.readFileSync(SNAPSHOT, "utf8")) as Manifest;
    const episodes = manifest.episodes;
    // Node-safe config locator (works under bun-run, vite, and vitest).
    const cfg = loadSiteConfig();
    const publicOrigin = cfg.mouthpieceFrontend.publicOrigin.replace(/\/$/, "");
    const akashaOrigin = cfg.akashaFrontend.publicOrigin.replace(/\/$/, "");
    const iconVersion = computeIconVersion();
    const catalogSummary = emitEpisodes(episodes, { publicOrigin, akashaOrigin, iconVersion });
    const transcriptSummary = emitTranscripts(episodes);
    const publicSummary = emitPublicArtifacts(episodes, publicOrigin, iconVersion);
    return `${catalogSummary}\n  ${transcriptSummary}\n  ${publicSummary}`;
  },
});

export async function main(): Promise<void> {
  const summaries = await buildContent(OUT_DIR, [episodesSource]);
  for (const s of summaries) console.log(`  ${s}`);
}

if (import.meta.main) {
  await main();
}

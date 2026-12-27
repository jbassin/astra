/**
 * The episode catalog, filtered by who is asking: special episodes exist only for the home
 * network and Tailscale (`local`). Server-only. Every surface that names an episode (pages,
 * feed, deep-link map, audio) reads the catalog through here, and the browser gets it through
 * `episodeFns.ts`, so a special never reaches a public client, not even inside a JS bundle.
 */
import { EPISODES, type GeneratedEpisode } from "../../generated/episodes";
import { type GeneratedTranscriptLine, TRANSCRIPT_LOADERS } from "../../generated/transcripts";

/** What the grid shows; the rest of an episode loads with its own page. */
export type EpisodeSummary = Omit<
  GeneratedEpisode,
  "audioBytes" | "chapters" | "synopsis" | "wikiLinks"
>;

export type EpisodeNeighbour = Pick<GeneratedEpisode, "id" | "kind" | "episodeNo" | "episodeTitle">;

interface EpisodePage {
  episode: GeneratedEpisode;
  prev: EpisodeNeighbour | null;
  next: EpisodeNeighbour | null;
  transcript: GeneratedTranscriptLine[];
}

export function visibleEpisodes(local: boolean): GeneratedEpisode[] {
  return local ? EPISODES : EPISODES.filter((e) => e.kind !== "special");
}

export function catalogData(local: boolean): EpisodeSummary[] {
  return visibleEpisodes(local).map(
    ({ audioBytes: _a, chapters: _c, synopsis: _s, wikiLinks: _w, ...summary }) => summary,
  );
}

function neighbour(e: GeneratedEpisode | undefined): EpisodeNeighbour | null {
  return e
    ? { id: e.id, kind: e.kind, episodeNo: e.episodeNo, episodeTitle: e.episodeTitle }
    : null;
}

/** One episode's page, or null when it doesn't exist for this client. */
export async function episodePageData(id: string, local: boolean): Promise<EpisodePage | null> {
  const episodes = visibleEpisodes(local);
  const index = episodes.findIndex((e) => e.id === id);
  const episode = episodes[index];
  if (!episode) return null;
  const load = TRANSCRIPT_LOADERS[id];
  return {
    episode,
    prev: neighbour(episodes[index - 1]),
    next: neighbour(episodes[index + 1]),
    transcript: load ? (await load()).default : [],
  };
}

/**
 * Whether this client may fetch `/audio/<id>.mp3`. A public client gets only the audio of
 * episodes it can see, so a file seeded before its episode is in the catalog stays private.
 */
export function canFetchAudio(pathname: string, local: boolean): boolean {
  return local || visibleEpisodes(false).some((e) => pathname === `/audio/${e.id}.mp3`);
}

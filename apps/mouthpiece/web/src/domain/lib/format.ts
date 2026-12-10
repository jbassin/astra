// Display helpers for Mouthpiece (pure, isomorphic).

export type EpisodeKind = "session" | "recap" | "special";

/** Format a millisecond runtime as "M:SS" (or "H:MM:SS" past an hour). */
export function formatRuntime(ms: number): string {
  const total = Math.round(ms / 1000);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** Summed runtime across episodes (0 until audio is seeded — durationMs is 0 then). */
export function sumRuntimeMs(episodes: ReadonlyArray<{ durationMs: number }>): number {
  return episodes.reduce((sum, e) => sum + (e.durationMs || 0), 0);
}

/** Display badge for an episode: "#12"/"Episode 12", "Special", or "Recap". */
export function episodeBadge(
  episode: { kind: EpisodeKind; episodeNo: number },
  style: "short" | "long" = "short",
): string {
  if (episode.kind === "special") return "Special";
  if (episode.kind === "recap") return "Recap";
  if (episode.episodeNo > 0) {
    return style === "long" ? `Episode ${episode.episodeNo}` : `#${episode.episodeNo}`;
  }
  return "Recap";
}

/** Extract the clean leading YYYY-M-D date from a regular, recap, or special date token. */
export function formatEpisodeDate(dateToken: string): string {
  const match = /^(\d{4}-\d{1,2}-\d{1,2})/.exec(dateToken);
  return match?.[1] ?? dateToken;
}

/** Build the Akasha wiki URL for a page path (mirrors Quartz's `sluggify` + `simplifySlug`). */
export function akashaPageUrl(akashaOrigin: string, pagePath: string): string {
  const base = akashaOrigin.replace(/\/$/, "");
  const slug = pagePath
    .replaceAll(/^\/+|\/+$/g, "")
    .split("/")
    .map((segment) =>
      segment
        .replaceAll(/\s/g, "-")
        .replaceAll("&", "-and-")
        .replaceAll("%", "-percent")
        .replaceAll("?", "")
        .replaceAll("#", ""),
    )
    .join("/")
    .replace(/\/index$/i, "");
  return `${base}/${encodeURI(slug)}`;
}

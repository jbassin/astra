// Pure RSS 2.0 + iTunes podcast feed builder for Mouthpiece.
// Emitted to public/feed.xml by scripts/build-content.ts (same pattern as akasha's index.xml).

export interface RssEpisode {
  id: string;
  kind: "session" | "recap" | "special";
  episodeNo: number;
  arcTitle: string;
  date: string;
  dateSortKey: number;
  episodeTitle: string;
  synopsis: string;
  durationMs: number;
  audioBytes: number;
  hasAudio: boolean;
  mp3Url: string;
}

interface RssSite {
  title: string;
  description: string;
  baseUrl: string;
  iconVersion?: string;
}

function escapeXml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
}

/** Parse leading YYYY-M-D from an episode date token into an RFC 2822 UTC date string. */
export function toRfc2822Date(dateToken: string): string | null {
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(dateToken);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const d = new Date(Date.UTC(year, month - 1, day, 12, 0, 0));
  if (Number.isNaN(d.getTime())) return null;
  return d.toUTCString();
}

function itemTitle(e: RssEpisode): string {
  if (e.kind === "special") return `Special — ${e.episodeTitle}`;
  if (e.kind === "recap") return `Recap — ${e.episodeTitle}`;
  return e.episodeNo > 0 ? `#${e.episodeNo} — ${e.episodeTitle}` : e.episodeTitle;
}

/** Render a valid RSS 2.0 + iTunes podcast feed for all audio-bearing episodes (newest first). */
export function renderPodcastRss(episodes: ReadonlyArray<RssEpisode>, site: RssSite): string {
  const base = site.baseUrl.replace(/\/$/, "");
  const iconQuery = site.iconVersion ? `?v=${site.iconVersion}` : "";
  const artworkUrl = `${base}/icon-512.png${iconQuery}`;
  const feedUrl = `${base}/feed.xml`;

  // Podcast apps expect newest episodes first.
  const audioEpisodes = episodes.filter((e) => e.hasAudio).toReversed();

  const items = audioEpisodes.map((e) => {
    const link = `${base}/episode/${encodeURIComponent(e.id)}`;
    const enclosureUrl = `${base}${e.mp3Url}`;
    const pubDate = toRfc2822Date(e.date);
    const durationSec = e.durationMs > 0 ? Math.round(e.durationMs / 1000) : 0;
    const title = itemTitle(e);
    const desc = e.synopsis || `${e.arcTitle} — ${e.episodeTitle}`;
    const lines = [
      "    <item>",
      `      <title>${escapeXml(title)}</title>`,
      `      <link>${escapeXml(link)}</link>`,
      `      <guid isPermaLink="false">${escapeXml(e.id)}</guid>`,
      ...(pubDate ? [`      <pubDate>${pubDate}</pubDate>`] : []),
      `      <description>${escapeXml(desc)}</description>`,
      `      <itunes:summary>${escapeXml(desc)}</itunes:summary>`,
      `      <enclosure url="${escapeXml(enclosureUrl)}" length="${Math.max(0, e.audioBytes)}" type="audio/mpeg"/>`,
      ...(durationSec > 0 ? [`      <itunes:duration>${durationSec}</itunes:duration>`] : []),
      ...(e.episodeNo > 0 ? [`      <itunes:episode>${e.episodeNo}</itunes:episode>`] : []),
      `      <itunes:episodeType>${e.kind === "session" ? "full" : "bonus"}</itunes:episodeType>`,
      "    </item>",
    ];
    return lines.join("\n");
  });

  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">',
    "  <channel>",
    `    <title>${escapeXml(site.title)}</title>`,
    `    <link>${escapeXml(base)}</link>`,
    `    <atom:link href="${escapeXml(feedUrl)}" rel="self" type="application/rss+xml"/>`,
    `    <description>${escapeXml(site.description)}</description>`,
    "    <language>en-us</language>",
    "    <itunes:author>Bram, Maeve &amp; Nell</itunes:author>",
    "    <itunes:explicit>false</itunes:explicit>",
    `    <itunes:image href="${escapeXml(artworkUrl)}"/>`,
    "    <image>",
    `      <url>${escapeXml(artworkUrl)}</url>`,
    `      <title>${escapeXml(site.title)}</title>`,
    `      <link>${escapeXml(base)}</link>`,
    "    </image>",
    ...items,
    "  </channel>",
    "</rss>",
    "",
  ].join("\n");
}

import { describe, expect, test } from "vitest";

import { renderPodcastRss, type RssEpisode, toRfc2822Date } from "./rss";

function ep(overrides: Partial<RssEpisode> = {}): RssEpisode {
  return {
    id: "000.through-a-song-darkly.2026-12-8",
    kind: "session",
    episodeNo: 12,
    arcTitle: "Through a Song, Darkly",
    date: "2026-12-8",
    dateSortKey: 20261208,
    episodeTitle: "The Concept of a Bar",
    synopsis: "Bram & Maeve talk <lore>.",
    durationMs: 2_672_849,
    audioBytes: 42_766_044,
    hasAudio: true,
    mp3Url: "/audio/000.through-a-song-darkly.2026-12-8.mp3?v=abc-123",
    ...overrides,
  };
}

describe("toRfc2822Date", () => {
  test("parses regular and special date tokens to UTC RFC 2822", () => {
    expect(toRfc2822Date("2026-12-8")).toBe("Tue, 08 Dec 2026 12:00:00 GMT");
    expect(toRfc2822Date("2026-10-29-special-tier-list")).toBe("Thu, 29 Oct 2026 12:00:00 GMT");
    expect(toRfc2822Date("not-a-date")).toBeNull();
  });
});

describe("renderPodcastRss", () => {
  test("emits audio-only episodes newest-first with escaped XML and iTunes tags", () => {
    const xml = renderPodcastRss(
      [
        ep({
          id: "000.s.2026-5-7",
          episodeNo: 1,
          date: "2026-5-7",
          episodeTitle: "Pilot",
          hasAudio: true,
        }),
        ep({
          id: "000.s.2026-5-11",
          episodeNo: 2,
          date: "2026-5-11",
          episodeTitle: "Unrendered",
          hasAudio: false,
        }),
        ep({
          id: "000.s.2026-10-29-special-tier-list",
          kind: "special",
          episodeNo: 0,
          date: "2026-10-29-special-tier-list",
          episodeTitle: "Villain Tier List",
          hasAudio: true,
        }),
      ],
      {
        title: "Mouthpiece",
        description: "The Færrin podcast",
        baseUrl: "https://mouthpiece.iridi.cc/",
        iconVersion: "deadbeef",
      },
    );

    expect(xml).toContain('href="https://mouthpiece.iridi.cc/feed.xml"');
    expect(xml).toContain('href="https://mouthpiece.iridi.cc/icon-512.png?v=deadbeef"');
    expect(xml).not.toContain("Unrendered");
    // Newest first: special appears before Pilot.
    expect(xml.indexOf("Special — Villain Tier List")).toBeLessThan(xml.indexOf("#1 — Pilot"));
    expect(xml).toContain("<itunes:episodeType>bonus</itunes:episodeType>");
    expect(xml).toContain("<itunes:episodeType>full</itunes:episodeType>");
    expect(xml).toContain("Bram &amp; Maeve talk &lt;lore&gt;.");
    expect(xml).toContain('length="42766044" type="audio/mpeg"');
  });
});

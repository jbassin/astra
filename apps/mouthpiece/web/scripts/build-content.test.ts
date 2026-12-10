import fs from "node:fs";
import path from "node:path";

import { describe, expect, test } from "vitest";

// The global-setup runs build-content first, so the generated modules exist.
import { EPISODES, SITE } from "@/generated/episodes";
import { TRANSCRIPT_COUNTS, TRANSCRIPT_LOADERS } from "@/generated/transcripts";

function defined<T>(value: T | undefined, what: string): T {
  if (value === undefined) throw new Error(`expected ${what}`);
  return value;
}

describe("build-content (reads the committed episodes-index.json)", () => {
  test("emits the catalog + SITE meta incl. iconVersion and origins", () => {
    expect(SITE.title).toBe("Mouthpiece");
    expect(SITE.publicOrigin).toMatch(/^https?:\/\//);
    expect(SITE.akashaOrigin).toMatch(/^https?:\/\//);
    expect(SITE.iconVersion).toMatch(/^[0-9a-f]{8}$/);
    // The snapshot is live-derived (grows as the pipeline runs) — assert a floor, not
    // an exact count, matching akasha's content-agnostic cutover posture.
    expect(EPISODES.length).toBeGreaterThanOrEqual(7);
  });

  test("episodes are sorted by date; recaps and specials are episode 0", () => {
    expect(defined(EPISODES[0], "an episode").episodeNo).toBe(1);
    const keys = EPISODES.map((e) => e.dateSortKey);
    expect([...keys]).toEqual([...keys].sort((a, b) => a - b));
    // The catalog is live data, so assert its shape, not its counts: recaps and
    // specials carry episodeNo 0 and a "-recap-of-" or "-special-" id; every session is
    // numbered.
    for (const e of EPISODES) {
      expect(Number.isInteger(e.episodeNo) && e.episodeNo >= 0).toBe(true);
      expect(e.episodeNo === 0).toBe(/-(recap-of|special)-/.test(e.id.split(".").at(-1) ?? ""));
    }
  });

  test("catalog carries the load-bearing fields incl. a same-origin mp3Url", () => {
    const e = defined(EPISODES[0], "an episode");
    expect(e.arcTitle).toBe("Through a Song, Darkly");
    expect(e.hosts.A?.name).toBe("Bram");
    // EPISODES[0] is a historical (metadata-only) entry → no audioVersion → no ?v=
    expect(e.mp3Url).toBe(`/audio/${e.id}.mp3`);
    expect(Array.isArray(e.chapters)).toBe(true);
    expect(Array.isArray(e.wikiLinks)).toBe(true);
  });

  test("transcripts code-split into per-episode lazy loaders, keyed by episode id", async () => {
    const e = defined(EPISODES[0], "an episode");
    const loader = defined(TRANSCRIPT_LOADERS[e.id], "a transcript loader");
    const lines = (await loader()).default;
    expect(lines.length).toBeGreaterThan(0);
    expect(TRANSCRIPT_COUNTS[e.id]).toBe(lines.length);
    expect(defined(lines[0], "a transcript line").name).toMatch(/Bram|Maeve|Pip/);
    // the catalog episode shape no longer carries the transcript inline
    expect(e).not.toHaveProperty("transcript");
  });

  test("emits public/feed.xml podcast RSS feed", () => {
    const feedPath = path.resolve(import.meta.dirname, "../public/feed.xml");
    const xml = fs.readFileSync(feedPath, "utf8");
    expect(xml).toContain('<?xml version="1.0" encoding="UTF-8"?>');
    expect(xml).toContain('<rss version="2.0"');
    expect(xml).toContain("<title>Mouthpiece</title>");
    expect(xml).toContain("/feed.xml");
  });
});

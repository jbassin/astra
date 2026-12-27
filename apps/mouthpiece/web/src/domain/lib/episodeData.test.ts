import { describe, expect, test, vi } from "vitest";

import { canFetchAudio, catalogData, episodePageData, visibleEpisodes } from "./episodeData";

const SPECIAL = "000.arc.2026-10-29-special-tier-list";

// The checked-in fixture has no special episode, so this catalog supplies one of each kind.
vi.mock("../../generated/episodes", () => ({
  EPISODES: [
    { id: "000.arc.2026-10-19", kind: "session", episodeNo: 1, episodeTitle: "One" },
    { id: "000.arc.2026-10-29-special-tier-list", kind: "special", episodeNo: 0 },
    { id: "000.arc.2026-11-2-recap-of-2026-5-7", kind: "recap", episodeNo: 0 },
  ],
}));
vi.mock("../../generated/transcripts", () => ({
  TRANSCRIPT_LOADERS: {
    "000.arc.2026-10-29-special-tier-list": () => Promise.resolve({ default: [{ text: "hi" }] }),
  },
}));

describe("special episodes are local-only", () => {
  test("the catalog and feed list them only for a local client", () => {
    expect(visibleEpisodes(true).map((e) => e.kind)).toEqual(["session", "special", "recap"]);
    expect(visibleEpisodes(false).map((e) => e.kind)).toEqual(["session", "recap"]);
    expect(catalogData(false).some((e) => e.id === SPECIAL)).toBe(false);
  });

  test("a special's page exists only for a local client", async () => {
    expect((await episodePageData(SPECIAL, true))?.transcript).toHaveLength(1);
    expect(await episodePageData(SPECIAL, false)).toBeNull();
  });

  test("Prev/Next skip a special for a public client", async () => {
    const first = "000.arc.2026-10-19";
    expect((await episodePageData(first, true))?.next?.id).toBe(SPECIAL);
    const page = await episodePageData(first, false);
    expect(page?.prev).toBeNull();
    expect(page?.next?.id).toBe("000.arc.2026-11-2-recap-of-2026-5-7");
  });

  test("public audio is limited to the episodes a public client can see", () => {
    expect(canFetchAudio("/audio/000.arc.2026-10-19.mp3", false)).toBe(true);
    expect(canFetchAudio(`/audio/${SPECIAL}.mp3`, false)).toBe(false);
    expect(canFetchAudio(`/audio/${SPECIAL}.mp3`, true)).toBe(true);
    // Seeded, but not in the catalog yet.
    expect(canFetchAudio("/audio/000.arc.2026-12-29-special-new.mp3", false)).toBe(false);
  });
});

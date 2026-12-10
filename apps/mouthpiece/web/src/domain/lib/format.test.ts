import { describe, expect, test } from "vitest";

import {
  akashaPageUrl,
  episodeBadge,
  formatEpisodeDate,
  formatRuntime,
  sumRuntimeMs,
} from "./format";

describe("formatRuntime", () => {
  test("M:SS under an hour", () => {
    expect(formatRuntime(0)).toBe("0:00");
    expect(formatRuntime(90_000)).toBe("1:30");
    expect(formatRuntime(5_000)).toBe("0:05");
  });

  test("H:MM:SS past an hour", () => {
    expect(formatRuntime(3_661_000)).toBe("1:01:01");
    expect(formatRuntime(3_600_000)).toBe("1:00:00");
  });
});

describe("sumRuntimeMs", () => {
  test("sums durationMs, tolerating 0", () => {
    expect(sumRuntimeMs([{ durationMs: 1000 }, { durationMs: 2000 }])).toBe(3000);
    expect(sumRuntimeMs([{ durationMs: 0 }, { durationMs: 0 }])).toBe(0);
    expect(sumRuntimeMs([])).toBe(0);
  });
});

describe("episodeBadge", () => {
  test("distinguishes sessions, specials, and recaps", () => {
    expect(episodeBadge({ kind: "session", episodeNo: 12 }, "short")).toBe("#12");
    expect(episodeBadge({ kind: "session", episodeNo: 12 }, "long")).toBe("Episode 12");
    expect(episodeBadge({ kind: "special", episodeNo: 0 }, "short")).toBe("Special");
    expect(episodeBadge({ kind: "special", episodeNo: 0 }, "long")).toBe("Special");
    expect(episodeBadge({ kind: "recap", episodeNo: 0 }, "short")).toBe("Recap");
  });
});

describe("formatEpisodeDate", () => {
  test("extracts the leading date from special and recap tokens", () => {
    expect(formatEpisodeDate("2026-12-8")).toBe("2026-12-8");
    expect(formatEpisodeDate("2026-10-29-special-tier-list")).toBe("2026-10-29");
    expect(formatEpisodeDate("2026-6-8-recap-of-2026-5-7")).toBe("2026-6-8");
  });
});

describe("akashaPageUrl", () => {
  test("slugifies spaces, ampersands, unicode, and trailing index like Quartz", () => {
    expect(akashaPageUrl("https://akasha.iridi.cc/", "Org/The Accord")).toBe(
      "https://akasha.iridi.cc/Org/The-Accord",
    );
    expect(akashaPageUrl("https://akasha.iridi.cc", "Geography/Færrin/Hallia/index")).toBe(
      "https://akasha.iridi.cc/Geography/F%C3%A6rrin/Hallia",
    );
    expect(akashaPageUrl("https://akasha.iridi.cc", "People/Salt & Ash")).toBe(
      "https://akasha.iridi.cc/People/Salt--and--Ash",
    );
  });
});

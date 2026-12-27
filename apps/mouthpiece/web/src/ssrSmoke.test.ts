import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { describeSsrSmoke } from "@astra/site-kit/ssrSmoke";
import { expect, test } from "vitest";

import { EPISODES } from "@/generated/episodes";

describeSsrSmoke({
  appRoot: path.resolve(import.meta.dirname, ".."),
  routes: [
    { path: "/", contains: ["Mouthpiece", "/feed.xml"] },
    {
      path: "/episode/000.through-a-song-darkly.2026-5-7",
      contains: ["We&#x27;re Hot Rod People Now", "og:title", "Next →"],
    },
    { path: "/feed.xml", contains: ["<title>Mouthpiece</title>", "<item>"] },
    { path: "/episodes.json", contains: ["/episode/000.through-a-song-darkly.2026-5-7"] },
    { path: "/__no-such-page", status: 404, contains: ["This episode is private"] },
  ],
});

// Specials are for local clients only, so the catalog must stay on the server: a browser file
// that names any episode is a file that would name a special. Runs after the smoke's build.
test("no built browser file holds catalog data", () => {
  const clientDir = path.resolve(import.meta.dirname, "../dist/client");
  const files = readdirSync(clientDir, { recursive: true, encoding: "utf8" }).filter((f) =>
    /\.(js|json|map|xml|html)$/.test(f),
  );
  expect(files.length).toBeGreaterThan(0);
  for (const file of files) {
    const text = readFileSync(path.join(clientDir, file), "utf8");
    const named = EPISODES.filter((e) => text.includes(e.id) || text.includes(e.episodeTitle));
    expect(
      named.map((e) => e.id),
      file,
    ).toEqual([]);
  }
});

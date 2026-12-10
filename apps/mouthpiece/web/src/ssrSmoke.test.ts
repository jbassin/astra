import path from "node:path";

import { describeSsrSmoke } from "@astra/site-kit/ssrSmoke";

describeSsrSmoke({
  appRoot: path.resolve(import.meta.dirname, ".."),
  routes: [
    { path: "/", contains: ["Mouthpiece", "/feed.xml"] },
    {
      path: "/episode/000.through-a-song-darkly.2026-5-7",
      contains: ["We&#x27;re Hot Rod People Now", "og:title", "Next →"],
    },
    { path: "/__no-such-page", status: 404, contains: ["This episode is private"] },
  ],
});

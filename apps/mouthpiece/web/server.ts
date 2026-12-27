// Production SSR entry for the mouthpiece-frontend Compose service. Thin
// caller over @astra/site-kit's createSsrServer: the srvx + static + SSR-span
// spine lives in the lib; mouthpiece-frontend supplies only what's app-specific — its
// built SSR handler, the client-assets dir, and serviceName/port from config.kdl.
//
// `pnpm run build` bundles this file into `dist-server/main.mjs` (tsdown.config.ts), and
// the image runs that bundle. Run after `pnpm run build`:  pnpm run start

import path from "node:path";

import { findPackageRoot, loadConfig } from "@astra/config";
import { createSsrServer, loadSsrBuild } from "@astra/site-kit";

import { isLocalRequest } from "./src/domain/lib/clientNetwork";
import { canFetchAudio } from "./src/domain/lib/episodeData";

const APP = findPackageRoot(import.meta.dirname);
const { serviceName, port, audioDir } = loadConfig().mouthpieceFrontend;

createSsrServer({
  serviceName,
  port,
  ssr: await loadSsrBuild(APP),
  clientDir: path.join(APP, "dist", "client"),
  // The episode audio volume — served same-origin at /audio/<id>.mp3. The dir
  // is the runtime mount; the 173 MB never enters the image.
  // Special episodes' audio is for local clients only.
  staticMounts: [
    {
      urlPrefix: "/audio/",
      dir: audioDir,
      allow: (req, pathname) => canFetchAudio(pathname, isLocalRequest(req.headers)),
    },
  ],
});

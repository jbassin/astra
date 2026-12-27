import { createFileRoute } from "@tanstack/react-router";

import { isLocalRequest } from "@/domain/lib/clientNetwork";
import { visibleEpisodes } from "@/domain/lib/episodeData";
import { SITE } from "@/generated/site";

// The date -> {link, title} map the wiki and Discord link through. Rendered per request
// because specials are listed only for local clients.
function deepLinks({ request }: { request: Request }): Response {
  const map = Object.fromEntries(
    visibleEpisodes(isLocalRequest(request.headers)).map((e) => [
      e.date,
      { link: `${SITE.publicOrigin}/episode/${e.id}`, title: e.episodeTitle },
    ]),
  );
  return Response.json(map, { headers: { "cache-control": "private, max-age=0" } });
}

export const Route = createFileRoute("/episodes.json")({
  server: { handlers: { GET: deepLinks, HEAD: deepLinks } },
});

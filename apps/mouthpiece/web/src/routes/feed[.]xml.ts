import { createFileRoute } from "@tanstack/react-router";

import { isLocalRequest } from "@/domain/lib/clientNetwork";
import { visibleEpisodes } from "@/domain/lib/episodeData";
import { renderPodcastRss } from "@/domain/lib/rss";
import { SITE } from "@/generated/site";

// The podcast feed. Rendered per request because specials are listed only for local clients.
function feed({ request }: { request: Request }): Response {
  const xml = renderPodcastRss(visibleEpisodes(isLocalRequest(request.headers)), {
    title: SITE.title,
    description: SITE.description,
    baseUrl: SITE.publicOrigin,
    iconVersion: SITE.iconVersion,
  });
  return new Response(xml, {
    headers: { "content-type": "application/xml", "cache-control": "private, max-age=0" },
  });
}

export const Route = createFileRoute("/feed.xml")({
  server: { handlers: { GET: feed, HEAD: feed } },
});

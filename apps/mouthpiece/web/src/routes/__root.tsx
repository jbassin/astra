/// <reference types="vite/client" />
import { mouthpieceInterference, ShaderBackground } from "@astra/backdrop";
import { SiteDocument, siteHead } from "@astra/site-kit/document";
import { createRootRoute, Link, Outlet } from "@tanstack/react-router";
import "@astra/site-kit/theme";

import "@/styles/globals.css";
import "@/styles/listening.css";

export const Route = createRootRoute({
  head: () => {
    const base = siteHead({
      title: "Mouthpiece — the Færrin podcast",
      description: "The Færrin roundtable podcast",
    });
    return {
      ...base,
      links: [
        ...base.links,
        {
          rel: "alternate",
          type: "application/rss+xml",
          title: "Mouthpiece Podcast Feed",
          href: "/feed.xml",
        },
      ],
    };
  },
  component: RootComponent,
});

function RootComponent() {
  return (
    <SiteDocument rum={() => import("@/observe/rumConfig")}>
      <ShaderBackground spec={mouthpieceInterference} />
      <header className="site-head">
        <Link to="/" className="site-brand">
          Mouthpiece
        </Link>
        <span className="site-tagline">the Færrin roundtable</span>
        <a href="/feed.xml" className="site-rss" title="Subscribe in any podcast app">
          RSS
        </a>
      </header>
      <Outlet />
      <footer className="site-foot">
        <span>Mouthpiece — built from transcripts</span>
        <a href="/feed.xml" className="site-foot-rss">
          Podcast RSS
        </a>
      </footer>
    </SiteDocument>
  );
}

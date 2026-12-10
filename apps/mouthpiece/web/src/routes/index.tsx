import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";

import { EpisodeCard } from "@/domain/components/EpisodeCard";
import { episodeBadge, type EpisodeKind, formatRuntime, sumRuntimeMs } from "@/domain/lib/format";
import {
  type EpisodeProgress,
  type ListeningState,
  readListeningState,
} from "@/domain/lib/listening";
import { EPISODES, type GeneratedEpisode, SITE } from "@/generated/episodes";

type KindFilter = "all" | EpisodeKind;

// The episode grid (gothic void palette). Masthead + footer live in __root; this route
// owns the hero, client-side "Continue Listening" banner, kind/arc filters, sort toggle,
// and the EpisodeCard grid.
export const Route = createFileRoute("/")({
  component: HomeComponent,
});

function pickContinueEpisode(listening: ListeningState): GeneratedEpisode | null {
  if (listening.lastId) {
    const p = listening.byId[listening.lastId];
    if (p && !p.done && p.currentSec > 0) {
      return EPISODES.find((e) => e.id === listening.lastId) ?? null;
    }
  }
  for (let i = EPISODES.length - 1; i >= 0; i--) {
    const ep = EPISODES[i];
    if (!ep) continue;
    const p = listening.byId[ep.id];
    if (p && !p.done && p.currentSec > 0) return ep;
  }
  return null;
}

function ContinueBanner({
  episode,
  progress,
}: {
  episode: GeneratedEpisode;
  progress: EpisodeProgress;
}) {
  return (
    <section className="continue-banner" aria-label="Continue listening">
      <div className="continue-meta">
        <span className="continue-kicker">Continue Listening</span>
        <span className="continue-badge">{episodeBadge(episode, "short")}</span>
      </div>
      <Link to="/episode/$id" params={{ id: episode.id }} className="continue-link">
        <span className="continue-title">{episode.episodeTitle}</span>
        <span className="continue-time">
          Resume at {formatRuntime(progress.currentSec * 1000)}
          {episode.durationMs > 0 ? ` / ${formatRuntime(episode.durationMs)}` : ""}
        </span>
      </Link>
    </section>
  );
}

function CatalogControls({
  presentKinds,
  arcs,
  kindFilter,
  arcFilter,
  newestFirst,
  onKindChange,
  onArcChange,
  onToggleSort,
}: {
  presentKinds: ReadonlyArray<EpisodeKind>;
  arcs: ReadonlyArray<readonly [string, string]>;
  kindFilter: KindFilter;
  arcFilter: string;
  newestFirst: boolean;
  onKindChange: (k: KindFilter) => void;
  onArcChange: (slug: string) => void;
  onToggleSort: () => void;
}) {
  return (
    <section className="catalog-controls" aria-label="Filter and sort episodes">
      {presentKinds.length > 1 && (
        <div className="filter-pills">
          <button
            type="button"
            className={`filter-pill${kindFilter === "all" ? " is-active" : ""}`}
            onClick={() => onKindChange("all")}
          >
            All
          </button>
          {presentKinds.map((k) => (
            <button
              key={k}
              type="button"
              className={`filter-pill${kindFilter === k ? " is-active" : ""}`}
              onClick={() => onKindChange(k)}
            >
              {k === "session" ? "Sessions" : k === "special" ? "Specials" : "Recaps"}
            </button>
          ))}
        </div>
      )}
      <div className="catalog-right">
        {arcs.length > 1 && (
          <label className="arc-select-wrap">
            <span className="sr-only">Filter by arc</span>
            <select
              className="arc-select"
              value={arcFilter}
              onChange={(e) => onArcChange(e.target.value)}
            >
              <option value="all">All arcs</option>
              {arcs.map(([slug, title]) => (
                <option key={slug} value={slug}>
                  {title}
                </option>
              ))}
            </select>
          </label>
        )}
        <button type="button" className="sort-toggle" onClick={onToggleSort}>
          {newestFirst ? "Newest first" : "Oldest first"}
        </button>
      </div>
    </section>
  );
}

function Hero({ count, totalMs }: { count: number; totalMs: number }) {
  return (
    <section className="hero">
      <span className="hero-ghost" aria-hidden="true">
        {String(count).padStart(2, "0")}
      </span>
      <p className="hero-kicker">Transmission Log</p>
      <h1 className="hero-title">{SITE.title}</h1>
      <p className="hero-lede">
        Three hosts talk through each Pathfinder&nbsp;2e session over a tavern table, grounded
        against the campaign wiki and rendered to audio.
      </p>
      <div className="hero-stats">
        <span>
          {count} Episode{count === 1 ? "" : "s"}
        </span>
        {totalMs > 0 && <span>{formatRuntime(totalMs)} total</span>}
        <a href="/feed.xml" className="hero-rss">
          RSS Feed
        </a>
      </div>
    </section>
  );
}

function HomeComponent() {
  const totalMs = sumRuntimeMs(EPISODES);
  const [listening, setListening] = useState<ListeningState>({ byId: {}, lastId: null });
  const [kindFilter, setKindFilter] = useState<KindFilter>("all");
  const [arcFilter, setArcFilter] = useState<string>("all");
  const [newestFirst, setNewestFirst] = useState(false);

  useEffect(() => {
    setListening(readListeningState(EPISODES.map((e) => e.id)));
  }, []);

  const arcs = useMemo(() => {
    const seen = new Map<string, string>();
    for (const e of EPISODES) {
      if (!seen.has(e.arcSlug)) seen.set(e.arcSlug, e.arcTitle);
    }
    return [...seen.entries()];
  }, []);

  const presentKinds = useMemo(() => {
    const set = new Set<EpisodeKind>(EPISODES.map((e) => e.kind));
    return (["session", "special", "recap"] as const).filter((k) => set.has(k));
  }, []);

  const continueEpisode = useMemo(() => pickContinueEpisode(listening), [listening]);
  const continueProgress = continueEpisode ? listening.byId[continueEpisode.id] : undefined;

  const visible = useMemo(() => {
    const filtered = EPISODES.filter((e) => {
      if (kindFilter !== "all" && e.kind !== kindFilter) return false;
      if (arcFilter !== "all" && e.arcSlug !== arcFilter) return false;
      return true;
    });
    return newestFirst ? filtered.toReversed() : filtered;
  }, [kindFilter, arcFilter, newestFirst]);

  return (
    <main className="wrap">
      <Hero count={EPISODES.length} totalMs={totalMs} />

      {continueEpisode && continueProgress && (
        <ContinueBanner episode={continueEpisode} progress={continueProgress} />
      )}

      {EPISODES.length > 1 && (
        <CatalogControls
          presentKinds={presentKinds}
          arcs={arcs}
          kindFilter={kindFilter}
          arcFilter={arcFilter}
          newestFirst={newestFirst}
          onKindChange={setKindFilter}
          onArcChange={setArcFilter}
          onToggleSort={() => setNewestFirst((v) => !v)}
        />
      )}

      {EPISODES.length === 0 ? (
        <p className="empty-state">No episodes yet.</p>
      ) : visible.length === 0 ? (
        <p className="empty-state">No episodes match those filters.</p>
      ) : (
        <section className="grid" aria-label="Episodes">
          {visible.map((e) => (
            <EpisodeCard key={e.id} episode={e} progress={listening.byId[e.id]} />
          ))}
        </section>
      )}
    </main>
  );
}

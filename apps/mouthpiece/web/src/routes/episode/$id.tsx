import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { useMemo, useRef, useState } from "react";

import Player, { type PlayerHandle } from "@/domain/components/Player";
import { akashaPageUrl, episodeBadge, formatEpisodeDate, formatRuntime } from "@/domain/lib/format";
import {
  EPISODES,
  type GeneratedChapter,
  type GeneratedEpisode,
  type GeneratedWikiLink,
  SITE,
} from "@/generated/episodes";
import { type GeneratedTranscriptLine, TRANSCRIPT_LOADERS } from "@/generated/transcripts";

// The episode page: per-episode head metadata (for Discord/social unfurls), lazy-loaded
// per-episode transcript, custom <Player>, clickable chapters, verified Akasha wiki links,
// audio-synced clickable transcript with search, and Prev/Next episode links.
// Roles are keyed by host NAME, not seat: seat C has held two different hosts (Pip, the
// Instigator, on the pre-2026-06 episodes; Nell, the Newcomer, from 2026-09).
const ROLE: Record<string, string> = {
  Bram: "Recapper",
  Maeve: "Lorekeeper",
  Pip: "Instigator",
  Nell: "Newcomer",
};

export const Route = createFileRoute("/episode/$id")({
  loader: async ({ params }) => {
    const index = EPISODES.findIndex((e) => e.id === params.id);
    const episode = index >= 0 ? EPISODES[index] : undefined;
    if (!episode) throw notFound();
    const load = TRANSCRIPT_LOADERS[params.id];
    const transcript = load ? (await load()).default : [];
    return { episode, index, transcript };
  },
  head: ({ loaderData }) => {
    if (!loaderData) return {};
    const { episode } = loaderData;
    const title = `${episode.episodeTitle} — ${SITE.title}`;
    const description = episode.synopsis || `${episode.arcTitle} — ${episode.episodeTitle}`;
    const url = `${SITE.publicOrigin}/episode/${encodeURIComponent(episode.id)}`;
    const image = `${SITE.publicOrigin}/icon-512.png${SITE.iconVersion ? `?v=${SITE.iconVersion}` : ""}`;
    return {
      meta: [
        { title },
        { name: "description", content: description },
        { property: "og:type", content: "article" },
        { property: "og:site_name", content: SITE.title },
        { property: "og:title", content: episode.episodeTitle },
        { property: "og:description", content: description },
        { property: "og:url", content: url },
        { property: "og:image", content: image },
      ],
    };
  },
  component: EpisodeComponent,
});

function EpisodeChapters({
  chapters,
  currentSec,
  onSeek,
}: {
  chapters: ReadonlyArray<GeneratedChapter>;
  currentSec: number;
  onSeek: (ms: number) => void;
}) {
  const currentMs = currentSec * 1000;
  let activeIdx = -1;
  if (currentSec > 0) {
    for (let i = 0; i < chapters.length; i++) {
      if ((chapters[i]?.startMs ?? Infinity) <= currentMs) activeIdx = i;
      else break;
    }
  }
  return (
    <section className="ep-chapters" aria-label="Chapters">
      <h2 className="ep-section">Chapters</h2>
      <ol className="chapter-list">
        {chapters.map((ch, i) => (
          <li
            key={`${ch.startMs}-${ch.title}`}
            className={`chapter-item${i === activeIdx ? " is-active" : ""}`}
          >
            <button type="button" className="chapter-btn" onClick={() => onSeek(ch.startMs)}>
              <span className="chapter-time">{formatRuntime(ch.startMs)}</span>
              <span className="chapter-title">{ch.title}</span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

function EpisodeWikiLinks({ links }: { links: ReadonlyArray<GeneratedWikiLink> }) {
  return (
    <section className="ep-wiki" aria-label="Mentioned on Akasha">
      <h2 className="ep-section">Mentioned on Akasha</h2>
      <div className="wiki-chips">
        {links.map((w) => (
          <a
            key={w.page}
            href={akashaPageUrl(SITE.akashaOrigin, w.page)}
            className="wiki-chip"
            target="_blank"
            rel="noopener noreferrer"
            title={w.note || w.page}
          >
            {w.name}
          </a>
        ))}
      </div>
    </section>
  );
}

function TranscriptLineRow({
  line,
  active,
  onSeek,
}: {
  line: GeneratedTranscriptLine;
  active: boolean;
  onSeek: (ms: number) => void;
}) {
  const startMs = line.startMs;
  return (
    <p className={`transcript-line ${line.speaker}${active ? " is-active" : ""}`}>
      {typeof startMs === "number" && (
        <button
          type="button"
          className="transcript-ts"
          onClick={() => onSeek(startMs)}
          title={`Jump to ${formatRuntime(startMs)}`}
        >
          {formatRuntime(startMs)}
        </button>
      )}
      <span className="transcript-name">{line.name}</span>{" "}
      <span className="transcript-text">{line.text}</span>
    </p>
  );
}

function EpisodeTranscript({
  transcript,
  currentSec,
  onSeek,
}: {
  transcript: ReadonlyArray<GeneratedTranscriptLine>;
  currentSec: number;
  onSeek: (ms: number) => void;
}) {
  const [query, setQuery] = useState("");
  const currentMs = currentSec * 1000;

  const activeLineIdx = useMemo(() => {
    if (currentSec <= 0 || transcript.length === 0) return -1;
    let active = -1;
    for (let i = 0; i < transcript.length; i++) {
      const start = transcript[i]?.startMs;
      if (typeof start === "number" && start <= currentMs) active = i;
    }
    return active;
  }, [transcript, currentMs, currentSec]);

  const normalizedQuery = query.trim().toLowerCase();
  const visibleLines = useMemo(() => {
    const indexed = transcript.map((line, i) => ({ line, i }));
    if (!normalizedQuery) return indexed;
    return indexed.filter(
      ({ line }) =>
        line.text.toLowerCase().includes(normalizedQuery) ||
        line.name.toLowerCase().includes(normalizedQuery),
    );
  }, [transcript, normalizedQuery]);

  return (
    <details className="ep-transcript">
      <summary className="ep-summary">
        Transcript <span className="ep-count">{transcript.length} lines</span>
      </summary>
      {transcript.length > 0 && (
        <div className="transcript-toolbar">
          <input
            type="search"
            className="transcript-search"
            placeholder="Filter transcript…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Filter transcript"
          />
          {normalizedQuery && (
            <span className="transcript-match-count">
              {visibleLines.length} match{visibleLines.length === 1 ? "" : "es"}
            </span>
          )}
        </div>
      )}
      <div className="transcript-root">
        {visibleLines.map(({ line, i }) => (
          <TranscriptLineRow key={i} line={line} active={i === activeLineIdx} onSeek={onSeek} />
        ))}
      </div>
    </details>
  );
}

function EpisodeNav({ prev, next }: { prev?: GeneratedEpisode; next?: GeneratedEpisode }) {
  if (!prev && !next) return null;
  return (
    <nav className="ep-nav" aria-label="Adjacent episodes">
      {prev ? (
        <Link to="/episode/$id" params={{ id: prev.id }} className="ep-nav-link is-prev">
          <span className="ep-nav-kicker">← Previous · {episodeBadge(prev, "short")}</span>
          <span className="ep-nav-title">{prev.episodeTitle}</span>
        </Link>
      ) : (
        <span />
      )}
      {next && (
        <Link to="/episode/$id" params={{ id: next.id }} className="ep-nav-link is-next">
          <span className="ep-nav-kicker">{episodeBadge(next, "short")} · Next →</span>
          <span className="ep-nav-title">{next.episodeTitle}</span>
        </Link>
      )}
    </nav>
  );
}

function EpisodeComponent() {
  const { episode, index, transcript } = Route.useLoaderData();
  const playerRef = useRef<PlayerHandle>(null);
  const [currentSec, setCurrentSec] = useState(0);

  const kind = episode.isMain ? "Campaign" : "One-Shot";
  const badge = episodeBadge(episode, "long");
  const dateLabel = formatEpisodeDate(episode.date);
  const prevEpisode = index > 0 ? EPISODES[index - 1] : undefined;
  const nextEpisode = index + 1 < EPISODES.length ? EPISODES[index + 1] : undefined;
  const seekMs = (ms: number) => playerRef.current?.seek(ms / 1000, true);

  return (
    <main className="wrap-narrow ep">
      <p className="ep-back">
        <Link to="/">← All Episodes</Link>
      </p>

      <header className="ep-head">
        <div className="ep-meta">
          <span className={`ep-num${episode.kind === "special" ? " is-special" : ""}`}>
            {badge}
          </span>
          <span className="ep-kind">{kind}</span>
          <span>{dateLabel}</span>
          {episode.durationMs > 0 && <span>{formatRuntime(episode.durationMs)}</span>}
        </div>
        <h1 className="ep-title">{episode.episodeTitle}</h1>
        <p className="ep-arc">{episode.arcTitle}</p>
        <div className="ep-hosts">
          {Object.entries(episode.hosts).map(([speaker, host]) => (
            <span key={speaker} className={`host ${speaker}`}>
              {host.name}
              {ROLE[host.name] ? ` · ${ROLE[host.name]}` : ""}
            </span>
          ))}
        </div>
      </header>

      {/* Keyed on episode.id so client-side Prev/Next nav cleanly resets the player. */}
      <section className="ep-player" aria-label="Player">
        <Player
          key={episode.id}
          ref={playerRef}
          id={episode.id}
          src={episode.mp3Url}
          title={episode.episodeTitle}
          artist={episode.arcTitle}
          runtimeMs={episode.durationMs}
          iconVersion={SITE.iconVersion || undefined}
          onTimeChange={setCurrentSec}
        />
      </section>

      {episode.chapters.length > 0 && (
        <EpisodeChapters chapters={episode.chapters} currentSec={currentSec} onSeek={seekMs} />
      )}

      {episode.synopsis && (
        <section className="ep-synopsis">
          <h2 className="ep-section">Synopsis</h2>
          <p className="ep-lede">{episode.synopsis}</p>
        </section>
      )}

      {episode.wikiLinks.length > 0 && <EpisodeWikiLinks links={episode.wikiLinks} />}

      <EpisodeTranscript transcript={transcript} currentSec={currentSec} onSeek={seekMs} />

      <EpisodeNav prev={prevEpisode} next={nextEpisode} />
    </main>
  );
}

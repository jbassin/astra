import { Link } from "@tanstack/react-router";

import { episodeBadge, formatEpisodeDate, formatRuntime } from "@/domain/lib/format";
import type { EpisodeProgress } from "@/domain/lib/listening";
import type { GeneratedEpisode } from "@/generated/episodes";

function progressMetrics(
  durationMs: number,
  progress?: EpisodeProgress,
): { pct: number; remainingMs: number } {
  if (!progress || progress.done || progress.currentSec <= 0 || durationMs <= 0) {
    return { pct: 0, remainingMs: 0 };
  }
  const pct = Math.min(
    99,
    Math.max(2, Math.round(((progress.currentSec * 1000) / durationMs) * 100)),
  );
  const remainingMs = Math.max(0, durationMs - progress.currentSec * 1000);
  return { pct, remainingMs };
}

// One episode in the grid (gothic re-skin of faerrin face's EpisodeCard).
// Surfaces `kind` ("Special" / "Recap" / "#N"), clean date, and client-side listening progress.
export function EpisodeCard({
  episode,
  progress,
}: {
  episode: GeneratedEpisode;
  progress?: EpisodeProgress;
}) {
  const kind = episode.isMain ? "Campaign" : "One-Shot";
  const badge = episodeBadge(episode, "short");
  const dateLabel = formatEpisodeDate(episode.date);
  const { pct, remainingMs } = progressMetrics(episode.durationMs, progress);
  const runtimeLabel =
    remainingMs > 0
      ? `${formatRuntime(remainingMs)} left`
      : episode.durationMs > 0
        ? formatRuntime(episode.durationMs)
        : "";

  return (
    <Link
      to="/episode/$id"
      params={{ id: episode.id }}
      className={`card${progress?.done ? " is-done" : ""}`}
    >
      <div className="card-top">
        <span className={`card-num${episode.kind === "special" ? " is-special" : ""}`}>
          {badge}
        </span>
        <span className="card-kind">{kind}</span>
        {progress?.done && <span className="card-status is-done">Played</span>}
        <span className="card-date">{dateLabel}</span>
      </div>
      <h2 className="card-title">{episode.episodeTitle}</h2>
      <p className="card-arc">{episode.arcTitle}</p>
      <div className="card-foot">
        <span className="hosts">
          {Object.entries(episode.hosts).map(([speaker, host]) => (
            <span key={speaker} className={`host ${speaker}`}>
              {host.name}
            </span>
          ))}
        </span>
        {runtimeLabel && (
          <span className={`card-runtime${remainingMs > 0 ? " is-resume" : ""}`}>
            {runtimeLabel}
          </span>
        )}
      </div>
      {pct > 0 && (
        <div className="card-progress" aria-hidden="true">
          <div className="card-progress-fill" style={{ width: `${pct}%` }} />
        </div>
      )}
    </Link>
  );
}

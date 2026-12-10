// Client-only localStorage helpers for playback progress, speed, and completion.
// Preserves the existing `caster:pos:<id>` key so listeners keep their saved positions.

const PLAYBACK_RATES = [1, 1.25, 1.5, 1.75, 2] as const;

const POS_PREFIX = "caster:pos:";
const DONE_PREFIX = "caster:done:";
const RATE_KEY = "caster:rate";
const LAST_KEY = "caster:last";

export interface EpisodeProgress {
  currentSec: number;
  done: boolean;
}

export interface ListeningState {
  byId: Record<string, EpisodeProgress>;
  lastId: string | null;
}

export function readSavedPosition(id: string): number {
  try {
    const n = Number(localStorage.getItem(`${POS_PREFIX}${id}`));
    return Number.isFinite(n) && n > 0 ? n : 0;
  } catch {
    return 0;
  }
}

export function savePosition(id: string, seconds: number): void {
  try {
    if (Number.isFinite(seconds) && seconds > 0) {
      localStorage.setItem(`${POS_PREFIX}${id}`, String(seconds));
      localStorage.setItem(LAST_KEY, id);
      localStorage.removeItem(`${DONE_PREFIX}${id}`);
    }
  } catch {
    /* storage unavailable (private mode) — ignore */
  }
}

export function markEpisodeDone(id: string): void {
  try {
    localStorage.removeItem(`${POS_PREFIX}${id}`);
    localStorage.setItem(`${DONE_PREFIX}${id}`, "1");
    if (localStorage.getItem(LAST_KEY) === id) {
      localStorage.removeItem(LAST_KEY);
    }
  } catch {
    /* ignore */
  }
}

export function readSavedRate(): number {
  try {
    const raw = Number(localStorage.getItem(RATE_KEY));
    return PLAYBACK_RATES.find((r) => r === raw) ?? 1;
  } catch {
    return 1;
  }
}

export function saveRate(rate: number): void {
  try {
    localStorage.setItem(RATE_KEY, String(rate));
  } catch {
    /* ignore */
  }
}

export function nextPlaybackRate(current: number): number {
  const idx = PLAYBACK_RATES.findIndex((r) => r === current);
  return PLAYBACK_RATES[(idx + 1) % PLAYBACK_RATES.length] ?? 1;
}

export function readListeningState(episodeIds: ReadonlyArray<string>): ListeningState {
  const byId: Record<string, EpisodeProgress> = {};
  let lastId: string | null = null;
  try {
    lastId = localStorage.getItem(LAST_KEY);
    for (const id of episodeIds) {
      const pos = readSavedPosition(id);
      const done = localStorage.getItem(`${DONE_PREFIX}${id}`) === "1";
      if (pos > 0 || done) {
        byId[id] = { currentSec: pos, done };
      }
    }
  } catch {
    return { byId: {}, lastId: null };
  }
  return { byId, lastId };
}

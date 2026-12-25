import { useSyncExternalStore } from "react";

/** How this browser likes to search. Null sources: whatever the API is set to. */
export type Preferences = { sources: number | null; rerank: boolean };

const KEY = "chunktra.preferences";
const DEFAULTS: Preferences = { sources: null, rerank: true };
const listeners = new Set<() => void>();
let raw: string | null = null;
let parsed = DEFAULTS;

export function readPreferences(): Preferences {
  const now = localStorage.getItem(KEY);
  if (now === raw) return parsed;
  raw = now;
  try {
    const p = JSON.parse(now ?? "{}");
    const good = Number.isInteger(p.sources) && p.sources >= 1 && p.sources <= 10;
    parsed = { sources: good ? p.sources : null, rerank: p.rerank !== false };
  } catch {
    parsed = DEFAULTS;
  }
  return parsed;
}

export function savePreferences(change: Partial<Preferences>) {
  localStorage.setItem(KEY, JSON.stringify({ ...readPreferences(), ...change }));
  listeners.forEach((f) => f());
}

export const usePreferences = () =>
  useSyncExternalStore(
    (f) => {
      listeners.add(f);
      return () => listeners.delete(f);
    },
    readPreferences,
    () => DEFAULTS,
  );

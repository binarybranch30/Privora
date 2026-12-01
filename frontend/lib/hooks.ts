"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** Poll a loader while the tab is visible. Keeps the last good value on transient errors.
 *  State is tagged with the key it was loaded for, so switching workspace or item never shows stale data. */
export function usePoll<T>(load: (signal: AbortSignal) => Promise<T>, interval: number, key: string, enabled = true) {
  const [state, setState] = useState<{ key: string; data?: T; error?: Error }>({ key });
  const loader = useRef(load);
  useEffect(() => { loader.current = load; });
  const tick = useRef(0);
  const current = useRef(key);
  useEffect(() => { current.current = key; }, [key]);

  const refresh = useCallback(async () => {
    const controller = new AbortController();
    const run = ++tick.current;
    const forKey = current.current;
    try {
      const value = await loader.current(controller.signal);
      if (run === tick.current) setState({ key: forKey, data: value });
    } catch (failure) {
      if ((failure as Error).name !== "AbortError" && run === tick.current)
        setState(previous => ({ key: forKey, data: previous.key === forKey ? previous.data : undefined, error: failure as Error }));
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void refresh(); }, interval);
    const onVisible = () => { if (document.visibilityState === "visible") void refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [interval, key, refresh, enabled]);

  const fresh = state.key === key;
  return { data: fresh ? state.data : undefined, error: fresh ? state.error : undefined, refresh };
}

/** The current time, refreshed on an interval, for "2m ago" labels. */
export function useNow(interval = 5000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), interval); return () => window.clearInterval(timer); }, [interval]);
  return now;
}

/** Run a mutation with busy and error state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = useCallback(async <T,>(action: () => Promise<T>) => {
    setBusy(true); setError(undefined);
    try { return await action(); }
    catch (failure) { setError((failure as Error).message); return undefined; }
    finally { setBusy(false); }
  }, []);
  return { busy, error, run, clearError: () => setError(undefined) };
}

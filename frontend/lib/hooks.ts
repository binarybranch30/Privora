"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api";

/** Poll a loader while the tab is visible. Keeps the last good value on transient errors. */
export function usePoll<T>(load: (signal: AbortSignal) => Promise<T>, interval: number, key: string) {
  // State is tagged with the key it was loaded for, so switching workspace or item never shows stale data.
  const [state, setState] = useState<{ key: string; data?: T; error?: ApiError | Error }>({ key });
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
      if ((failure as Error).name !== "AbortError" && run === tick.current) setState(previous => ({ key: forKey, data: previous.key === forKey ? previous.data : undefined, error: failure as Error }));
    }
  }, []);

  useEffect(() => {
    let alive = true;
    void refresh();
    const timer = window.setInterval(() => { if (alive && document.visibilityState === "visible") void refresh(); }, interval);
    const onVisible = () => { if (document.visibilityState === "visible") void refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { alive = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [interval, key, refresh]);

  const fresh = state.key === key;
  return { data: fresh ? state.data : undefined, error: fresh ? state.error : undefined, refresh };
}

/** Hash routes: #/<workspace>/<view>/<id?> */
export function useRoute(defaultWorkspace: string) {
  const parse = useCallback(() => {
    const [workspace, view, id] = window.location.hash.replace(/^#\/?/, "").split("/");
    return { workspace: workspace || defaultWorkspace, view: view || "overview", id: id ? decodeURIComponent(id) : undefined };
  }, [defaultWorkspace]);
  const [route, setRoute] = useState({ workspace: defaultWorkspace, view: "overview", id: undefined as string | undefined });
  useEffect(() => {
    const update = () => setRoute(parse());
    update();
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, [parse]);
  return route;
}

export function href(workspace: string, view: string, id?: string | number) {
  return `#/${workspace}/${view}${id === undefined ? "" : "/" + encodeURIComponent(String(id))}`;
}

/** Tween a number toward its target so counters roll instead of jumping. */
export function useRolling(target: number, duration = 700) {
  const [value, setValue] = useState(target);
  const [reduced] = useState(() => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const from = useRef(target);
  useEffect(() => {
    if (reduced) return;
    const start = performance.now();
    const origin = from.current;
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 4);
      const next = Math.round(origin + (target - origin) * eased);
      setValue(next);
      if (t < 1) frame = requestAnimationFrame(step);
      else from.current = target;
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); from.current = target; };
  }, [target, duration, reduced]);
  return reduced ? target : value;
}

export function useNow(interval = 5000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), interval); return () => window.clearInterval(timer); }, [interval]);
  return now;
}

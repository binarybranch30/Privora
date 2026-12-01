"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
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

/**
 * Hash routes: #/<workspace>/<view>/<id?>. Changing section or workspace runs as a View Transition
 * (when available and motion is on), sliding the page along the direction travelled in `order`.
 */
export function useRoute(defaultWorkspace: string, order: string[] = []) {
  const parse = useCallback(() => {
    const [workspace, view, id] = window.location.hash.replace(/^#\/?/, "").split("/");
    return { workspace: workspace || defaultWorkspace, view: view || "overview", id: id ? decodeURIComponent(id) : undefined };
  }, [defaultWorkspace]);
  const [route, setRoute] = useState({ workspace: defaultWorkspace, view: "overview", id: undefined as string | undefined });
  const current = useRef(route);
  useEffect(() => { current.current = route; }, [route]);
  const sequence = useRef(order);
  useEffect(() => { sequence.current = order; });
  useEffect(() => {
    const update = () => {
      const next = parse();
      const before = current.current;
      const root = document.documentElement;
      const moved = next.view !== before.view || next.workspace !== before.workspace;
      if (!moved || root.dataset.motion === "calm" || typeof document.startViewTransition !== "function") { setRoute(next); return; }
      const ranks = sequence.current;
      root.dataset.navDir = next.workspace !== before.workspace ? "side" : ranks.indexOf(next.view) < ranks.indexOf(before.view) ? "up" : "down";
      root.dataset.vt = "nav";
      current.current = next;
      const transition = document.startViewTransition(() => flushSync(() => setRoute(next)));
      // A transition skipped by a quicker click rejects these; the route has still changed.
      transition.ready.catch(() => undefined);
      transition.updateCallbackDone.catch(() => undefined);
      transition.finished.catch(() => undefined).finally(() => { if (root.dataset.vt === "nav") delete root.dataset.vt; });
    };
    const initial = () => setRoute(parse());
    initial();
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

/** Modal behaviour for drawers and the palette: Escape closes, Tab stays inside, focus returns afterwards. */
export function useDialog<T extends HTMLElement>(close: () => void) {
  const ref = useRef<T>(null);
  const onClose = useRef(close);
  useEffect(() => { onClose.current = close; });
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const node = ref.current;
    if (node && !node.contains(document.activeElement)) {
      const first = node.querySelector<HTMLElement>("input, textarea, select, button, [href], [tabindex]:not([tabindex='-1'])");
      (first ?? node).focus();
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.stopPropagation(); onClose.current(); return; }
      if (event.key !== "Tab" || !ref.current) return;
      const items = [...ref.current.querySelectorAll<HTMLElement>("input, textarea, select, button, [href], [tabindex]:not([tabindex='-1'])")]
        .filter(item => !item.hasAttribute("disabled") && item.offsetParent !== null);
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, []);
  return ref;
}

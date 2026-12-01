"use client";

// Light (paper) or dark (obsidian). Follows the system until the viewer chooses; the choice
// is a per-browser convenience. The inline script in app/layout.tsx applies it before paint.

import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark";
const KEY = "privora-theme";
const listeners = new Set<() => void>();

function stored(): Theme | null {
  try { const value = window.localStorage.getItem(KEY); return value === "light" || value === "dark" ? value : null; } catch { return null; }
}

function read(): Theme {
  return stored() ?? (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}

function apply(theme = read()) {
  document.documentElement.dataset.theme = theme;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const onMedia = () => { if (!stored()) { apply(); listener(); } };
  media.addEventListener("change", onMedia);
  return () => { listeners.delete(listener); media.removeEventListener("change", onMedia); };
}

/**
 * Switch theme. With motion on and View Transitions available, the new theme spreads
 * in a circle from `origin` (the toggle); otherwise colours cross-fade.
 */
export function setTheme(theme: Theme, origin?: { x: number; y: number }) {
  try { window.localStorage.setItem(KEY, theme); } catch { /* storage may be blocked */ }
  const root = document.documentElement;
  const calm = root.dataset.motion === "calm";
  const change = () => { apply(theme); listeners.forEach(listener => listener()); };
  if (calm || typeof document.startViewTransition !== "function") {
    root.classList.add("theme-fade");
    change();
    window.setTimeout(() => root.classList.remove("theme-fade"), 500);
    return;
  }
  const x = origin?.x ?? window.innerWidth / 2;
  const y = origin?.y ?? 0;
  const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
  root.dataset.vt = "theme";
  const transition = document.startViewTransition(change);
  transition.ready.then(() => {
    root.animate({ clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
      { duration: 650, easing: "cubic-bezier(.22, 1, .36, 1)", pseudoElement: "::view-transition-new(root)" });
  }).catch(() => { /* skipped transitions still apply the theme */ });
  transition.updateCallbackDone.catch(() => undefined);
  transition.finished.catch(() => undefined).finally(() => { delete root.dataset.vt; });
}

export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, read, () => "light");
}

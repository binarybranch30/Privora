"use client";

// Motion preference: "full" (default) or "calm". Calm follows the system's reduced-motion
// setting unless the viewer chose otherwise; the choice is a per-browser convenience.

import { useSyncExternalStore } from "react";

const KEY = "privora-motion";
const listeners = new Set<() => void>();

function stored(): "full" | "calm" | null {
  try { const value = window.localStorage.getItem(KEY); return value === "full" || value === "calm" ? value : null; } catch { return null; }
}

function read(): boolean {
  const choice = stored();
  if (choice) return choice === "calm";
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function apply() {
  document.documentElement.dataset.motion = read() ? "calm" : "full";
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const media = window.matchMedia("(prefers-reduced-motion: reduce)");
  const onMedia = () => { apply(); listener(); };
  media.addEventListener("change", onMedia);
  apply();
  return () => { listeners.delete(listener); media.removeEventListener("change", onMedia); };
}

export function setCalm(calm: boolean) {
  try { window.localStorage.setItem(KEY, calm ? "calm" : "full"); } catch { /* storage may be blocked */ }
  apply();
  listeners.forEach(listener => listener());
}

/** True when motion should be kept to a minimum. */
export function useCalm() {
  return useSyncExternalStore(subscribe, read, () => false);
}

function systemReduced() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function subscribeSystem(listener: () => void) {
  const media = window.matchMedia("(prefers-reduced-motion: reduce)");
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}

/** True when the system asks for reduced motion, even if the viewer chose full motion here. */
export function useSystemReduced() {
  return useSyncExternalStore(subscribeSystem, systemReduced, () => false);
}

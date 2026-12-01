"use client";

// One poller per workspace for the persisted task-event stream (/api/events).
// Every animation, toast and live chart subscribes here, so the UI only ever
// moves when the backend has recorded something. Nothing here runs on a fake timer.

import { useEffect, useRef } from "react";
import { api } from "./api";
import type { StreamEvent } from "./workspace";

type Listener = (events: StreamEvent[], history: boolean) => void;
type Stream = { listeners: Set<Listener>; timer: number; cursor: number | null; busy: boolean; history: StreamEvent[] };

const streams = new Map<string, Stream>();

function open(workspace: string): Stream {
  const stream: Stream = { listeners: new Set(), timer: 0, cursor: null, busy: false, history: [] };
  const poll = async () => {
    if (stream.busy || document.visibilityState !== "visible") return;
    stream.busy = true;
    try {
      const page = await api<{ events: StreamEvent[]; cursor: number }>(workspace, `events?after=${stream.cursor ?? 0}&limit=200`);
      // The first page is recent history: it seeds charts but never animates as live traffic.
      const first = stream.cursor === null;
      stream.cursor = page.cursor;
      if (page.events.length) {
        stream.history = [...stream.history, ...page.events].slice(-400);
        stream.listeners.forEach(listener => listener(page.events, first));
      }
    } catch {
      // The shell reports connection problems.
    } finally { stream.busy = false; }
  };
  stream.timer = window.setInterval(() => void poll(), 1000);
  void poll();
  return stream;
}

export function subscribeEvents(workspace: string, listener: Listener) {
  let stream = streams.get(workspace);
  if (!stream) { stream = open(workspace); streams.set(workspace, stream); }
  else if (stream.history.length) listener(stream.history, true);
  stream.listeners.add(listener);
  const owned = stream;
  return () => {
    owned.listeners.delete(listener);
    if (!owned.listeners.size) { window.clearInterval(owned.timer); streams.delete(workspace); }
  };
}

/** Subscribe to the workspace's event stream. The callback may change between renders. */
export function useEvents(workspace: string, listener: Listener) {
  const latest = useRef(listener);
  useEffect(() => { latest.current = listener; });
  useEffect(() => subscribeEvents(workspace, (events, history) => latest.current(events, history)), [workspace]);
}

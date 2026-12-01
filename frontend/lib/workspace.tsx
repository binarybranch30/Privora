"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, type ReactNode } from "react";
import { api, ApiError, LOCAL_SESSION, openLocalSession, WORKSPACES, type Overview, type WorkspaceInfo } from "./api";
import { usePoll } from "./hooks";

/** One persisted task event, as /api/events reports it. */
export type StreamEvent = { id: number; at: string; status: string; decision: string | null; reason: string | null;
  task_id: string; actor_id: string; provider_id: string; classification: string; resource_id: string; policy_change_id: number | null };

type Listener = (events: StreamEvent[]) => void;

type WorkspaceValue = {
  workspace: string;
  label: string;
  base: string;
  overview?: Overview;
  info?: WorkspaceInfo;
  error?: Error;
  auth: "ok" | "needed" | "unknown";
  refresh: () => void;
  /** Subscribe to task events as they are persisted (not history). Returns an unsubscribe function. */
  onEvents: (listener: Listener) => () => void;
};

const Context = createContext<WorkspaceValue | null>(null);

async function load<T>(workspace: string, path: string, signal: AbortSignal) {
  try {
    return await api<T>(workspace, path, { signal });
  } catch (failure) {
    // The loopback presentation shortcut signs in automatically on 127.0.0.1 rehearsals.
    if (failure instanceof ApiError && failure.status === 401 && LOCAL_SESSION && await openLocalSession(workspace)) {
      return await api<T>(workspace, path, { signal });
    }
    throw failure;
  }
}

export function WorkspaceProvider({ workspace, children }: { workspace: string; children: ReactNode }) {
  const overview = usePoll(signal => load<Overview>(workspace, "overview", signal), 3000, workspace);
  const info = usePoll(signal => load<WorkspaceInfo>(workspace, "workspace", signal), 15000, workspace, Boolean(overview.data));
  const auth = overview.data ? "ok" : overview.error instanceof ApiError && overview.error.status === 401 ? "needed" : "unknown";
  const listeners = useRef(new Set<Listener>());

  // Follow the event log with a cursor. The first page is history and is skipped, so only
  // decisions made while the page is open are announced.
  useEffect(() => {
    if (auth !== "ok") return;
    let alive = true, after = 0, primed = false;
    const tick = async () => {
      if (!alive || document.visibilityState !== "visible") return;
      try {
        const page = await api<{ events: StreamEvent[]; cursor: number }>(workspace, `events?after=${after}&limit=300`);
        if (!alive) return;
        after = Math.max(after, page.cursor);
        if (primed && page.events.length) listeners.current.forEach(listener => listener(page.events));
        primed = true;
      } catch { /* the overview poll reports connection problems */ }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), 1200);
    return () => { alive = false; window.clearInterval(timer); };
  }, [workspace, auth]);

  const onEvents = useCallback((listener: Listener) => {
    listeners.current.add(listener);
    return () => { listeners.current.delete(listener); };
  }, []);

  const value = useMemo<WorkspaceValue>(() => ({
    workspace, base: `/${workspace}`,
    label: WORKSPACES.find(item => item.id === workspace)?.label ?? workspace,
    overview: overview.data, info: info.data, error: overview.error, auth,
    refresh: () => { void overview.refresh(); void info.refresh(); },
    onEvents,
  }), [workspace, overview, info, auth, onEvents]);

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useWorkspace() {
  const value = useContext(Context);
  if (!value) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return value;
}

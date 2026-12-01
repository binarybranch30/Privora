"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, LOCAL_SESSION, openLocalSession, WORKSPACES, type Overview, type StreamEvent } from "./api";
import { usePoll } from "./hooks";

export type SecurityState = "protected" | "monitoring" | "attention" | "critical";

export const STATE_LABEL: Record<SecurityState, string> = {
  protected: "Protected", monitoring: "Monitoring", attention: "Attention required", critical: "Critical",
};

/** One word for the workspace, derived only from persisted state the backend reports. */
export function securityState(overview: Overview | undefined): SecurityState {
  if (!overview) return "monitoring";
  const blind = overview.providers.some(p => p.fetch_status !== "OK" && p.fetch_status !== "PENDING" && (p.processors?.length ?? 0) > 0);
  if ((overview.counts_24h.BLOCKED ?? 0) > 0 || (blind && overview.waiting > 0)) return "critical";
  const needsReview = overview.providers.some(p => p.status !== "APPROVED" && (p.processors?.length ?? 0) > 0);
  if (overview.waiting > 0 || needsReview) return "attention";
  if (!overview.providers.some(p => p.status === "APPROVED")) return "monitoring";
  return "protected";
}

type Listener = (events: StreamEvent[]) => void;

type WorkspaceValue = {
  workspace: string;
  label: string;
  overview?: Overview;
  error?: Error;
  auth: "ok" | "needed" | "unknown";
  refresh: () => void;
  state: SecurityState;
  /** The newest decision events, newest last. */
  events: StreamEvent[];
  /** Subscribe to events as they arrive (used by the 3D scenes to pulse once per real event). */
  onEvents: (listener: Listener) => () => void;
};

const Context = createContext<WorkspaceValue | null>(null);

export function WorkspaceProvider({ workspace, children }: { workspace: string; children: ReactNode }) {
  const overview = usePoll(async signal => {
    try {
      return await api<Overview>(workspace, "overview", { signal });
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401 && LOCAL_SESSION && await openLocalSession(workspace)) {
        return await api<Overview>(workspace, "overview", { signal });
      }
      throw failure;
    }
  }, 2500, workspace);

  const auth = overview.data ? "ok" : overview.error instanceof ApiError && overview.error.status === 401 ? "needed" : "unknown";
  const [events, setEvents] = useState<{ workspace: string; list: StreamEvent[] }>({ workspace, list: [] });
  const listeners = useRef(new Set<Listener>());
  const cursor = useRef<{ workspace: string; after: number; primed: boolean }>({ workspace, after: 0, primed: false });

  useEffect(() => {
    if (auth !== "ok") return;
    cursor.current = { workspace, after: 0, primed: false };
    let alive = true;
    const tick = async () => {
      if (!alive || document.visibilityState !== "visible") return;
      try {
        const state = cursor.current;
        const page = await api<{ events: StreamEvent[]; cursor: number }>(workspace, `events?after=${state.after}&limit=200`);
        if (!alive || cursor.current.workspace !== workspace) return;
        const batch = page.events;
        state.after = Math.max(state.after, page.cursor);
        if (batch.length) {
          setEvents(previous => ({ workspace, list: [...(previous.workspace === workspace ? previous.list : []), ...batch].slice(-80) }));
          // The first load is history; only events that happen while the page is open pulse the scenes.
          if (state.primed) listeners.current.forEach(listener => listener(batch));
        }
        state.primed = true;
      } catch {
        // The overview poll reports connection problems; a missed tick is retried.
      }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), 1500);
    return () => { alive = false; window.clearInterval(timer); };
  }, [workspace, auth]);

  const onEvents = useCallback((listener: Listener) => {
    listeners.current.add(listener);
    return () => { listeners.current.delete(listener); };
  }, []);

  const value = useMemo<WorkspaceValue>(() => ({
    workspace,
    label: WORKSPACES.find(item => item.id === workspace)?.label ?? workspace,
    overview: overview.data, error: overview.error, auth, refresh: () => void overview.refresh(),
    state: securityState(overview.data),
    events: events.workspace === workspace ? events.list : [],
    onEvents,
  }), [workspace, overview, auth, events, onEvents]);

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useWorkspace() {
  const value = useContext(Context);
  if (!value) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return value;
}

/** Path helper for app routes: /<workspace>/<section>?id=... */
export function path(workspace: string, section = "", id?: string | number) {
  const base = `/${workspace}${section ? `/${section}` : ""}`;
  return id === undefined ? base : `${base}?id=${encodeURIComponent(String(id))}`;
}

"use client";

import { CircleCheck, OctagonX, PauseCircle, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Overview, StreamEvent } from "@/lib/api";
import { useEvents } from "@/lib/events";
import { reason, stance } from "@/lib/format";
import { href } from "@/lib/hooks";

// Live notices, raised only by persisted task events and observed policy changes.

type Toast = { id: string; key: string; kind: "hold" | "allow" | "block"; title: string; body: string; count: number; stamp: number; leaving?: boolean; open: () => void };

const LIFE = 6500;

export function Toaster({ workspace, overview, openTask }: { workspace: string; overview: Overview; openTask: (id: string) => void }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const names = useRef({ providers: {} as Record<string, string>, actors: {} as Record<string, string> });
  useEffect(() => {
    names.current = {
      providers: Object.fromEntries(overview.providers.map(item => [item.id, item.name])),
      actors: Object.fromEntries(overview.actors.map(item => [item.id, item.name.split(" ")[0]])),
    };
  }, [overview.providers, overview.actors]);

  const dismiss = useCallback((id: string) => {
    setToasts(list => list.map(item => item.id === id ? { ...item, leaving: true } : item));
    window.setTimeout(() => setToasts(list => list.filter(item => item.id !== id)), 400);
  }, []);

  useEvents(workspace, (events: StreamEvent[], history) => {
    if (history) return;
    const groups = new Map<string, StreamEvent[]>();
    for (const event of events) {
      if (!["WAITING_POLICY", "BLOCKED", "RESUMED"].includes(event.status)) continue;
      const key = `${event.status}:${event.provider_id}`;
      groups.set(key, [...(groups.get(key) ?? []), event]);
    }
    if (!groups.size) return;
    const stamp = Date.now();
    setToasts(list => {
      let next = [...list];
      for (const [key, items] of groups) {
        const first = items[0];
        const provider = names.current.providers[first.provider_id] ?? first.provider_id;
        const actor = names.current.actors[first.actor_id] ?? "Someone";
        const kind = first.status === "RESUMED" ? "allow" : first.status === "BLOCKED" ? "block" : "hold";
        const existing = next.find(item => item.key === key && !item.leaving);
        const count = (existing?.count ?? 0) + items.length;
        const title = kind === "allow" ? `${count} ${count === 1 ? "request" : "requests"} released to ${provider}`
          : kind === "block" ? `${count === 1 ? `${actor}’s request` : `${count} requests`} stopped at the gate`
            : `${count === 1 ? `${actor}’s ${first.classification === "CONFIDENTIAL" ? "confidential " : ""}document` : `${count} documents`} held for ${provider}`;
        const body = kind === "allow" ? "The terms meet the rule again. Held work continues." : reason(first.reason) || "Waiting for acceptable terms";
        const open = count === 1 ? () => openTask(first.task_id) : () => { window.location.hash = href(workspace, kind === "hold" ? "review" : "activity"); };
        const toast: Toast = { id: existing?.id ?? `${key}:${stamp}`, key, kind, title, body, count, stamp, open };
        next = existing ? next.map(item => item === existing ? toast : item) : [...next, toast];
      }
      return next.slice(-4);
    });
  });

  // Each toast leaves on its own after a while; a new event on the same key renews it.
  useEffect(() => {
    const timers = toasts.filter(item => !item.leaving).map(item =>
      window.setTimeout(() => dismiss(item.id), Math.max(0, item.stamp + LIFE - Date.now())));
    return () => timers.forEach(timer => window.clearTimeout(timer));
  }, [toasts, dismiss]);

  return <div className="toasts" aria-live="polite">
    {toasts.map(toast => {
      const Icon = toast.kind === "allow" ? CircleCheck : toast.kind === "block" ? OctagonX : PauseCircle;
      return <div key={toast.id} className={`toast ${toast.kind}${toast.leaving ? " leaving" : ""}`} role="status"
        onClick={() => { toast.open(); dismiss(toast.id); }}>
        <span className="ico"><Icon size={17} aria-hidden="true" /></span>
        <div><strong>{toast.title}</strong><span>{toast.body}</span></div>
        <span key={toast.stamp} className="life" style={{ animationDuration: `${LIFE}ms` }} />
      </div>;
    })}
  </div>;
}

/** A banner across the top the moment Privora observes a policy change that matters. */
export function ChangeBanner({ workspace, overview }: { workspace: string; overview: Overview }) {
  const seen = useRef<{ workspace: string; id: number | null } | null>(null);
  const [banner, setBanner] = useState<{ id: number; title: string; body: string; leaving?: boolean }>();
  const change = overview.latest_change;

  useEffect(() => {
    const id = change?.id ?? null;
    const before = seen.current;
    seen.current = { workspace, id };
    if (!change || !before || before.workspace !== workspace || before.id === id || change.relevance === "UNRELATED") return;
    const main = change.dimensions[0];
    const title = main ? `${change.service} ${stance(main.dimension, main.after.value, main.after.status)}` : `${change.service} changed its terms`;
    const body = change.enforcement === "APPROVED" ? reason(change.reason) : `${reason(change.reason)}. Confidential work to ${change.service} is held; everything else keeps running.`;
    const show = window.setTimeout(() => setBanner({ id: change.id, title, body }), 0);
    if (change.enforcement !== "APPROVED") window.dispatchEvent(new CustomEvent("privora:alarm", { detail: change.service_id }));
    return () => window.clearTimeout(show);
  }, [change, workspace]);

  useEffect(() => {
    if (!banner || banner.leaving) return;
    const leave = window.setTimeout(() => setBanner(current => current && { ...current, leaving: true }), 9000);
    return () => window.clearTimeout(leave);
  }, [banner]);
  useEffect(() => {
    if (!banner?.leaving) return;
    const gone = window.setTimeout(() => setBanner(undefined), 450);
    return () => window.clearTimeout(gone);
  }, [banner]);

  if (!banner) return null;
  return <div className={"banner" + (banner.leaving ? " leaving" : "")} role="alert"
    onClick={() => { window.location.hash = href(workspace, "changes", banner.id); setBanner({ ...banner, leaving: true }); }}>
    <TriangleAlert size={22} className="ico" aria-hidden="true" />
    <div style={{ display: "grid", gap: 2, minWidth: 0 }}><strong>{banner.title}</strong><span>{banner.body}</span></div>
    <span className="kbd" style={{ marginLeft: "auto" }}>View</span>
  </div>;
}

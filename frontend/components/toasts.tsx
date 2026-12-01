"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { plural } from "@/lib/format";
import { verdict, type Tone } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";

type Toast = { id: string; tone: Tone; title: string; body: string; href?: string; action?: string };

const EDGE: Record<Tone, string> = { ok: "border-l-ok", warn: "border-l-warn", bad: "border-l-bad", neutral: "border-l-line-strong", info: "border-l-accent" };

/** Announces what just happened in the workspace: a service published new terms, or held work was released. */
export function Toasts() {
  const { overview, base, workspace } = useWorkspace();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const change = overview?.latest_change;
  const waiting = overview?.waiting;
  const [seen, setSeen] = useState<{ workspace: string; change?: number; waiting?: number }>({ workspace });

  // Compare with what was last seen, during render, so nothing is announced on first load or on switching workspace.
  if (overview && (seen.workspace !== workspace || seen.change !== change?.id || seen.waiting !== waiting)) {
    const primed = seen.workspace === workspace && seen.waiting !== undefined;
    if (primed && change && change.id !== seen.change) {
      const v = verdict(change);
      setToasts(list => [...list.slice(-2), { id: `c${change.id}`, tone: v.tone, title: `${change.service} published version ${change.version}`,
        body: `${v.label}. ${v.sentence}`, href: `${base}/changes/${change.id}`, action: "See what changed" }]);
    }
    if (primed && (seen.waiting ?? 0) > 0 && waiting === 0) {
      setToasts(list => [...list.slice(-2), { id: `r${Date.now()}`, tone: "ok", title: "Held work released",
        body: `${plural(seen.waiting ?? 0, "held request")} resumed and went on to the service.`, href: `${base}/requests?status=DELIVERED`, action: "View" }]);
    }
    setSeen({ workspace, change: change?.id, waiting });
  }

  useEffect(() => {
    if (!toasts.length) return;
    const timer = window.setTimeout(() => setToasts(list => list.slice(1)), 12000);
    return () => window.clearTimeout(timer);
  }, [toasts]);

  return <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-[min(380px,calc(100%-32px))] flex-col gap-2" aria-live="polite">
    {toasts.map(toast => <div key={toast.id} className={`toast card pointer-events-auto border-l-4 p-3 ${EDGE[toast.tone]}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0"><div className="font-medium">{toast.title}</div><p className="mt-0.5 text-[13px] text-muted">{toast.body}</p>
          {toast.href && <Link href={toast.href} className="link mt-1 inline-block text-[13px]" onClick={() => setToasts(list => list.filter(t => t.id !== toast.id))}>{toast.action} →</Link>}</div>
        <button type="button" className="text-faint hover:text-fg" aria-label="Dismiss" onClick={() => setToasts(list => list.filter(t => t.id !== toast.id))}><X size={14} /></button>
      </div>
    </div>)}
  </div>;
}

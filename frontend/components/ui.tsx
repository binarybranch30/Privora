"use client";

import { Check, CircleDashed, Minus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Task, TraceStep } from "@/lib/api";
import { initials, STATUS_LABEL, tone } from "@/lib/format";
import { useRolling } from "@/lib/hooks";

export function Pill({ status, label }: { status: string | null | undefined; label?: string }) {
  return <span className={"pill " + tone(status)}>{label ?? STATUS_LABEL[status ?? ""] ?? status ?? "—"}</span>;
}

export function Classification({ value }: { value: string }) {
  return <span className={"tag " + (value === "CONFIDENTIAL" ? "confidential" : "public")}>{value === "CONFIDENTIAL" ? "Confidential" : "Public"}</span>;
}

export function Rolling({ value }: { value: number }) {
  return <span className="num">{useRolling(value)}</span>;
}

export function Avatar({ name }: { name: string }) {
  return <span className="avatar" aria-hidden="true">{initials(name)}</span>;
}

/** Props that make a table row or card open something by mouse or keyboard. */
export function openable(open: () => void) {
  return {
    tabIndex: 0, role: "link" as const, onClick: open,
    onKeyDown: (event: React.KeyboardEvent) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); } },
  };
}

/** A big glowing figure that bumps whenever its value goes up. */
export function Kpi({ label, value, sub, kind, alert, quiet }: { label: string; value: number; sub?: React.ReactNode; kind: "allow" | "hold" | "block" | "neutral"; alert?: boolean; quiet?: boolean }) {
  const [bump, setBump] = useState(0);
  const last = useRef(value);
  useEffect(() => {
    if (value <= last.current) { last.current = value; return; }
    last.current = value;
    const on = window.setTimeout(() => setBump(count => count + 1), 0);
    return () => window.clearTimeout(on);
  }, [value]);
  const color = quiet ? "var(--ink-3)" : kind === "neutral" ? "var(--brand)" : `var(--${kind})`;
  return <div className={`kpi panel spot ${kind}${quiet ? " quiet" : ""}${alert ? " alert" : ""}${bump ? (bump % 2 ? " bump" : " bump2") : ""}`}>
    <span className="label"><i style={{ background: color, color }} />{label}</span>
    <span className="value"><Rolling value={value} /></span>
    {sub && <span className="sub">{sub}</span>}
  </div>;
}

const STEP_ICON = { allow: Check, hold: CircleDashed, block: X, neutral: Minus };

export function Trace({ steps, animate = true }: { steps: TraceStep[]; animate?: boolean }) {
  return <ol className="trace" aria-label="Decision trace">
    {steps.map((step, index) => {
      const kind = step.result === "PASS" ? "allow" : step.result === "FAIL" ? "block" : step.result === "INFO" ? "neutral" : "hold";
      const Icon = STEP_ICON[kind];
      return <li className="step" key={step.check + index} style={{ animationDelay: animate ? `${index * 140}ms` : "0ms" }}>
        <span className={"step-dot " + kind}><Icon size={13} strokeWidth={2.5} aria-hidden="true" /></span>
        <div>
          <div>{step.label}</div>
          {step.expected && <small>Rule: {step.expected}</small>}
          {step.quotes.length > 0 && <blockquote>“{step.quotes[0]}”</blockquote>}
        </div>
        <div className="muted" style={{ textAlign: "right", maxWidth: 220 }}>{step.observed}
          {step.result === "OVERRIDDEN" && <small>reviewer attested</small>}</div>
      </li>;
    })}
  </ol>;
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children}</div>;
}

/** A terminal-style frame for live decision tables. */
export function Terminal({ path, prompt, children }: { path: React.ReactNode; prompt: string; children: React.ReactNode }) {
  return <div className="panel terminal">
    <div className="term-bar">
      <span className="dots" aria-hidden="true"><i /><i /><i /></span>
      <span className="path">{path}</span>
      <span className="live"><span className="live-dot" aria-hidden="true" />live</span>
    </div>
    <div className="table-wrap">{children}</div>
    <div className="term-prompt" aria-hidden="true"><span className="ps">$</span>{prompt}<span className="cursor" /></div>
  </div>;
}

const AFTER_LIMIT = { escalate: "then escalates to a person", cancel: "then stops", redact: "then a redacted copy is sent" } as const;

/** How long held work has waited against its workflow's hold limit: one line of text and a thin bar. */
export function HoldMeter({ hold, now }: { hold: Task["hold"]; now: number }) {
  if (!hold?.since) return null;
  const waited = Math.max(0, Math.floor((now - new Date(hold.since).getTime()) / 60_000));
  const limit = hold.limit_minutes;
  if (!limit) return <span className="hold-meter" data-testid="hold-meter"><span>Waiting {waited}&nbsp;min · no hold limit</span></span>;
  const overdue = hold.overdue || waited >= limit;
  const then = hold.action ? `, ${AFTER_LIMIT[hold.action]}` : "";
  return <span className={"hold-meter" + (overdue ? " overdue" : "")} data-testid="hold-meter">
    <span>{overdue ? `Passed its ${limit}\u00a0min limit` : `Waiting ${waited} of ${limit}\u00a0min${then}`}</span>
    <span className="hold-bar" aria-hidden="true"><i style={{ width: `${Math.min(100, (waited / limit) * 100)}%` }} /></span>
  </span>;
}

/** The service a task went to; when it was moved to a pre-approved backup, where it came from too. */
export function ServiceRoute({ task }: { task: Pick<Task, "provider" | "rerouted_from"> }) {
  if (!task.rerouted_from) return <>{task.provider.name}</>;
  return <span className="route">
    <span>{task.rerouted_from.name} <span aria-hidden="true">→</span><span className="sr-only">moved to</span> {task.provider.name}</span>
    <span className="tag moved">moved to backup</span>
  </span>;
}

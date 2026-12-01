"use client";

import { Check, CircleDashed, Minus, X } from "lucide-react";
import type { TraceStep } from "@/lib/api";
import { STATUS_LABEL, tone } from "@/lib/format";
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
  return <span className="avatar" aria-hidden="true">{name.split(/\s+/).map(part => part[0]).join("").slice(0, 2).toUpperCase()}</span>;
}

const STEP_ICON = { allow: Check, hold: CircleDashed, block: X, neutral: Minus };

export function Trace({ steps, animate = true }: { steps: TraceStep[]; animate?: boolean }) {
  return <ol className="trace" aria-label="Decision trace">
    {steps.map((step, index) => {
      const kind = step.result === "PASS" ? "allow" : step.result === "FAIL" ? "block" : step.result === "INFO" ? "neutral" : "hold";
      const Icon = STEP_ICON[kind];
      return <li className="step" key={step.check + index} style={{ animationDelay: animate ? `${index * 110}ms` : "0ms" }}>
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

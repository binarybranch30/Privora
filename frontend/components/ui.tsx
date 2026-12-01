"use client";

import { AlertTriangle, Check, CircleSlash, HelpCircle, Info, ShieldCheck, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";
import type { TraceStep } from "@/lib/api";
import { ago, dateTime, reason, STATUS_LABEL } from "@/lib/format";
import { useNow } from "@/lib/hooks";
import type { Tone } from "@/lib/state";
import { TypeText } from "./type-text";

const TONE_CLASS: Record<Tone, string> = {
  ok: "bg-ok-soft text-ok", warn: "bg-warn-soft text-warn", bad: "bg-bad-soft text-bad",
  neutral: "bg-subtle text-muted", info: "bg-accent-soft text-accent",
};

export function Badge({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-px text-xs font-medium ${TONE_CLASS[tone]}`}>{children}</span>;
}

export function Dot({ tone }: { tone: Tone }) {
  const color = { ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", neutral: "bg-faint", info: "bg-accent" }[tone];
  return <span aria-hidden className={`inline-block size-2 shrink-0 rounded-full ${color}`} />;
}

export function taskTone(status: string): Tone {
  if (status === "DELIVERED") return "ok";
  if (status === "WAITING_POLICY") return "warn";
  if (["BLOCKED", "FAILED", "EXPIRED", "INTERRUPTED"].includes(status)) return "bad";
  if (status === "QUEUED" || status === "RUNNING") return "info";
  return "neutral";
}

export function TaskStatus({ status }: { status: string }) {
  return <Badge tone={taskTone(status)}>{STATUS_LABEL[status] ?? status}</Badge>;
}

export function Classification({ value }: { value: string }) {
  return value === "CONFIDENTIAL"
    ? <span className="text-[11px] font-medium tracking-wide text-warn">CONFIDENTIAL</span>
    : <span className="text-[11px] font-medium tracking-wide text-faint">PUBLIC</span>;
}

export function PageHeader({ title, description, actions, back }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; back?: { href: string; label: string } }) {
  return <header className="mb-6">
    {back && <Link href={back.href} className="mb-2 inline-block text-xs text-muted hover:text-fg">← {back.label}</Link>}
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl">{typeof title === "string" ? <TypeText key={title} text={title} /> : title}</h1>
        {description && <p className="mt-1 max-w-3xl text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  </header>;
}

export function Section({ title, description, actions, children, flush }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean }) {
  return <section className="card mb-5 overflow-hidden">
    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
      <div className="min-w-0"><h2 className="text-[15px]">{title}</h2>{description && <p className="mt-0.5 text-[13px] text-muted">{description}</p>}</div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
    <div className={flush ? "" : "p-4"}>{children}</div>
  </section>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-4 py-8 text-center text-muted">{children}</div>;
}

export function ErrorText({ message }: { message?: string }) {
  return message ? <p role="alert" className="mt-2 flex items-start gap-1.5 text-[13px] text-bad"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{message}</p> : null;
}

export function Loading() {
  return <div className="py-16 text-center text-muted" aria-busy="true">Loading…</div>;
}

/** Relative time with the exact time on hover. */
export function When({ at }: { at: string | null | undefined }) {
  const now = useNow(10000);
  if (!at) return <span className="text-faint">—</span>;
  return <time dateTime={at} title={dateTime(at)} className="whitespace-nowrap">{ago(at, now)}</time>;
}

/** A table row that navigates when clicked, while keeping real links inside it working. */
export function RowLink({ href, children }: { href: string; children: ReactNode }) {
  const router = useRouter();
  return <tr data-href={href} onClick={event => { if (!(event.target as HTMLElement).closest("a,button,input")) router.push(href); }}>{children}</tr>;
}

export function Stat({ label, value, tone, hint }: { label: string; value: ReactNode; tone?: Tone; hint?: string }) {
  const color = tone ? { ok: "text-ok", warn: "text-warn", bad: "text-bad", neutral: "text-fg", info: "text-accent" }[tone] : "text-fg";
  return <div className="card px-4 py-3" title={hint}>
    <div className="text-xs text-muted">{label}</div>
    <div className={`mt-0.5 text-2xl font-semibold tabular-nums ${color}`}>{value}</div>
  </div>;
}

/** A modal built on the native dialog element. */
export function Dialog({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return <dialog ref={ref} onClose={onClose} onClick={event => { if (event.target === ref.current) onClose(); }}
    className={`m-auto w-[calc(100%-32px)] ${wide ? "max-w-3xl" : "max-w-lg"} rounded-xl border border-line bg-panel p-0 text-fg backdrop:bg-black/40`}>
    <div className="flex items-center justify-between border-b border-line px-5 py-3">
      <h2 className="text-base">{title}</h2>
      <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close"><X size={14} /></button>
    </div>
    <div className="max-h-[75vh] overflow-y-auto px-5 py-4">{open && children}</div>
  </dialog>;
}

const MARK = { PASS: Check, FAIL: CircleSlash, AMBIGUOUS: HelpCircle, MISSING: HelpCircle, OVERRIDDEN: ShieldCheck, INFO: Info };
const MARK_TONE: Record<string, string> = { PASS: "text-ok", FAIL: "text-bad", AMBIGUOUS: "text-warn", MISSING: "text-warn", OVERRIDDEN: "text-accent", INFO: "text-faint" };
const RESULT_WORD: Record<string, string> = { PASS: "Pass", FAIL: "Fails", AMBIGUOUS: "Unclear", MISSING: "Not stated", OVERRIDDEN: "Reviewer approved", INFO: "" };

/** Every check the engine made for one decision, in order, with the sentences it relied on. */
export function Trace({ steps }: { steps: TraceStep[] }) {
  return <ol className="divide-y divide-line">
    {steps.map((step, index) => {
      const Icon = MARK[step.result] ?? Info;
      return <li key={`${step.check}-${index}`} className="flex gap-3 py-2.5">
        <Icon size={16} className={`mt-0.5 shrink-0 ${MARK_TONE[step.result]}`} aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="font-medium">{step.label}</span>
            <span className={`text-xs ${MARK_TONE[step.result]}`}>{RESULT_WORD[step.result]}</span>
          </div>
          <div className="text-[13px] text-muted">
            {step.expected && <>Rule: {step.expected}. </>}{step.observed && <>Found: {step.observed}.</>}
          </div>
          {step.quotes.slice(0, 2).map(quote => <blockquote key={quote} className="quote mt-1.5">“{quote}”</blockquote>)}
        </div>
      </li>;
    })}
  </ol>;
}

export function ReasonText({ code }: { code: string | null | undefined }) {
  return code ? <span className="text-muted">{reason(code)}</span> : null;
}

export function Collapsible({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  return <details className="group card mb-5">
    <summary className="cursor-pointer list-none px-4 py-3 font-medium select-none [&::-webkit-details-marker]:hidden">
      <span className="mr-2 inline-block text-faint transition-transform group-open:rotate-90">›</span>{summary}
    </summary>
    <div className="border-t border-line p-4">{children}</div>
  </details>;
}

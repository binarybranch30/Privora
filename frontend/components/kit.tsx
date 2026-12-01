"use client";

import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Check, CircleSlash, Info, ShieldCheck, X } from "lucide-react";
import { useEffect, useId, type ReactNode } from "react";
import type { TraceStep } from "@/lib/api";
import { initials, reason, STATUS_LABEL, tone } from "@/lib/format";
import { DEMO_NOTE } from "@/lib/demo";

export function State({ status, label }: { status: string | null | undefined; label?: string }) {
  const kind = status === "ALLOW" ? "allow" : status === "BLOCK" ? "block" : tone(status);
  return <span className={`state ${kind}`}>{label ?? STATUS_LABEL[status ?? ""] ?? (status ? status.replaceAll("_", " ").toLowerCase().replace(/^\w/, c => c.toUpperCase()) : "Unknown")}</span>;
}

export function Classification({ value }: { value: string }) {
  return <span className={`tag ${value === "CONFIDENTIAL" ? "confidential" : "public"}`}>{value === "CONFIDENTIAL" ? "CONFIDENTIAL" : "PUBLIC"}</span>;
}

export function DemoTag({ label = "DEMO" }: { label?: string }) {
  return <span className="demo-tag" title={DEMO_NOTE}>{label}</span>;
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return <div className="empty">{icon}<strong>{title}</strong>{children && <span style={{ maxWidth: 440 }}>{children}</span>}</div>;
}

export function Skeleton({ height = 16, width = "100%" }: { height?: number; width?: number | string }) {
  return <div className="skeleton" style={{ height, width }} aria-hidden="true" />;
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return <div className="stack" aria-busy="true" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <Skeleton key={i} height={18} width={`${92 - i * 9}%`} />)}</div>;
}

export function Avatar({ name, size = 28 }: { name: string; size?: number }) {
  return <span className="avatar" style={{ width: size, height: size, fontSize: size * 0.38 }} aria-hidden="true">{initials(name)}</span>;
}

/** A monogram tile for a service. Hue is derived from the id so each service keeps its colour. */
export function ServiceMark({ id, name, size = 34 }: { id: string; name: string; size?: number }) {
  const hue = [...id].reduce((total, c) => (total * 31 + c.charCodeAt(0)) % 360, 7);
  return <span className="service-mark" aria-hidden="true" style={{ width: size, height: size, fontSize: size * 0.36,
    background: `linear-gradient(140deg, hsl(${hue} 55% 34%), hsl(${(hue + 40) % 360} 45% 16%))` }}>{initials(name)}</span>;
}

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (value: T) => void; items: { id: T; label: ReactNode }[]; label: string }) {
  const group = useId();
  return <div className="tabs" role="tablist" aria-label={label}>
    {items.map(item => <button key={item.id} role="tab" type="button" aria-selected={item.id === value} onClick={() => onChange(item.id)}>
      {item.id === value && <motion.span layoutId={`tab-${group}`} className="tab-active" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
      {item.label}
    </button>)}
  </div>;
}

export function Drawer({ open, onClose, title, subtitle, children, label }: {
  open: boolean; onClose: () => void; title: ReactNode; subtitle?: ReactNode; children: ReactNode; label: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  return <AnimatePresence>
    {open && <>
      <motion.div className="scrim" onClick={onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
      <motion.aside className="drawer glass" role="dialog" aria-modal="true" aria-label={label}
        initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }} transition={{ type: "spring", stiffness: 380, damping: 36 }}>
        <div className="drawer-head">
          <div className="stack" style={{ gap: 4, minWidth: 0 }}>{typeof title === "string" ? <h2>{title}</h2> : title}{subtitle && <span className="faint" style={{ fontSize: 12.5 }}>{subtitle}</span>}</div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        {children}
      </motion.aside>
    </>}
  </AnimatePresence>;
}

const MARK = { PASS: Check, FAIL: CircleSlash, AMBIGUOUS: AlertTriangle, MISSING: AlertTriangle, OVERRIDDEN: ShieldCheck, INFO: Info };

/** Every step the engine took, in order, with the exact sentences it relied on. */
export function Trace({ steps }: { steps: TraceStep[] }) {
  return <ol className="trace" style={{ listStyle: "none", margin: 0, padding: 0 }}>
    {steps.map((step, index) => {
      const Icon = MARK[step.result] ?? Info;
      return <motion.li key={`${step.check}-${index}`} className="trace-step" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * 0.05, duration: 0.3 }}>
        <span className={`trace-mark ${step.result}`}><Icon size={13} /></span>
        <div style={{ minWidth: 0 }}>
          <div className="between"><strong style={{ fontWeight: 600, fontSize: 13 }}>{step.label}</strong><span className="mono faint">{step.result}</span></div>
          <div className="faint" style={{ fontSize: 12.5, marginTop: 2 }}>
            {step.expected && <>Rule: {step.expected}. </>}{step.observed && <>Found: {step.observed}.</>}
          </div>
          {step.quotes.slice(0, 2).map(quote => <blockquote key={quote} className="quote">“{quote}”</blockquote>)}
        </div>
      </motion.li>;
    })}
  </ol>;
}

export function ReasonLine({ code }: { code: string | null | undefined }) {
  return code ? <span className="faint" style={{ fontSize: 12.5 }}>{reason(code)}</span> : null;
}

export function PageHead({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return <motion.header className="page-head" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}>
    <div><h1>{title}</h1>{children && <p>{children}</p>}</div>
    {actions && <div className="row wrap">{actions}</div>}
  </motion.header>;
}

export function ErrorNotice({ error }: { error?: Error }) {
  return error ? <div className="notice error" role="alert"><AlertTriangle size={16} />{error.message}</div> : null;
}

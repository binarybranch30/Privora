"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";

export type Bucket = { at: string; delivered: number; held: number; blocked: number };
export type Activity = { start: string; minutes: number; buckets: Bucket[];
  changes: { id: number; at: string; service: string; version: number; enforcement: string; relevance: string }[] };

export function useActivity(provider?: string, minutes = 30, enabled = true) {
  const { workspace } = useWorkspace();
  const query = `activity?minutes=${minutes}${provider ? `&provider=${encodeURIComponent(provider)}` : ""}`;
  return usePoll(signal => api<Activity>(workspace, query, { signal }), 5000, `${workspace}:${query}`, enabled);
}

const H = 150, TOP = 16, BOTTOM = 22;

function clock(value: string) {
  return new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Decisions per minute, stacked: delivered, held, blocked. Policy changes are marked where they were observed. */
export function ActivityChart({ data, title = "Requests per minute", description }: { data?: Activity; title?: string; description?: string }) {
  const { base } = useWorkspace();
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  if (!data) return <section className="card mb-5 h-[230px] animate-pulse" aria-busy="true" />;

  const W = 1000, n = data.buckets.length, slot = W / n, barW = Math.max(4, slot * 0.68);
  const max = Math.max(4, ...data.buckets.map(b => b.delivered + b.held + b.blocked));
  const scale = (H - TOP - BOTTOM) / max;
  const start = new Date(data.start).getTime();
  const xAt = (iso: string) => ((new Date(iso).getTime() - start) / 60000) * slot;
  const total = data.buckets.reduce((sum, b) => ({ delivered: sum.delivered + b.delivered, held: sum.held + b.held, blocked: sum.blocked + b.blocked }), { delivered: 0, held: 0, blocked: 0 });
  const hovered = hover !== null ? data.buckets[hover] : null;

  return <section className="card mb-5 overflow-hidden">
    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
      <div><h2 className="text-[15px]">{title}</h2><p className="mt-0.5 text-[13px] text-muted">{description ?? `The last ${data.minutes} minutes. Dashed lines mark when Privora read a changed policy.`}</p></div>
      <div className="flex gap-3 text-xs text-muted tabular-nums">
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm bg-ok" />{total.delivered.toLocaleString()} delivered</span>
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm bg-warn" />{total.held.toLocaleString()} held</span>
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm bg-bad" />{total.blocked.toLocaleString()} blocked</span>
      </div>
    </div>
    <div ref={box} className="relative px-3 pt-2 pb-1" onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} className="block h-[170px] w-full" preserveAspectRatio="none" role="img" aria-label={`${total.delivered} delivered, ${total.held} held, ${total.blocked} blocked in the last ${data.minutes} minutes`}>
        {[0.5, 1].map(f => <line key={f} x1={0} x2={W} y1={H - BOTTOM - (H - TOP - BOTTOM) * f} y2={H - BOTTOM - (H - TOP - BOTTOM) * f} stroke="var(--border)" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />)}
        <line x1={0} x2={W} y1={H - BOTTOM} y2={H - BOTTOM} stroke="var(--border-strong)" vectorEffect="non-scaling-stroke" />
        {data.buckets.map((b, i) => {
          const x = i * slot + (slot - barW) / 2;
          let y = H - BOTTOM;
          const parts = ([["delivered", "var(--ok)"], ["held", "var(--warn)"], ["blocked", "var(--bad)"]] as const).map(([key, color]) => {
            const h = b[key] * scale;
            y -= h;
            return h > 0 ? <rect key={key} className="bar" x={x} y={y} width={barW} height={h} style={{ fill: color, animationDelay: `${i * 12}ms` }} opacity={hover === null || hover === i ? 1 : 0.45} /> : null;
          });
          return <g key={b.at}>
            {parts}
            <rect x={i * slot} y={0} width={slot} height={H} fill="transparent" onMouseEnter={() => setHover(i)} />
          </g>;
        })}
        {data.changes.map(change => {
          const x = xAt(change.at);
          const color = change.enforcement === "APPROVED" ? "var(--ok)" : change.relevance === "AMBIGUOUS" ? "var(--warn)" : "var(--bad)";
          return <line key={change.id} x1={x} x2={x} y1={TOP - 8} y2={H - BOTTOM} stroke={color} strokeWidth={2} strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />;
        })}
      </svg>
      {/* Labels sit outside the stretched SVG so text never distorts. */}
      {stackLabels(data.changes.map(change => ({ change, left: Math.min(100, Math.max(0, (xAt(change.at) / W) * 100)) }))).map(({ change, left, row }) => {
        const color = change.enforcement === "APPROVED" ? "text-ok border-ok" : change.relevance === "AMBIGUOUS" ? "text-warn border-warn" : "text-bad border-bad";
        return <Link key={change.id} href={`${base}/changes/${change.id}`} style={left > 55 ? { right: `calc(${100 - left}% - 6px)`, top: 4 + row * 22 } : { left: `calc(${left}% + 18px)`, top: 4 + row * 22 }}
          className={`absolute rounded-full border bg-panel px-2 py-px text-[11px] font-medium whitespace-nowrap shadow-sm hover:underline ${color}`}>
          {change.service} v{change.version}
        </Link>;
      })}
      <div className="flex justify-between px-0.5 pt-0.5 text-[11px] text-faint tabular-nums">
        {data.buckets.filter((_, i) => i % 5 === 0).map(b => <span key={b.at}>{clock(b.at)}</span>)}<span>now</span>
      </div>
      {hovered && hover !== null && <div className="pointer-events-none absolute top-8 rounded-md border border-line bg-panel px-2.5 py-1.5 text-xs shadow-md"
        style={{ left: `calc(${Math.min(80, (hover / n) * 100)}% + 12px)` }}>
        <div className="mb-0.5 font-medium">{clock(hovered.at)}</div>
        <div className="text-ok">{hovered.delivered} delivered</div><div className="text-warn">{hovered.held} held</div>
        {hovered.blocked > 0 && <div className="text-bad">{hovered.blocked} blocked</div>}
      </div>}
    </div>
  </section>;
}

/** Put marker labels that would overlap on separate rows. */
function stackLabels<T extends { left: number }>(items: T[]) {
  const rows: number[] = [];
  return items.map(item => {
    let row = rows.findIndex(last => item.left - last > 13);
    if (row === -1) row = rows.length;
    rows[row] = item.left;
    return { ...item, row: Math.min(row, 3) };
  });
}

/** A tiny trend line for a stat card. */
export function Sparkline({ values, color }: { values: number[]; color: string }) {
  if (values.length < 2) return null;
  const max = Math.max(1, ...values), W = 100, H = 28;
  const points = values.map((v, i) => `${(i / (values.length - 1)) * W},${H - 2 - (v / max) * (H - 4)}`).join(" ");
  return <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-7 w-24" aria-hidden>
    <polyline points={`0,${H} ${points} ${W},${H}`} style={{ fill: color, opacity: 0.12 }} />
    <polyline points={points} fill="none" style={{ stroke: color }} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
  </svg>;
}

/** Roll a number to its new value so changes are noticed. Instant for reduced motion. */
export function useCountUp(target: number, duration = 600) {
  const [value, setValue] = useState(target);
  const [reduced] = useState(() => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const from = useRef(target);
  useEffect(() => {
    if (reduced || from.current === target) return;
    const origin = from.current, begin = performance.now();
    let id = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - begin) / duration);
      setValue(Math.round(origin + (target - origin) * (1 - Math.pow(1 - t, 3))));
      if (t < 1) id = requestAnimationFrame(tick); else from.current = target;
    };
    id = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(id); from.current = target; };
  }, [target, duration, reduced]);
  return reduced ? target : value;
}

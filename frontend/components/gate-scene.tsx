"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Overview, type StreamEvent } from "@/lib/api";
import { tone } from "@/lib/format";
import { Rolling } from "./ui";

// Geometry (SVG user units). Employees on the left, the gate in the middle, services on the right.
const W = 1200;
const ACTOR_X = 230;
const GATE_X = 640;
const SERVICE_X = 960;
const ROW = 62;
const PAD = 54;

type Point = { x: number; y: number };
type Packet = { id: string; color: string; start: number; duration: number; route: (u: number) => Point; done?: () => void; held?: boolean };

const COLORS = { allow: "var(--allow)", hold: "var(--hold)", block: "var(--block)", brand: "var(--brand)" };

function cubic(p0: Point, p1: Point, p2: Point, p3: Point, t: number): Point {
  const a = (1 - t) ** 3, b = 3 * (1 - t) ** 2 * t, c = 3 * (1 - t) * t ** 2, d = t ** 3;
  return { x: a * p0.x + b * p1.x + c * p2.x + d * p3.x, y: a * p0.y + b * p1.y + c * p2.y + d * p3.y };
}

function toGate(actor: Point, lane: number, stopShort = 0) {
  const end = { x: GATE_X - stopShort, y: lane };
  return (t: number) => cubic(actor, { x: actor.x + 170, y: actor.y }, { x: end.x - 170, y: lane }, end, t);
}

function line(a: Point, b: Point) {
  return (t: number) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
}

function join(first: (t: number) => Point, second: (t: number) => Point, split = 0.62) {
  return (t: number) => (t < split ? first(t / split) : second((t - split) / (1 - split)));
}

const ease = (t: number) => 1 - Math.pow(1 - t, 3);

export function GateScene({ workspace, overview }: { workspace: string; overview: Overview }) {
  const actors = overview.actors;
  const providers = overview.providers;
  const height = Math.max(actors.length, providers.length, 4) * ROW + PAD * 2;
  const actorY = useMemo(() => Object.fromEntries(actors.map((a, i) => [a.id, PAD + i * ROW + ROW / 2])), [actors]);
  const laneY = useMemo(() => {
    const span = height - PAD * 2;
    return Object.fromEntries(providers.map((p, i) => [p.id, PAD + (span / providers.length) * (i + 0.5)]));
  }, [providers, height]);

  const [packets, setPackets] = useState<Packet[]>([]);
  const [effects, setEffects] = useState<{ id: string; kind: "ripple" | "burst" | "receipt"; x: number; y: number; d?: string; color: string }[]>([]);
  const [busy, setBusy] = useState<Record<string, number>>({});
  const nodes = useRef(new Map<string, SVGCircleElement>());
  const live = useRef<Packet[]>([]);
  const reduced = useRef(false);
  const cursor = useRef<number | null>(null);
  const seen = useRef(new Set<string>());

  useEffect(() => { reduced.current = window.matchMedia("(prefers-reduced-motion: reduce)").matches; }, []);

  const addEffect = useCallback((effect: { kind: "ripple" | "burst" | "receipt"; x: number; y: number; d?: string; color: string }, life: number) => {
    const id = Math.random().toString(36).slice(2);
    setEffects(list => [...list.slice(-40), { ...effect, id }]);
    window.setTimeout(() => setEffects(list => list.filter(item => item.id !== id)), life);
  }, []);

  const launch = useCallback((packet: Packet) => {
    if (reduced.current) { packet.done?.(); return; }
    live.current = [...live.current.slice(-60), packet];
    setPackets(live.current);
  }, []);

  // One animation loop moves every packet by writing attributes directly (no React render per frame).
  useEffect(() => {
    let frame = 0;
    const tick = (now: number) => {
      let finished = false;
      for (const packet of live.current) {
        const u = Math.min(1, (now - packet.start) / packet.duration);
        const point = packet.route(ease(u));
        const node = nodes.current.get(packet.id);
        if (node) { node.setAttribute("cx", point.x.toFixed(1)); node.setAttribute("cy", point.y.toFixed(1)); }
        if (u >= 1 && !packet.held) { packet.held = true; packet.done?.(); finished = true; }
      }
      if (finished) {
        live.current = live.current.filter(packet => !packet.held);
        setPackets(live.current);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);

  const animate = useCallback((event: StreamEvent, delay: number) => {
    const ay = actorY[event.actor_id];
    const py = laneY[event.provider_id];
    if (ay === undefined || py === undefined) return;
    const actor = { x: ACTOR_X + 16, y: ay };
    const service = { x: SERVICE_X - 18, y: py };
    const start = performance.now() + delay;
    const id = `${event.id}`;
    if (event.status === "QUEUED") {
      const token = event.id;
      window.setTimeout(() => setBusy(map => ({ ...map, [event.actor_id]: token })), delay);
      window.setTimeout(() => setBusy(map => (map[event.actor_id] === token ? { ...map, [event.actor_id]: 0 } : map)), delay + 1400);
    } else if (event.status === "ADMITTED") {
      launch({ id, color: COLORS.allow, start, duration: 1500, route: join(toGate(actor, py), line({ x: GATE_X, y: py }, service)) });
    } else if (event.status === "RESUMED") {
      launch({ id, color: COLORS.allow, start, duration: 900, route: line({ x: GATE_X - 26, y: py }, service) });
    } else if (event.status === "WAITING_POLICY") {
      launch({ id, color: COLORS.hold, start, duration: 1000, route: toGate(actor, py, 26) });
    } else if (event.status === "BLOCKED" || event.status === "EXPIRED") {
      launch({ id, color: COLORS.block, start, duration: 900, route: toGate(actor, py, 6),
        done: () => addEffect({ kind: "burst", x: GATE_X, y: py, color: COLORS.block }, 800) });
    } else if (event.status === "DELIVERED") {
      // The receipt comes back from the service that processed the document.
      const d = `M ${service.x} ${py} L ${GATE_X} ${py} C ${GATE_X - 170} ${py}, ${actor.x + 170} ${ay}, ${actor.x} ${ay}`;
      window.setTimeout(() => addEffect({ kind: "receipt", x: 0, y: 0, d, color: COLORS.allow }, 1200), delay + 200);
    }
  }, [actorY, laneY, launch, addEffect]);

  // Follow the real event stream. The first page only sets the cursor; it is history, not live traffic.
  useEffect(() => {
    let alive = true;
    cursor.current = null;
    seen.current.clear();
    const poll = async () => {
      try {
        const page = await api<{ events: StreamEvent[]; cursor: number }>(workspace, `events?after=${cursor.current ?? 0}&limit=200`);
        if (!alive) return;
        if (cursor.current !== null) {
          page.events.forEach((event, index) => {
            const key = `${event.id}`;
            if (!seen.current.has(key)) { seen.current.add(key); animate(event, Math.min(index, 30) * 90); }
          });
        }
        cursor.current = page.cursor;
      } catch { /* the overview shows connection problems */ }
    };
    void poll();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void poll(); }, 1000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [workspace, animate]);

  // Ripple a service when its observed policy version changes.
  const versions = useRef<Record<string, string>>({});
  useEffect(() => {
    for (const provider of providers) {
      const key = `${provider.current_version}:${provider.status}`;
      const before = versions.current[provider.id];
      if (before !== undefined && before !== key) {
        const color = provider.status === "APPROVED" ? COLORS.allow : COLORS.hold;
        addEffect({ kind: "ripple", x: SERVICE_X, y: laneY[provider.id], color }, 1700);
        addEffect({ kind: "ripple", x: GATE_X, y: laneY[provider.id], color }, 1700);
      }
      versions.current[provider.id] = key;
    }
  }, [providers, laneY, addEffect]);

  const counts = overview.counts;

  return <section className="stage" aria-label="Live gateway">
    <div className="stage-head">
      <div className="legend" aria-live="polite">
        <span><i style={{ background: "var(--allow)" }} /><b><Rolling value={counts.DELIVERED ?? 0} /></b>delivered</span>
        <span><i style={{ background: "var(--hold)" }} /><b><Rolling value={counts.WAITING_POLICY ?? 0} /></b>held at the gate</span>
        <span><i style={{ background: "var(--block)" }} /><b><Rolling value={(counts.BLOCKED ?? 0) + (counts.EXPIRED ?? 0)} /></b>stopped</span>
      </div>
      <span className="faint" style={{ fontSize: 13 }}>Every dot is a real request through the gateway</span>
    </div>
    <div className="stage-scroll"><svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={`${actors.length} people sending work through Privora to ${providers.length} services`}>
      <defs>
        <linearGradient id="gateFill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="var(--brand)" stopOpacity=".05" />
          <stop offset=".5" stopColor="var(--brand)" stopOpacity=".55" />
          <stop offset="1" stopColor="var(--brand)" stopOpacity=".05" />
        </linearGradient>
      </defs>

      {actors.flatMap(actor => actor.workflows.map(workflow => {
        const ay = actorY[actor.id], py = laneY[workflow.provider];
        if (py === undefined) return null;
        return <path key={actor.id + workflow.id} className="wire"
          d={`M ${ACTOR_X + 16} ${ay} C ${ACTOR_X + 186} ${ay}, ${GATE_X - 170} ${py}, ${GATE_X} ${py}`} />;
      }))}
      {providers.map(provider => <line key={"lane" + provider.id} className="wire" x1={GATE_X} x2={SERVICE_X - 18} y1={laneY[provider.id]} y2={laneY[provider.id]} />)}

      <rect className="gate-bar" x={GATE_X - 2} y={PAD - 30} width={4} height={height - PAD * 2 + 60} rx={2} />
      <text className="gate-label" x={GATE_X} y={PAD - 38} textAnchor="middle">PRIVORA</text>

      {providers.map(provider => {
        const held = provider.tasks.WAITING_POLICY ?? 0;
        const py = laneY[provider.id];
        const shown = Math.min(held, 8);
        return <g key={"bay" + provider.id}>
          {Array.from({ length: shown }, (_, i) => <circle key={i} className="held-dot" cx={GATE_X - 26 - i * 11} cy={py} r={4} fill="var(--hold)" />)}
          {held > 0 && <text className="bay-label" x={GATE_X - 26 - shown * 11 - 6} y={py + 4} textAnchor="end">{held > 8 ? `+${held - 8} ` : ""}held</text>}
        </g>;
      })}

      {actors.map(actor => {
        const y = actorY[actor.id];
        const active = Boolean(busy[actor.id]);
        return <g key={actor.id}>
          <text className="node-label" x={ACTOR_X - 22} y={y - 2} textAnchor="end">{actor.name}</text>
          <text className="node-sub" x={ACTOR_X - 22} y={y + 15} textAnchor="end">{actor.department}</text>
          <circle className={"node-ring" + (active ? " busy" : "")} cx={ACTOR_X} cy={y} r={14} />
          <text x={ACTOR_X} y={y + 4} textAnchor="middle" style={{ font: "600 10px var(--font)", fill: "var(--ink-2)" }}>
            {actor.name.split(" ").map(part => part[0]).join("")}
          </text>
        </g>;
      })}

      {providers.map(provider => {
        const y = laneY[provider.id];
        const state = provider.status === "APPROVED" ? "allow" : provider.status === "REVIEW_REQUIRED" ? "hold" : tone(provider.status);
        return <g key={provider.id}>
          <circle className={"node-ring svc-ring " + state} cx={SERVICE_X} cy={y} r={18} strokeWidth={1.5} />
          <circle cx={SERVICE_X} cy={y} r={5} fill={state === "allow" ? "var(--allow)" : state === "hold" ? "var(--hold)" : "var(--ink-3)"} />
          <text className="node-label" x={SERVICE_X + 32} y={y - 2}>{provider.name}</text>
          <text className="node-sub" x={SERVICE_X + 32} y={y + 15}>
            {provider.category || provider.kind.toLowerCase()} · terms v{provider.current_version ?? "–"}
          </text>
        </g>;
      })}

      {effects.map(effect => effect.kind === "receipt"
        ? <path key={effect.id} className="receipt" d={effect.d} />
        : effect.kind === "ripple"
          ? <circle key={effect.id} className="ripple" cx={effect.x} cy={effect.y} r={22} stroke={effect.color} />
          : <circle key={effect.id} className="burst" cx={effect.x} cy={effect.y} r={10} fill="none" stroke={effect.color} strokeWidth={2} />)}

      {packets.map(packet => <circle key={packet.id} ref={node => { if (node) nodes.current.set(packet.id, node); else nodes.current.delete(packet.id); }}
        className="packet" r={4.5} cx={-20} cy={-20} fill={packet.color} style={{ color: packet.color }} />)}
    </svg></div>
  </section>;
}

"use client";

// The live gateway, drawn from the persisted task-event stream and nothing else.
//
//   PEOPLE ──(document card)──▶ PRIVORA GATE (one door per service) ──▶ SERVICES
//
// Each card is one real task. It leaves the person when the task is QUEUED, waits at its
// service's door until the engine's verdict is recorded, and then:
//   ADMITTED       → the door opens, the card travels on; "Delivered" only after DELIVERED
//   WAITING_POLICY → the door locks, the card drops into that service's holding tray
//   BLOCKED        → the door flashes, the card cracks and falls away
// RESUMED work comes back out of the tray. Nothing moves on a timer of its own.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Overview, type StreamEvent, type Task } from "@/lib/api";
import { useEvents } from "@/lib/events";
import { initials, reason } from "@/lib/format";
import { useCalm } from "@/lib/motion";
import { Rolling } from "./ui";

// ------------------------------------------------------------------ geometry
const W = 1240;
const ACTOR_X = 300;
const GATE_X = 660;
const SVC_X = 930;
const SVC_W = 280;
const CONTENT_TOP = 92;
const ROW = 74;
const LANE_MIN = 128;

// ------------------------------------------------------------------- timing (ms)
const SPEED = 1.3;               // every on-screen step runs 1.3× faster than the first cut
const TRAVEL = 3800 / SPEED;     // person → door
const CHECK_MIN = 1400 / SPEED;  // the check is always visible for at least this long
const WAIT_MAX = 20000;          // give up waiting for a verdict (the queue may be backed up)
const ALLOW = 1000 / SPEED;      // door opens, "Allowed"
const ONWARD = 2800 / SPEED;     // door → service
const SEND_MAX = 10000;          // waiting for the receipt
const ARRIVED = 1600 / SPEED;    // "Delivered"
const ABSORB = 700 / SPEED;
const HOLD = 1700 / SPEED;       // "Held · reason"
const TO_TRAY = 1000 / SPEED;
const BLOCK = 1300 / SPEED;      // shake + crack
const FALL = 1200 / SPEED;
const RELEASE = 1400 / SPEED;    // tray → door
const CLEAR = 500;               // an allowed card needs this long to clear the doorway
const MAX_CARDS = 18;
const SPACING = 900;             // two cards from the same person leave at least this far apart

type Point = { x: number; y: number };
type Outcome = "allow" | "hold" | "block";
type Journey = {
  task: string; actor: string; provider: string; title: string; confidential: boolean; width: number;
  from: "person" | "tray"; born: number;
  outcome?: Outcome; outcomeAt?: number; why?: string;
  delivered?: number; arrivedAt?: number; done?: boolean; flashed?: boolean; received?: boolean;
  verdictAt?: number; shownAt?: number; cutAt?: number;
};

const easeInOut = (t: number) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);
const easeSine = (t: number) => -(Math.cos(Math.PI * t) - 1) / 2;
const clamp01 = (t: number) => Math.max(0, Math.min(1, t));

function cubic(p0: Point, p1: Point, p2: Point, p3: Point, t: number): Point {
  const a = (1 - t) ** 3, b = 3 * (1 - t) ** 2 * t, c = 3 * (1 - t) * t ** 2, d = t ** 3;
  return { x: a * p0.x + b * p1.x + c * p2.x + d * p3.x, y: a * p0.y + b * p1.y + c * p2.y + d * p3.y };
}
const lerp = (a: Point, b: Point, t: number): Point => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });

function cardWidth(title: string) {
  return Math.round(Math.max(110, Math.min(190, title.length * 6.4 + 52)));
}

function pretty(resource: string) {
  return resource.replaceAll("-", " ").replaceAll("_", " ");
}

function shorten(text: string, max: number) {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}

// ---------------------------------------------------------------------- scene
export function GateScene({ workspace, overview }: { workspace: string; overview: Overview }) {
  const actors = overview.actors;
  const providers = overview.providers;
  const contentHeight = Math.max(actors.length * ROW, providers.length * LANE_MIN, 4 * ROW);
  const height = CONTENT_TOP + contentHeight + 30;
  const actorY = useMemo(() => Object.fromEntries(actors.map((a, i) => [a.id, CONTENT_TOP + i * ROW + ROW / 2])), [actors]);
  const laneY = useMemo(() => Object.fromEntries(providers.map((p, i) => [p.id, CONTENT_TOP + (contentHeight / providers.length) * (i + .5)])),
    [providers, contentHeight]);
  const names = useMemo(() => Object.fromEntries([...actors, ...providers].map(item => [item.id, item.name])), [actors, providers]);

  // Document titles come from the task list; events only carry the resource ID.
  const titles = useRef<Record<string, string>>({});
  const [titleMap, setTitles] = useState<Record<string, string>>({});
  // Document titles, for the cards. Read once on open, then again only when an event names a document
  // whose title isn't known yet, at most every 15 s and only the latest 40 tasks. (Polling 200 tasks every
  // few seconds kept the backend busy for most of each second and made the whole dashboard lag.)
  const lastTitleLoad = useRef(0);
  const loadTitles = useCallback(async (limit: number) => {
    lastTitleLoad.current = Date.now();
    try {
      const tasks = await api<Task[]>(workspace, `tasks?limit=${limit}`);
      for (const task of tasks) titles.current[task.resource.id] = task.resource.title;
      setTitles({ ...titles.current });
    } catch { /* titles fall back to the resource ID */ }
  }, [workspace]);
  useEffect(() => { void loadTitles(100); }, [loadTitles]);
  useEvents(workspace, events => {
    if (Date.now() - lastTitleLoad.current < 15000) return;
    if (events.some(event => !(event.resource_id in titles.current))) void loadTitles(40);
  });

  const calm = useCalm();
  const quiet = useRef(calm);
  useEffect(() => { quiet.current = calm; }, [calm]);

  const journeys = useRef(new Map<string, Journey>());
  const [cards, setCards] = useState<Journey[]>([]);
  const nodes = useRef(new Map<string, { g: SVGGElement; captionBg: SVGRectElement; caption: SVGTextElement }>());
  const doors = useRef(new Map<string, SVGGElement>());
  const services = useRef(new Map<string, SVGGElement>());
  const people = useRef(new Map<string, SVGGElement>());
  const trays = useRef(new Map<string, SVGGElement>());
  const flashes = useRef(new Map<SVGGElement, { attr: string; value: string; until: number }>());
  const queued = useRef(new Set<string>());
  const doorFreeAt = useRef<Record<string, number>>({});
  const lastLeft = useRef<Record<string, number>>({});
  const [alarm, setAlarm] = useState(0);
  const [rows, setRows] = useState<Row[]>([]);

  const flash = useCallback((node: SVGGElement | undefined, value: string, ms: number, attr = "data-flash") => {
    if (!node) return;
    node.removeAttribute(attr);
    void node.getBoundingClientRect();
    node.setAttribute(attr, value);
    flashes.current.set(node, { attr, value, until: performance.now() + ms });
  }, []);

  const sync = useCallback(() => setCards([...journeys.current.values()].filter(item => !item.done)), []);

  const start = useCallback((event: StreamEvent, from: "person" | "tray") => {
    if (quiet.current || journeys.current.size >= MAX_CARDS) return undefined;
    if (actorY[event.actor_id] === undefined || laneY[event.provider_id] === undefined) return undefined;
    const title = titles.current[event.resource_id] ?? pretty(event.resource_id);
    const journey: Journey = { task: event.task_id, actor: event.actor_id, provider: event.provider_id, title: shorten(title, 24),
      confidential: event.classification === "CONFIDENTIAL", width: cardWidth(shorten(title, 24)), from, born: performance.now() };
    if (from === "person") {
      // Space out cards from the same person so they never travel stacked on top of each other.
      journey.born = Math.max(journey.born, (lastLeft.current[event.actor_id] ?? 0) + SPACING);
      lastLeft.current[event.actor_id] = journey.born;
    }
    journeys.current.set(event.task_id, journey);
    if (from === "person") flash(people.current.get(event.actor_id), "1", 1400, "data-sending");
    sync();
    return journey;
  }, [actorY, laneY, flash, sync]);

  const decide = useCallback((journey: Journey, outcome: Outcome, why: string | null) => {
    if (journey.outcome) return;
    journey.outcome = outcome;
    journey.outcomeAt = performance.now();
    journey.why = reason(why);
  }, []);

  // ----------------------------------------------------------- event intake
  useEvents(workspace, (events, history) => {
    if (history) return;
    const updates: Row[] = [];
    for (const event of events) {
      const existing = journeys.current.get(event.task_id);
      const stage = STAGE_OF[event.status];
      if (stage) updates.push({ task: event.task_id, actor: event.actor_id, provider: event.provider_id, resource: event.resource_id,
        confidential: event.classification === "CONFIDENTIAL", stage, why: event.reason, at: event.at, seq: event.id });
      switch (event.status) {
        case "QUEUED":
          queued.current.add(event.task_id);
          if (!existing) start(event, "person");
          break;
        case "ADMITTED": {
          const journey = existing ?? start(event, queued.current.has(event.task_id) ? "person" : "tray");
          if (journey) decide(journey, "allow", event.reason);
          else flash(doors.current.get(event.provider_id), "open", 1200);
          queued.current.delete(event.task_id);
          break;
        }
        case "WAITING_POLICY":
          if (queued.current.has(event.task_id) || existing) {
            const journey = existing ?? start(event, "person");
            if (journey) decide(journey, "hold", event.reason);
          } else {
            flash(trays.current.get(event.provider_id), "1", 900, "data-pulse");
          }
          queued.current.delete(event.task_id);
          break;
        case "BLOCKED":
        case "EXPIRED": {
          const journey = existing ?? start(event, queued.current.has(event.task_id) ? "person" : "tray");
          if (journey) decide(journey, "block", event.reason);
          else flash(doors.current.get(event.provider_id), "block", 900);
          queued.current.delete(event.task_id);
          break;
        }
        case "RESUMED":
          if (!existing) start(event, "tray");
          break;
        case "DELIVERED":
          if (existing) existing.delivered = performance.now();
          else flash(services.current.get(event.provider_id), "receive", 1100);
          break;
      }
    }
    if (updates.length) setRows(list => mergeRows(list, updates));
  });

  // ---------------------------------------------------------- the one loop
  useEffect(() => {
    let frame = 0;
    const tick = (now: number) => {
      for (const [node, state] of flashes.current) {
        if (now > state.until) { node.removeAttribute(state.attr); flashes.current.delete(node); }
      }
      // One card in a doorway at a time: verdicts are shown in arrival order, per door.
      const undecided = new Set<string>();
      for (const journey of journeys.current.values()) {
        if (journey.done || journey.verdictAt !== undefined) continue;
        if (!journey.outcome || undecided.has(journey.provider)) { undecided.add(journey.provider); continue; }
        const arrived = journey.born + (journey.from === "person" ? TRAVEL : RELEASE);
        journey.verdictAt = Math.max(arrived + CHECK_MIN, journey.outcomeAt ?? 0, doorFreeAt.current[journey.provider] ?? 0);
        doorFreeAt.current[journey.provider] = journey.verdictAt + doorTime(journey.outcome);
      }
      // At a service only the newest delivered card lingers; older ones fold into the service.
      const newest: Record<string, number> = {};
      for (const journey of journeys.current.values()) {
        if (journey.shownAt !== undefined) newest[journey.provider] = Math.max(newest[journey.provider] ?? 0, journey.shownAt);
      }
      const waiting: Record<string, number> = {};
      let changed = false;
      for (const journey of journeys.current.values()) {
        const view = nodes.current.get(journey.task);
        const ay = actorY[journey.actor], py = laneY[journey.provider];
        if (ay === undefined || py === undefined) { journey.done = true; changed = true; continue; }
        const half = journey.width / 2;
        const check: Point = { x: GATE_X - 18 - half, y: py };
        const tray: Point = { x: GATE_X - 92, y: py + 40 };
        const service: Point = { x: SVC_X - 16 - half, y: py };
        const travel = journey.from === "person" ? TRAVEL : RELEASE;
        const age = now - journey.born;
        let point: Point, phase = "travel", caption = "", scale = 1, rotate = 0, opacity = 1;

        if (age < 0) {
          // Not its turn to leave yet: wait out of sight beside the person.
          point = { x: ACTOR_X + 26 + half, y: ay }; opacity = 0; scale = .3;
        } else if (age < travel) {
          // Head for the place in line this card will take, not a doorway someone else is standing in.
          const ahead = Math.min((waiting[journey.provider] ?? -1) + 1, 3);
          const spot: Point = { x: check.x - ahead * 26, y: check.y - ahead * 34 };
          const t = easeSine(age / travel);
          point = journey.from === "person"
            ? cubic({ x: ACTOR_X + 26 + half, y: ay }, { x: ACTOR_X + 200 + half, y: ay }, { x: spot.x - 190, y: spot.y }, spot, t)
            : lerp(tray, spot, t);
          scale = journey.from === "tray" ? .5 + .5 * t : Math.min(1, .3 + age / 400);
          if (journey.from === "tray") caption = "Back from the holding tray";
          phase = journey.from === "tray" ? "sending" : "travel";
        } else {
          const arrived = journey.born + travel;
          const verdictAt = journey.verdictAt ?? Infinity;
          if (now < verdictAt) {
            const slot = (waiting[journey.provider] = (waiting[journey.provider] ?? -1) + 1);
            const shown = Math.min(slot, 3);
            point = { x: check.x - shown * 26, y: check.y - shown * 34 };
            phase = slot === 0 ? "check" : "queue";
            caption = slot === 0 ? `Checking ${names[journey.provider] ?? "the service"}’s terms…` : "";
            if (now - arrived > WAIT_MAX) { journey.done = true; changed = true; }
          } else {
            const since = now - verdictAt;
            if (journey.outcome && since < doorTime(journey.outcome)) waiting[journey.provider] = (waiting[journey.provider] ?? -1) + 1;
            if (journey.outcome === "allow") {
              if (!journey.flashed) { journey.flashed = true; flash(doors.current.get(journey.provider), "open", ALLOW + 700); }
              if (since < ALLOW) {
                point = check; phase = "allow"; caption = `Allowed · ${shorten(journey.why || "terms meet the rule", 34)}`;
              } else if (since < ALLOW + ONWARD) {
                point = lerp(check, service, easeOut((since - ALLOW) / ONWARD)); phase = "onward";
              } else {
                journey.arrivedAt ??= now;
                const waited = now - journey.arrivedAt;
                if (journey.delivered === undefined) {
                  point = service; phase = "sending"; caption = `Sending to ${names[journey.provider] ?? "the service"}…`;
                  if (waited > SEND_MAX) opacity = clamp01(1 - (waited - SEND_MAX) / 600);
                  if (waited > SEND_MAX + 600) { journey.done = true; changed = true; }
                } else {
                  journey.shownAt ??= Math.max(journey.delivered, journey.arrivedAt);
                  if (!journey.received) { journey.received = true; flash(services.current.get(journey.provider), "receive", 1100); }
                  phase = "arrived"; caption = "Delivered · receipt recorded";
                  if ((newest[journey.provider] ?? 0) > journey.shownAt) journey.cutAt ??= now;
                  const absorbFrom = Math.min(journey.shownAt + ARRIVED, journey.cutAt ?? Infinity);
                  if (now < absorbFrom) point = service;
                  else {
                    const t = easeOut(clamp01((now - absorbFrom) / ABSORB));
                    point = lerp(service, { x: SVC_X + 24, y: py }, t); scale = 1 - .7 * t; opacity = 1 - t;
                    if (t >= 1) { journey.done = true; changed = true; }
                  }
                }
              }
            } else if (journey.outcome === "hold") {
              if (!journey.flashed) { journey.flashed = true; flash(doors.current.get(journey.provider), "hold", HOLD); }
              phase = "hold"; caption = `Held · ${shorten(journey.why || "terms don’t meet the rule", 36)}`;
              if (since < HOLD) {
                point = { x: check.x - Math.sin(Math.min(1, since / 500) * Math.PI) * 10, y: check.y };
              } else {
                const t = easeInOut(clamp01((since - HOLD) / TO_TRAY));
                point = lerp(check, tray, t); scale = 1 - .6 * t; opacity = 1 - t * t;
                if (t >= 1) { journey.done = true; changed = true; flash(trays.current.get(journey.provider), "1", 900, "data-pulse"); }
              }
            } else {
              if (!journey.flashed) { journey.flashed = true; flash(doors.current.get(journey.provider), "block", BLOCK); }
              phase = "block"; caption = `Blocked · ${shorten(journey.why || "not allowed", 34)}`;
              if (since < BLOCK) {
                const decay = 1 - since / BLOCK;
                point = { x: check.x + Math.sin(since / 28) * 6 * decay, y: check.y };
              } else {
                const t = clamp01((since - BLOCK) / FALL);
                point = { x: check.x - 20 * t, y: check.y + 90 * t * t }; rotate = -24 * t; opacity = 1 - t;
                if (t >= 1) { journey.done = true; changed = true; }
              }
            }
          }
        }
        if (view && !journey.done) {
          view.g.setAttribute("transform", `translate(${point.x.toFixed(1)} ${point.y.toFixed(1)}) rotate(${rotate.toFixed(1)}) scale(${scale.toFixed(3)})`);
          view.g.setAttribute("opacity", opacity.toFixed(3));
          if (view.g.dataset.phase !== phase) view.g.dataset.phase = phase;
          if (view.caption.textContent !== caption) {
            view.caption.textContent = caption;
            const width = caption.length * 6.1 + 22;
            view.captionBg.setAttribute("width", width.toFixed(0));
            view.captionBg.setAttribute("x", (-width / 2).toFixed(0));
          }
        }
      }
      if (changed) {
        for (const [key, journey] of journeys.current) if (journey.done) journeys.current.delete(key);
        sync();
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [actorY, laneY, names, flash, sync]);

  // A change that holds work makes the stage flare and that service's door ring.
  useEffect(() => {
    const onAlarm = (event: Event) => {
      setAlarm(count => count + 1);
      flash(doors.current.get((event as CustomEvent<string>).detail), "hold", 1600);
    };
    window.addEventListener("privora:alarm", onAlarm);
    return () => window.removeEventListener("privora:alarm", onAlarm);
  }, [flash]);

  const counts = overview.counts;
  const held = counts.WAITING_POLICY ?? 0;

  // How much the scene is scaled down on screen. Figures on the service cards grow to stay at least
  // 14 px tall on a 1280×720 projector; the category line makes room for them.
  const svgRef = useRef<SVGSVGElement>(null);
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const node = svgRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setScale(Math.max(0.3, entry.contentRect.width / W)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const metaSize = Math.min(20, Math.max(11.5, 14.2 / scale));
  const compact = metaSize > 13;

  return <section className={"stage" + (alarm ? (alarm % 2 ? " alarm" : " alarm2") : "")} aria-label="Live gateway">
    <div className="stage-head">
      <div className="legend">
        <span><i style={{ background: "var(--allow)" }} /><b><Rolling value={counts.DELIVERED ?? 0} /></b>delivered</span>
        <span><i style={{ background: "var(--hold)" }} /><b><Rolling value={held} /></b>held at the gate</span>
        <span><i style={{ background: "var(--block)" }} /><b><Rolling value={(counts.BLOCKED ?? 0) + (counts.EXPIRED ?? 0)} /></b>stopped</span>
      </div>
      <div className="key" aria-label="What the cards mean">
        <span><b style={{ borderColor: "var(--transit)", background: "var(--surface-solid)" }} />on its way</span>
        <span><b style={{ borderColor: "var(--allow)", background: "var(--allow-soft)" }} />allowed</span>
        <span><b style={{ borderColor: "var(--hold)", background: "var(--hold-soft)" }} />held</span>
        <span><b style={{ borderColor: "var(--block)", background: "var(--block-soft)" }} />stopped</span>
      </div>
    </div>

    <div className="stage-scroll"><svg ref={svgRef} viewBox={`0 0 ${W} ${height}`} role="img"
      aria-label={`${actors.length} people send documents through the Privora gate to ${providers.length} services. ${held} held.`}>

      {/* Zones, so it is always clear where everything is. */}
      <rect className="scene-zone" x={14} y={14} width={330} height={height - 28} rx={18} />
      <rect className="scene-zone gate" x={GATE_X - 70} y={14} width={140} height={height - 28} rx={18} />
      <rect className="scene-zone" x={SVC_X - 18} y={14} width={W - SVC_X + 4} height={height - 28} rx={18} />
      <text className="zone-title" x={34} y={42}>PEOPLE</text>
      <text className="zone-sub" x={34} y={60}>who send documents</text>
      <text className="gate-title" x={GATE_X} y={42} textAnchor="middle">PRIVORA</text>
      <text className="zone-sub" x={GATE_X} y={60} textAnchor="middle">checks the terms</text>
      <text className="zone-title" x={SVC_X} y={42}>SERVICES</text>
      <text className="zone-sub" x={SVC_X} y={60}>who receive them</text>

      {/* Routes from each person to the door of each service they use, then the lane beyond it. */}
      {actors.flatMap(actor => actor.workflows.map(workflow => {
        const ay = actorY[actor.id], py = laneY[workflow.provider];
        if (py === undefined) return null;
        return <path key={actor.id + workflow.id} className="route"
          d={`M ${ACTOR_X + 24} ${ay} C ${ACTOR_X + 190} ${ay}, ${GATE_X - 260} ${py}, ${GATE_X - 12} ${py}`} />;
      }))}
      {providers.map(provider => <line key={"lane" + provider.id} className="route lane"
        x1={GATE_X + 12} x2={SVC_X - 4} y1={laneY[provider.id]} y2={laneY[provider.id]} />)}

      {/* The gate wall. */}
      <rect className="gate-wall-soft" x={GATE_X - 10} y={CONTENT_TOP - 16} width={20} height={contentHeight + 22} rx={10} />
      <rect className="gate-wall" x={GATE_X - 1.5} y={CONTENT_TOP - 16} width={3} height={contentHeight + 22} rx={1.5} />

      {/* Holding trays: what is waiting for each service, from the persisted task counts. */}
      {providers.map(provider => {
        const py = laneY[provider.id];
        const count = provider.tasks.WAITING_POLICY ?? 0;
        const shown = Math.min(count, 8);
        return <g key={"tray" + provider.id} ref={node => { if (node) trays.current.set(provider.id, node); else trays.current.delete(provider.id); }}
          className="tray-group" opacity={count ? 1 : .35}>
          <rect className="tray" x={GATE_X - 196} y={py + 24} width={176} height={34} rx={9} />
          <text className="tray-label" x={GATE_X - 186} y={py + 45}>{count ? `${count} held` : "tray empty"}</text>
          {Array.from({ length: shown }, (_, i) => <path key={i} className="tray-doc" style={{ animationDelay: `${i * 60}ms` }}
            d={`M ${GATE_X - 40 - i * 13} ${py + 32} h 7 l 3 3 v 13 h -10 z`} />)}
        </g>;
      })}

      {/* One door per service: open when its current terms are approved, locked otherwise. */}
      {providers.map(provider => {
        const py = laneY[provider.id];
        const open = provider.status === "APPROVED";
        return <g key={"door" + provider.id} className={"door " + (open ? "open" : "locked")}
          ref={node => { if (node) doors.current.set(provider.id, node); else doors.current.delete(provider.id); }}>
          <circle className="door-ring" cx={GATE_X} cy={py} r={20} />
          <rect className="frame" x={GATE_X - 10} y={py - 22} width={20} height={44} rx={6} />
          <rect className="leaf top" x={GATE_X - 6} y={py - 18} width={12} height={17} rx={3} />
          <rect className="leaf bottom" x={GATE_X - 6} y={py + 1} width={12} height={17} rx={3} />
          <text className="door-word" x={GATE_X + 18} y={py - 26}>{open ? "open" : "locked"}</text>
        </g>;
      })}

      {/* People. */}
      {actors.map(actor => {
        const y = actorY[actor.id];
        return <g key={actor.id} className="person" ref={node => { if (node) people.current.set(actor.id, node); else people.current.delete(actor.id); }}>
          <text className="person-name" x={ACTOR_X - 30} y={y - 2} textAnchor="end">{actor.name}</text>
          <text className="person-sub" x={ACTOR_X - 30} y={y + 15} textAnchor="end">{actor.department}</text>
          <circle className="person-pulse" cx={ACTOR_X} cy={y} r={18} />
          <circle className="person-ring" cx={ACTOR_X} cy={y} r={18} />
          <text className="person-initials" x={ACTOR_X} y={y + 4} textAnchor="middle">{initials(actor.name)}</text>
        </g>;
      })}

      {/* Services. */}
      {providers.map(provider => {
        const y = laneY[provider.id];
        const approved = provider.status === "APPROVED";
        return <g key={provider.id} className={"svc " + (approved ? "approved" : "review")}
          ref={node => { if (node) services.current.set(provider.id, node); else services.current.delete(provider.id); }}>
          <rect className="svc-card" x={SVC_X} y={y - 36} width={SVC_W} height={72} rx={14} />
          <circle className="svc-dot" cx={SVC_X + 22} cy={y} r={6} />
          <text className="svc-name" x={SVC_X + 40} y={y - 12}>{provider.name}</text>
          <text className="svc-state" x={SVC_X + SVC_W - 14} y={y - 12} textAnchor="end">{approved ? "APPROVED" : "NEEDS REVIEW"}</text>
          {!compact && <text className="svc-sub" x={SVC_X + 40} y={y + 6}>{provider.category || provider.kind.toLowerCase()}</text>}
          <text className="svc-meta" x={SVC_X + 40} y={compact ? y + 6 + metaSize * .55 : y + 23} style={{ fontSize: metaSize }}>
            v{provider.current_version ?? "–"} · {provider.tasks.DELIVERED ?? 0} delivered</text>
        </g>;
      })}

      {/* Document cards in flight. */}
      {cards.map(card => {
        const half = card.width / 2;
        return <g key={card.task} className="token" data-phase="travel" transform="translate(-300 -300)"
          ref={node => {
            if (!node) { nodes.current.delete(card.task); return; }
            nodes.current.set(card.task, { g: node, captionBg: node.querySelector(".caption-bg")!, caption: node.querySelector(".caption")! });
          }}>
          <rect className="scan" x={-half - 6} y={-20} width={card.width + 12} height={40} rx={20} />
          <rect className="card" x={-half} y={-14} width={card.width} height={28} rx={14} />
          <path className="icon" d={`M ${-half + 11} -7 h 7 l 4 4 v 10 h -11 z M ${-half + 18} -7 v 4 h 4`} />
          <text className="title" x={-half + 29} y={4}>{card.title}</text>
          {card.confidential && <g className="lock-g" transform={`translate(${half - 15} 0)`}>
            <path className="icon" d="M -3 -1 v -3 a 3 3 0 0 1 6 0 v 3" />
            <rect className="lock" x={-4.5} y={-1} width={9} height={7} rx={1.5} />
          </g>}
          <path className="crack" d={`M ${-half * .2} -14 l 5 9 l -6 6 l 7 13`} />
          <g className="stamp allow" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--allow)" />
            <path d="M -4 0 l 3 3 l 5 -6" fill="none" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" /></g>
          <g className="stamp hold" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--hold)" />
            <path d="M -2.5 -4 v 8 M 2.5 -4 v 8" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" /></g>
          <g className="stamp block" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--block)" />
            <path d="M -3.5 -3.5 l 7 7 M 3.5 -3.5 l -7 7" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" /></g>
          <g transform="translate(0 -34)">
            <rect className="caption-bg" x={-60} y={-11} width={120} height={22} rx={11} />
            <text className="caption" x={0} y={4} textAnchor="middle" />
          </g>
        </g>;
      })}
    </svg></div>

    <LiveBoard rows={rows} names={names} titles={titleMap} calm={calm} />
  </section>;
}

/** How long a verdict occupies the doorway before the next card may step up. */
function doorTime(outcome: Outcome) {
  return outcome === "allow" ? ALLOW + CLEAR : outcome === "hold" ? HOLD : BLOCK;
}

// ------------------------------------------------------------ the live board
// One row per request, updated in place as its recorded events arrive, split into
// what is still happening and what is finished.

type Stage = "submitted" | "allowed" | "released" | "held" | "delivered" | "blocked" | "stopped";
type Row = { task: string; actor: string; provider: string; resource: string; confidential: boolean; stage: Stage; why: string | null; at: string; seq: number };

const STAGE_OF: Record<string, Stage> = {
  QUEUED: "submitted", ADMITTED: "allowed", RESUMED: "released", WAITING_POLICY: "held", DELIVERED: "delivered",
  BLOCKED: "blocked", EXPIRED: "blocked", CANCELLED: "stopped", FAILED: "stopped", INTERRUPTED: "stopped",
};
const FINISHED: Stage[] = ["delivered", "blocked", "stopped"];
const BADGE: Record<Stage, { label: string; tone: string; doing: string }> = {
  submitted: { label: "CHECKING", tone: "brand", doing: "Sent to the gate; Privora is checking the service’s terms" },
  allowed: { label: "SENDING", tone: "allow", doing: "Allowed; being delivered to the service" },
  released: { label: "RELEASED", tone: "allow", doing: "Released from the tray; going through the gate again" },
  held: { label: "HELD", tone: "hold", doing: "Waiting in the tray until the terms meet the rule" },
  delivered: { label: "DELIVERED", tone: "allow", doing: "Delivered; the service recorded a receipt" },
  blocked: { label: "BLOCKED", tone: "block", doing: "Stopped at the gate; never sent" },
  stopped: { label: "STOPPED", tone: "block", doing: "Ended without delivery" },
};

function mergeRows(list: Row[], updates: Row[]) {
  const byTask = new Map(list.map(row => [row.task, row]));
  for (const update of updates) {
    const before = byTask.get(update.task);
    // Never let an older event move a row backwards.
    if (before && before.seq > update.seq) continue;
    byTask.set(update.task, update);
  }
  const all = [...byTask.values()].sort((a, b) => b.seq - a.seq);
  const live = all.filter(row => !FINISHED.includes(row.stage)).slice(0, 12);
  const done = all.filter(row => FINISHED.includes(row.stage)).slice(0, 12);
  return [...live, ...done];
}

function time(value: string) {
  return new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

/** Sent → Checked → outcome, with the step it is on now. */
function Steps({ stage }: { stage: Stage }) {
  const checked = stage === "submitted" ? "now" : stage === "held" ? "hold" : stage === "blocked" || stage === "stopped" ? "block" : "done";
  const last = stage === "delivered" ? "done" : stage === "allowed" || stage === "released" ? "now" : "off";
  const lastLabel = stage === "held" ? "Waiting" : stage === "blocked" || stage === "stopped" ? "Not sent" : "Delivered";
  return <span className="steps" aria-label={`Sent, ${checked === "now" ? "checking" : "checked"}, ${lastLabel.toLowerCase()}`}>
    <span className="s done">Sent</span><b />
    <span className={"s " + checked}>{checked === "hold" ? "Held" : checked === "block" ? "Blocked" : "Checked"}</span><b />
    <span className={"s " + last}>{lastLabel}</span>
  </span>;
}

function LiveBoard({ rows, names, titles, calm }: { rows: Row[]; names: Record<string, string>; titles: Record<string, string>; calm: boolean }) {
  const live = rows.filter(row => !FINISHED.includes(row.stage)).slice(0, 6);
  const done = rows.filter(row => FINISHED.includes(row.stage)).slice(0, 6);
  const waiting = live.filter(row => row.stage === "held").length;
  const render = (row: Row) => {
    const badge = BADGE[row.stage];
    const title = titles[row.resource] ?? pretty(row.resource);
    return <li key={row.task} className={"board-row " + badge.tone + (FINISHED.includes(row.stage) ? "" : " live")}>
      <span className="when">{time(row.at)}</span>
      <span key={row.stage} className={"badge " + badge.tone}>{badge.label}</span>
      <span className="body">
        <span className="who"><strong>{names[row.actor] ?? row.actor}</strong><span className="arrow">→</span><strong>{names[row.provider] ?? row.provider}</strong></span>
        <span className="doc">{title}{row.confidential && <span className="tag confidential">Confidential</span>}</span>
        <span className="doing">{badge.doing}{row.why && row.stage !== "delivered" && row.stage !== "submitted" ? ` · ${reason(row.why)}` : ""}</span>
      </span>
      <Steps stage={row.stage} />
    </li>;
  };
  return <div className="live-board">
    <Announcer rows={rows} names={names} />
    <div className="narration-head">
      <h3>Request by request</h3>
      <span className="faint" style={{ fontSize: 12 }}>{calm ? "Full motion is off, so only this board updates." : "Each row is one card above, updated as its recorded events arrive."}</span>
    </div>
    <div className="board-cols">
      <section aria-label="Happening now">
        <header><span className="pulse-dot" aria-hidden="true" />Happening now<span className="count">{live.length}{waiting ? ` · ${waiting} waiting` : ""}</span></header>
        {live.length ? <ul>{live.map(render)}</ul> : <p className="board-empty">Nothing in flight. New requests appear here the moment they are sent.</p>}
      </section>
      <section aria-label="Done">
        <header><span className="done-dot" aria-hidden="true" />Done<span className="count">{done.length ? `last ${done.length}` : ""}</span></header>
        {done.length ? <ul>{done.map(render)}</ul> : <p className="board-empty">Finished requests (delivered or stopped) collect here.</p>}
      </section>
    </div>
  </div>;
}

/**
 * A polite, summarised live region for screen readers: at most every 10 seconds it says what was decided
 * since the last summary ("3 delivered, 1 held for CodePilot"). The row lists themselves are not live
 * regions, because they change several times a second and would interrupt constantly.
 */
function Announcer({ rows, names }: { rows: Row[]; names: Record<string, string> }) {
  const [message, setMessage] = useState("No new decisions yet.");
  const mark = useRef<{ seq: number; at: number } | null>(null);
  const latest = useRef(rows);
  useEffect(() => { latest.current = rows; }, [rows]);
  useEffect(() => {
    const summarise = () => {
      const all = latest.current;
      const top = all.reduce((max, row) => Math.max(max, row.seq), 0);
      // The first look only sets the starting point: history is never announced.
      if (!mark.current) { mark.current = { seq: top, at: Date.now() }; return; }
      const fresh = all.filter(row => row.seq > mark.current!.seq);
      mark.current = { seq: Math.max(top, mark.current.seq), at: Date.now() };
      if (!fresh.length) return;
      const count = (stages: Stage[]) => fresh.filter(row => stages.includes(row.stage)).length;
      const heldFor = [...new Set(fresh.filter(row => row.stage === "held").map(row => names[row.provider] ?? row.provider))];
      const parts = [
        count(["delivered"]) ? `${count(["delivered"])} delivered` : "",
        count(["held"]) ? `${count(["held"])} held for ${heldFor.join(" and ")}` : "",
        count(["released"]) ? `${count(["released"])} released` : "",
        count(["blocked", "stopped"]) ? `${count(["blocked", "stopped"])} stopped` : "",
      ].filter(Boolean);
      if (parts.length) setMessage(`Latest decisions: ${parts.join(", ")}.`);
    };
    summarise();
    const timer = window.setInterval(summarise, 10000);
    return () => window.clearInterval(timer);
  }, [names]);
  return <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">{message}</p>;
}

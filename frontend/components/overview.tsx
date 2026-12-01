"use client";

import { ArrowRight, Pause, Play, Radio } from "lucide-react";
import { useState } from "react";
import { api, type Overview, type StreamEvent, type Task } from "@/lib/api";
import { useEvents } from "@/lib/events";
import { ago, reason, stance } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { GateScene } from "./gate-scene";
import { PolicyBoard } from "./policy-board";
import { Avatar, Classification, Empty, Kpi, openable, Pill, Terminal } from "./ui";

export function OverviewView({ workspace, overview, refresh, openTask }: {
  workspace: string; overview: Overview; refresh: () => void; openTask: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const tasks = usePoll(signal => api<Task[]>(workspace, "tasks?limit=8", { signal }), 2000, workspace);
  const now = useNow(5000);
  const sandbox = overview.workspace.environment === "sandbox";
  const running = overview.workload.active;
  const change = overview.latest_change;
  const people = overview.actors.length;
  const counts = overview.counts;
  const providers = overview.providers;
  const approved = providers.filter(item => item.status === "APPROVED").length;

  async function toggle() {
    setBusy(true);
    setError("");
    try {
      await api(workspace, "workload/session", running ? { method: "DELETE" } : { body: { rate_per_min: 40 } });
      refresh();
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setBusy(false); }
  }

  return <div className="view">
    <header className="hero">
      <div>
        <span className="eyebrow"><span className={"live-dot" + (overview.waiting ? " hold" : "")} />
          {overview.workspace.name} · {sandbox ? (running ? "team at work" : "team paused") : "real published terms"}</span>
        <h1>{sandbox
          ? <>Every document is <span className="grad-text">checked at the gate</span> before it leaves.</>
          : <>Real providers’ terms, <span className="grad-text">read and enforced</span> live.</>}</h1>
        <p>{sandbox
          ? `${people} people send their work to ${providers.length} AI services. Privora reads each service’s published terms and decides every transfer against your rule.`
          : providers.length
            ? `Privora is watching ${providers.length} providers’ published terms. Every transfer through the gateway is checked against their current version.`
            : "Add the services your agents use and Privora starts reading their terms."}</p>
      </div>
      {sandbox && <div className="hero-cta">
        <button className={"btn big " + (running ? "stop" : "primary glow")} onClick={() => void toggle()} disabled={busy}>
          {running ? <Pause size={17} aria-hidden="true" /> : <Play size={17} aria-hidden="true" />}
          {busy ? "Working…" : running ? "Pause the organization" : "Start Privora"}
        </button>
        <span className="faint" style={{ fontSize: 12 }}>{running
          ? `The team is working · started ${ago(overview.workload.started_at, now)}`
          : "Starts the team’s everyday work. Enforcement is always on."}</span>
      </div>}
    </header>
    {error && <p className="message error" role="alert" style={{ marginBottom: 16 }}>{error}</p>}

    <section className="kpis" aria-label="Totals">
      <Kpi kind="allow" label="Delivered" value={counts.DELIVERED ?? 0} sub={`${overview.counts_24h.DELIVERED ?? 0} in the last 24 hours`} />
      <Kpi kind="hold" label="Held at the gate" value={counts.WAITING_POLICY ?? 0} alert={(counts.WAITING_POLICY ?? 0) > 0}
        sub={(counts.WAITING_POLICY ?? 0) > 0 ? <a href={href(workspace, "review")}>Open the review queue</a> : "Nothing is waiting"} />
      <Kpi kind="block" label="Stopped" value={(counts.BLOCKED ?? 0) + (counts.EXPIRED ?? 0)} sub="Blocked or expired" />
      <Kpi kind="neutral" label="Services approved" value={approved} sub={`of ${providers.length} watched`} />
      <PulseTile workspace={workspace} />
    </section>

    {sandbox ? <GateScene workspace={workspace} overview={overview} /> : <PolicyBoard workspace={workspace} overview={overview} refresh={refresh} />}

    {change && <a className={"panel panel-pad change-card spot" + (change.held > 0 ? " held" : "")} href={href(workspace, "changes", change.id)}
      style={{ display: "flex", gap: 18, alignItems: "center", justifyContent: "space-between", marginTop: 20, textDecoration: "none", color: "inherit" }}>
      <div style={{ display: "grid", gap: 6 }}>
        <span className="faint" style={{ fontSize: 12, textTransform: "uppercase", letterSpacing: ".08em" }}>Latest policy change · {ago(change.observed_at, now)}</span>
        <span style={{ fontSize: 18, letterSpacing: "-.01em" }}>
          <strong>{change.service}</strong> {change.dimensions[0]
            ? <strong className={change.enforcement === "APPROVED" ? "allow-ink" : ""} style={change.enforcement === "APPROVED" ? undefined : { color: "var(--hold-deep)" }}>
              {stance(change.dimensions[0].dimension, change.dimensions[0].after.value, change.dimensions[0].after.status)}</strong>
            : "updated wording that doesn’t change what it does with your data"}
        </span>
      </div>
      <div style={{ display: "flex", gap: 14, alignItems: "center" }}>
        {change.held > 0 ? <Pill status="WAITING_POLICY" label={`${change.held} held`} /> : <Pill status={change.enforcement} label={reason(change.reason)} />}
        <ArrowRight size={18} className="faint" aria-hidden="true" />
      </div>
    </a>}

    <section className="section">
      <header><h2>Latest decisions</h2><a href={href(workspace, "activity")}>All activity</a></header>
      {tasks.data && tasks.data.length > 0 ? <Terminal path={<><b>privora</b>@{workspace} ~ tail -f decisions</>} prompt="watching the gateway for new decisions"><table className="table">
        <thead><tr><th>Who</th><th>Document</th><th className="hide-sm">Service</th><th>Outcome</th><th className="hide-sm">Why</th><th className="hide-sm">When</th></tr></thead>
        <tbody>{tasks.data.map(task => <tr key={task.id + task.status} className="enter" {...openable(() => openTask(task.id))}>
          <td><span className="who"><Avatar name={task.actor.name} /><span>{task.actor.name}</span></span></td>
          <td><span style={{ display: "grid", gap: 3 }}>{task.resource.title}<span><Classification value={task.resource.classification} /></span></span></td>
          <td className="hide-sm">{task.provider.name}</td>
          <td><Pill status={task.status} /></td>
          <td className="hide-sm muted">{reason(task.reason)}</td>
          <td className="hide-sm faint num">{ago(task.updated_at, now)}</td>
        </tr>)}</tbody>
      </table></Terminal> : <div className="panel"><Empty title="Nothing has been sent yet">{sandbox ? "Press Start Privora to begin the team’s work." : "Decisions appear here as agents use the gateway."}</Empty></div>}
    </section>
  </div>;
}

const BUCKET = 6000;
const BARS = 30;
const KINDS = [
  { status: ["DELIVERED"], color: "var(--allow)" },
  { status: ["WAITING_POLICY"], color: "var(--hold)" },
  { status: ["BLOCKED", "EXPIRED"], color: "var(--block)" },
];

/** Decisions per six seconds over the last three minutes, from the persisted event stream. */
function PulseTile({ workspace }: { workspace: string }) {
  const [seen, setSeen] = useState<{ workspace: string; events: { at: number; status: string }[] }>({ workspace, events: [] });
  const now = useNow(2000);
  useEvents(workspace, (events: StreamEvent[]) => {
    const fresh = events.map(event => ({ at: new Date(event.at).getTime(), status: event.status }));
    setSeen(previous => {
      const base = previous.workspace === workspace ? previous.events : [];
      return { workspace, events: [...base, ...fresh].filter(item => item.at > Date.now() - BUCKET * BARS * 2).slice(-1500) };
    });
  });
  const events = seen.workspace === workspace ? seen.events : [];
  const start = now - BUCKET * BARS;
  const bars = Array.from({ length: BARS }, (_, index) => {
    const from = start + index * BUCKET;
    const inside = events.filter(item => item.at >= from && item.at < from + BUCKET);
    return KINDS.map(kind => inside.filter(item => kind.status.includes(item.status)).length);
  });
  const peak = Math.max(4, ...bars.map(bar => bar[0] + bar[1] + bar[2]));
  const lastMinute = events.filter(item => item.at > now - 60000 && ["DELIVERED", "WAITING_POLICY", "BLOCKED", "EXPIRED"].includes(item.status)).length;
  const width = 300, height = 64, gap = 3, bar = (width - gap * (BARS - 1)) / BARS;

  return <div className="kpi panel spot pulse-tile pulse-chart">
    <span className="label"><Radio size={13} aria-hidden="true" style={{ color: "var(--brand)" }} />Live decisions</span>
    <span style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
      <span className="value num" style={{ fontSize: 30 }}>{lastMinute}</span><span className="sub">in the last minute</span></span>
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={`${lastMinute} decisions in the last minute`}>
      {bars.map((stack, index) => {
        let top = height;
        return <g key={index}>{stack.map((count, kind) => {
          if (!count) return null;
          const h = Math.max(2, (count / peak) * (height - 4));
          top -= h;
          return <rect key={kind} x={index * (bar + gap)} y={top} width={bar} height={h} rx={1.5} fill={KINDS[kind].color}
            opacity={index === BARS - 1 ? 1 : .45 + (index / BARS) * .5} className={index === BARS - 1 ? "now" : undefined} />;
        })}
          {stack.every(count => !count) && <rect x={index * (bar + gap)} y={height - 2} width={bar} height={2} rx={1} fill="var(--line-strong)" />}
        </g>;
      })}
    </svg>
  </div>;
}

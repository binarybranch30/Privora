"use client";

import { ArrowRight, Pause, Play } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, type Overview, type RecentAgents, type StreamEvent, type Task } from "@/lib/api";
import { useEvents } from "@/lib/events";
import { ago, reason, stance } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { useCalm } from "@/lib/motion";
import { FallbackNotice } from "./fallbacks";
import { GateScene } from "./gate-scene";
import { MonitorBanner } from "./monitor";
import { PolicyBoard } from "./policy-board";
import { Avatar, Classification, Empty, Kpi, openable, Pill, Rolling, ServiceRoute, Terminal } from "./ui";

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
    <MonitorBanner workspace={workspace} checkSeconds={overview.workspace.check_seconds} />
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
        <span className="faint" style={{ fontSize: 14 }}>{running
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
      {overview.rerouted_24h !== undefined && <Kpi kind="neutral" quiet label="Moved to a backup" value={overview.rerouted_24h} sub="in the last 24 hours" />}
      <Kpi kind="neutral" label="Services approved" value={approved} sub={`of ${providers.length} watched`} />
      <PulseTile workspace={workspace} />
    </section>
    <FallbackNotice workspace={workspace} />

    {sandbox ? <GateScene workspace={workspace} overview={overview} /> : <PolicyBoard workspace={workspace} overview={overview} refresh={refresh} />}

    {change && <a className={"panel panel-pad change-card spot" + (change.held > 0 ? " held" : "")} href={href(workspace, "changes", change.id)}
      style={{ display: "flex", gap: 18, alignItems: "center", justifyContent: "space-between", marginTop: 20, textDecoration: "none", color: "inherit" }}>
      <div style={{ display: "grid", gap: 6 }}>
        <span className="faint" style={{ fontSize: 14, textTransform: "uppercase", letterSpacing: ".06em" }}>Latest policy change · {ago(change.observed_at, now)}</span>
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
          <td className="hide-sm"><ServiceRoute task={task} /></td>
          <td><Pill status={task.status} /></td>
          <td className="hide-sm muted">{reason(task.reason)}</td>
          <td className="hide-sm faint num">{ago(task.updated_at, now)}</td>
        </tr>)}</tbody>
      </table></Terminal> : <div className="panel"><Empty title="Nothing has been sent yet">{sandbox ? "Press Start Privora to begin the team’s work." : "Decisions appear here as agents use the gateway."}</Empty></div>}
    </section>

    <AgentsPanel workspace={workspace} />
  </div>;
}

/** MCP tool names in plain words. */
const TOOL_WORDS: Record<string, string> = {
  list_my_workflows: "listed workflows", check_transfer: "dry-run check", submit_task: "submitted a document",
  get_task_status: "checked a task", list_my_tasks: "listed tasks", get_workload_session: "checked demo traffic",
};

/** Whose agents are talking to Privora over MCP right now, from the instance's in-memory call log. */
function AgentsPanel({ workspace }: { workspace: string }) {
  const { data, error } = usePoll(signal => api<RecentAgents>(workspace, "agents/recent", { signal }), 5000, workspace);
  const now = useNow(1000);
  // An older server without the endpoint: show nothing rather than an error.
  if (error instanceof ApiError && error.status === 404) return null;
  const minutes = Math.round((data?.window_seconds ?? 300) / 60);
  return <section className="section" aria-labelledby="agents-title">
    <header><h2 id="agents-title">Agents connected through MCP · last {minutes}&nbsp;min</h2></header>
    <div className="panel panel-pad">
      {error && !data ? <p className="message error" role="alert">{error.message}</p>
        : !data ? <p className="faint">Loading…</p>
        : data.agents.length === 0 ? <p className="faint">No agent has called Privora in the last {minutes} minutes.</p>
        : <ul className="agents-list">{data.agents.map(agent => <li key={agent.actor.id}>
          <span className="who"><Avatar name={agent.actor.name} /><span>{agent.actor.name}</span></span>
          <span className="num">{agent.calls} {agent.calls === 1 ? "call" : "calls"}</span>
          <span className="muted">Last: {TOOL_WORDS[agent.last_tool] ?? agent.last_tool.replaceAll("_", " ")}</span>
          <span className="faint num">{ago(agent.last_at, now)}</span>
        </li>)}</ul>}
    </div>
  </section>;
}

const BUCKET = 6000;
const BARS = 30;
const KINDS = [
  { key: "allow", status: ["DELIVERED"], label: "delivered" },
  { key: "hold", status: ["WAITING_POLICY"], label: "held" },
  { key: "block", status: ["BLOCKED", "EXPIRED"], label: "stopped" },
] as const;
const DECISIONS = ["DELIVERED", "WAITING_POLICY", "BLOCKED", "EXPIRED"];

/** A broadcast mark whose waves ripple out each time a decision is recorded. */
function Broadcast({ wave }: { wave: number }) {
  return <svg className={"broadcast" + (wave ? (wave % 2 ? " wave" : " wave2") : "")} viewBox="0 0 24 24" aria-hidden="true">
    <circle className="core" cx="12" cy="12" r="2.4" />
    <path className="arc a1" d="M8.2 8.2a5.4 5.4 0 0 0 0 7.6M15.8 8.2a5.4 5.4 0 0 1 0 7.6" />
    <path className="arc a2" d="M5.3 5.3a9.5 9.5 0 0 0 0 13.4M18.7 5.3a9.5 9.5 0 0 1 0 13.4" />
    <circle className="ring" cx="12" cy="12" r="3" />
  </svg>;
}

/**
 * Decisions per six seconds over the last three minutes, from the persisted event stream.
 * Bars are pinned to absolute six-second windows, so the strip glides left as time passes
 * instead of re-bucketing; a bar grows when its window gains a decision.
 */
function PulseTile({ workspace }: { workspace: string }) {
  const [seen, setSeen] = useState<{ workspace: string; events: { at: number; status: string }[] }>({ workspace, events: [] });
  const [wave, setWave] = useState(0);
  const lastWave = useRef(0);
  const now = useNow(1000);
  const calm = useCalm();
  useEvents(workspace, (events: StreamEvent[], history) => {
    const fresh = events.filter(event => DECISIONS.includes(event.status)).map(event => ({ at: new Date(event.at).getTime(), status: event.status }));
    if (!fresh.length) return;
    setSeen(previous => {
      const base = previous.workspace === workspace ? previous.events : [];
      return { workspace, events: [...base, ...fresh].filter(item => item.at > Date.now() - BUCKET * (BARS + 4)).slice(-2000) };
    });
    // Ripple the mark for live decisions, at most a few times a second.
    if (!history && performance.now() - lastWave.current > 450) { lastWave.current = performance.now(); setWave(count => count + 1); }
  });

  const events = seen.workspace === workspace ? seen.events : [];
  const current = Math.floor(now / BUCKET);
  // One extra bar on the left that slides out of view as the strip moves.
  const windows = Array.from({ length: BARS + 1 }, (_, index) => current - BARS + index);
  const bars = windows.map(slot => {
    const from = slot * BUCKET;
    const inside = events.filter(item => item.at >= from && item.at < from + BUCKET);
    const counts = KINDS.map(kind => inside.filter(item => (kind.status as readonly string[]).includes(item.status)).length);
    return { slot, from, counts, total: counts[0] + counts[1] + counts[2] };
  });
  const peak = Math.max(4, ...bars.map(bar => bar.total));
  const minute = KINDS.map(kind => events.filter(item => item.at > now - 60000 && (kind.status as readonly string[]).includes(item.status)).length);
  const lastMinute = minute[0] + minute[1] + minute[2];

  // Glide the strip one bar to the left over each six-second window.
  const track = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = track.current;
    if (!node || calm) return;
    const elapsed = Date.now() - current * BUCKET;
    const glide = node.animate([{ transform: "translateX(0)" }, { transform: `translateX(-${100 / (BARS + 1)}%)` }],
      { duration: BUCKET, delay: -Math.min(elapsed, BUCKET), fill: "forwards", easing: "linear" });
    return () => glide.cancel();
  }, [current, calm]);

  const clockText = (at: number) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  return <div className="kpi panel spot pulse-tile">
    <span className="label"><Broadcast wave={wave} />Live decisions</span>
    <div className="pulse-top">
      <span className="value"><Rolling value={lastMinute} /></span>
      <span className="sub">in the last minute</span>
      <span className="pulse-split" aria-label={`${minute[0]} delivered, ${minute[1]} held, ${minute[2]} stopped`}>
        {KINDS.map((kind, index) => <span key={kind.key} className={kind.key}><i />{minute[index]}</span>)}
      </span>
    </div>
    <div className="pulse-bars" role="img" aria-label={`${lastMinute} decisions in the last minute`}>
      <div className="pulse-grid" aria-hidden="true"><i /><i /><i /></div>
      <div className="pulse-track" ref={track}>
        {bars.map((bar, index) => {
          const live = index === bars.length - 1;
          return <div key={bar.slot} className={"pbar" + (live ? " live" : "") + (bar.total ? "" : " idle")}
            title={`${clockText(bar.from)}–${clockText(bar.from + BUCKET)} · ${bar.counts[0]} delivered, ${bar.counts[1]} held, ${bar.counts[2]} stopped`}>
            <span className="stack" style={{ height: `${(bar.total / peak) * 100}%` }}>
              {KINDS.map((kind, k) => bar.counts[k] ? <i key={kind.key} className={kind.key} style={{ flexGrow: bar.counts[k] }} /> : null)}
              {live && bar.total > 0 && <b key={bar.total} className="drop" />}
            </span>
          </div>;
        })}
      </div>
    </div>
    <div className="pulse-axis" aria-hidden="true"><span>3 min ago</span><span>2 min</span><span>1 min</span><span className="now">now</span></div>
  </div>;
}

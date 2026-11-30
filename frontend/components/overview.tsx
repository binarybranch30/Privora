"use client";

import { ArrowRight, Pause, Play } from "lucide-react";
import { useState } from "react";
import { api, type Overview, type Task } from "@/lib/api";
import { ago, reason, stance } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { GateScene } from "./gate-scene";
import { PolicyBoard } from "./policy-board";
import { Avatar, Classification, Empty, Pill } from "./ui";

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
    <header className="page-head">
      <div>
        <h1>{overview.workspace.name}</h1>
        <p>{sandbox
          ? `${people} people send their work to ${overview.providers.length} AI services. Privora checks each service’s published terms before any document leaves.`
          : overview.providers.length
            ? `Privora is watching ${overview.providers.length} providers’ published terms. Every transfer through the gateway is checked against their current version.`
            : "Real providers, real published terms. Add the services your agents use and Privora starts reading their terms."}</p>
      </div>
      {sandbox && <div style={{ display: "grid", gap: 8, justifyItems: "end" }}>
        <button className={"btn big " + (running ? "stop" : "primary")} onClick={() => void toggle()} disabled={busy}>
          {running ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
          {busy ? "Working…" : running ? "Pause the organization" : "Start Privora"}
        </button>
        <span className="faint" style={{ fontSize: 12 }}>{running
          ? `The team is working · started ${ago(overview.workload.started_at, now)}`
          : "Starts the team’s everyday work. Enforcement is always on."}</span>
      </div>}
    </header>
    {error && <p className="message error" role="alert" style={{ marginBottom: 16 }}>{error}</p>}

    {people > 0 ? <GateScene workspace={workspace} overview={overview} /> : <PolicyBoard workspace={workspace} overview={overview} refresh={refresh} />}

    {change && <a className="panel panel-pad change-card" href={href(workspace, "changes", change.id)}
      style={{ display: "flex", gap: 18, alignItems: "center", justifyContent: "space-between", marginTop: 20, textDecoration: "none", color: "inherit" }}>
      <div style={{ display: "grid", gap: 4 }}>
        <span className="faint" style={{ fontSize: 13 }}>Latest policy change · {ago(change.observed_at, now)}</span>
        <span style={{ fontSize: 16 }}>
          <strong>{change.service}</strong> {change.dimensions[0]
            ? <><strong>{stance(change.dimensions[0].dimension, change.dimensions[0].after.value, change.dimensions[0].after.status)}</strong></>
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
      {tasks.data && tasks.data.length > 0 ? <table className="table">
        <thead><tr><th>Who</th><th>Document</th><th className="hide-sm">Service</th><th>Outcome</th><th className="hide-sm">Why</th><th className="hide-sm">When</th></tr></thead>
        <tbody>{tasks.data.map(task => <tr key={task.id + task.status} className="enter" onClick={() => openTask(task.id)}>
          <td><span className="who"><Avatar name={task.actor.name} /><span>{task.actor.name}</span></span></td>
          <td><span style={{ display: "grid", gap: 3 }}>{task.resource.title}<span><Classification value={task.resource.classification} /></span></span></td>
          <td className="hide-sm">{task.provider.name}</td>
          <td><Pill status={task.status} /></td>
          <td className="hide-sm muted">{reason(task.reason)}</td>
          <td className="hide-sm faint num">{ago(task.updated_at, now)}</td>
        </tr>)}</tbody>
      </table> : <div className="panel"><Empty title="Nothing has been sent yet">{sandbox ? "Press Start Privora to begin the team’s work." : "Decisions appear here as agents use the gateway."}</Empty></div>}
    </section>
  </div>;
}

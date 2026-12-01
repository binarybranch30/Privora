"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ArrowUpRight, Pause, Play } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type ChangeBrief, type Task } from "@/lib/api";
import { ago, reason, STATUS_LABEL, sum, tone, valueText } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { path, STATE_LABEL, useWorkspace, type SecurityState } from "@/lib/workspace";
import { SecurityCore, type CoreReadout } from "../three/core";
import { Avatar, Classification, Empty, ErrorNotice, ServiceMark, State } from "../kit";

const SENTENCE: Record<SecurityState, string> = {
  protected: "Every service your agents send work to has approved terms. Decisions pass through the core below as they happen.",
  monitoring: "Privora is reading providers' terms. Nothing has been approved yet, so confidential work waits until terms meet the rule or a reviewer approves them.",
  attention: "Some work is held or a service's terms need review. Nothing confidential has left for those services.",
  critical: "A provider's terms can't be verified while work depends on it, or a request was blocked. Confidential work to it is held.",
};

export function OverviewPage() {
  const { workspace, overview, state, events, onEvents, refresh } = useWorkspace();
  const router = useRouter();
  const now = useNow(5000);
  const tasks = usePoll(signal => api<Task[]>(workspace, "tasks?limit=8", { signal }), 3000, workspace);
  const changes = usePoll(signal => api<ChangeBrief[]>(workspace, "changes?limit=200", { signal }), 15000, workspace);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error>();
  if (!overview) return null;

  const sandbox = overview.workspace.environment === "sandbox";
  const services = overview.providers.filter(p => p.kind === "PROVIDER");
  const needsReview = services.filter(p => p.status !== "APPROVED" && (p.processors?.length ?? 0) > 0).length;
  const activeAgents = overview.actors.filter(a => sum(a.tasks, Object.keys(a.tasks)) > 0).length;
  const blocked = overview.counts.BLOCKED ?? 0;
  const changed = (changes.data ?? []).filter(c => c.previous_version !== null).length;
  const readouts: CoreReadout[] = [
    { id: "agents", label: "Active agents", value: `${activeAgents}/${overview.actors.length}`, hint: "Agents that have sent work" },
    { id: "integrations", label: "Integrations", value: services.length, tone: "info" },
    { id: "policies", label: "Policies watched", value: overview.providers.filter(p => p.policy_url).length },
    { id: "changes", label: "Changes detected", value: changes.data ? changed : "–", tone: changed ? "hold" : undefined },
    { id: "reviews", label: "Pending reviews", value: overview.waiting + needsReview, tone: overview.waiting + needsReview ? "hold" : "allow", hint: `${overview.waiting} held requests, ${needsReview} services awaiting review` },
    { id: "blocked", label: "Requests blocked", value: blocked, tone: blocked ? "block" : undefined },
  ];
  const go = (id: string) => router.push(path(workspace, ({ agents: "agents", integrations: "integrations", policies: "policies", changes: "policies", reviews: "reviews", blocked: "activity" } as Record<string, string>)[id] ?? ""));

  async function toggle() {
    setBusy(true); setError(undefined);
    try { await api(workspace, "workload/session", overview!.workload.active ? { method: "DELETE" } : { body: { rate_per_min: 40 } }); refresh(); }
    catch (failure) { setError(failure as Error); } finally { setBusy(false); }
  }

  const feed = [...events].reverse().slice(0, 14);
  const name = (kind: "actor" | "provider", id: string) => kind === "actor" ? overview.actors.find(a => a.id === id)?.name ?? id : overview.providers.find(p => p.id === id)?.name ?? id;

  return <>
    <div className="between wrap">
      <div>
        <span className="faint mono" style={{ fontSize: 11.5 }}>{sandbox ? "NORTHSTAR SANDBOX · FICTIONAL ORGANISATION" : "PRODUCTION · REAL PROVIDER TERMS"}</span>
        <h1 style={{ marginTop: 4 }}>{overview.workspace.name}</h1>
      </div>
      {sandbox && <div className="row">
        <span className="faint" style={{ fontSize: 12.5 }}>{overview.workload.active ? `Team working · started ${ago(overview.workload.started_at, now)}` : "Enforcement is always on; this starts the team's work."}</span>
        <button type="button" className={`btn ${overview.workload.active ? "" : "primary"}`} onClick={() => void toggle()} disabled={busy}>
          {overview.workload.active ? <Pause size={15} /> : <Play size={15} />}{busy ? "Working…" : overview.workload.active ? "Pause the team" : "Start Privora"}
        </button>
      </div>}
    </div>
    <ErrorNotice error={error} />

    <section className="command" aria-label="Security command centre">
      <div className="stage core-stage">
        <div className="core-status">
          <span className={`status-word ${state}`}><span className={`dot ${state === "protected" ? "allow" : state === "monitoring" ? "info" : state === "attention" ? "hold" : "block"}`} />{STATE_LABEL[state]}</span>
          <p>{SENTENCE[state]}</p>
        </div>
        <div className="core-canvas"><SecurityCore state={state} readouts={readouts} subscribe={onEvents} onSelect={go} /></div>
        <div className="core-legend" aria-hidden="true">
          <span><i style={{ background: "var(--allow)" }} />Delivered passes through</span>
          <span><i style={{ background: "var(--hold)" }} />Held parks on the inner ring</span>
          <span><i style={{ background: "var(--block)" }} />Blocked stops at the gate</span>
        </div>
      </div>
      <aside className="metal feed" aria-label="Live security events">
        <div className="between" style={{ padding: "16px 18px 10px" }}>
          <h2>Live events</h2><span className="conn"><span className="dot allow live" />streaming</span>
        </div>
        <div className="feed-list">
          {feed.length === 0 ? <Empty title="No decisions yet">{sandbox ? "Press Start Privora and decisions stream in here." : "Decisions appear here when an agent sends work through Privora."}</Empty>
            : <AnimatePresence initial={false}>{feed.map(event => <motion.div layout key={event.id} className="feed-item"
              initial={{ opacity: 0, x: 14 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
              <span className={`feed-bar ${tone(event.status)}`} />
              <Link href={path(workspace, "activity", event.task_id)} style={{ minWidth: 0, flex: 1 }}>
                <span className="between"><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{STATUS_LABEL[event.status] ?? event.status} · {name("provider", event.provider_id)}</span>
                  <span className="faint mono" style={{ flex: "none" }}>{ago(event.at, now)}</span></span>
                <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{name("actor", event.actor_id)} · {event.resource_id}{event.status !== "DELIVERED" && event.reason ? ` · ${reason(event.reason)}` : ""}</span>
              </Link>
            </motion.div>)}</AnimatePresence>}
        </div>
        {overview.latest_change && <Link href={path(workspace, "policies", overview.latest_change.service_id)} className="feed-change">
          <span className="faint mono" style={{ fontSize: 11 }}>LATEST POLICY CHANGE · {ago(overview.latest_change.observed_at, now).toUpperCase()}</span>
          <span className="between"><strong>{overview.latest_change.service} v{overview.latest_change.previous_version} → v{overview.latest_change.version}</strong><ArrowUpRight size={15} /></span>
          <span className="faint" style={{ fontSize: 12.5 }}>{overview.latest_change.relevance === "UNRELATED" ? "Wording only; meaning unchanged" : reason(overview.latest_change.reason)}</span>
        </Link>}
      </aside>
    </section>

    <section className="tri">
      <div className="metal pad">
        <div className="section-head"><h2>Policy health</h2><Link className="link" href={path(workspace, "integrations")}>All services</Link></div>
        {services.length === 0 ? <Empty title="No services yet">Add one under Integrations.</Empty> : <div className="health-list">
          {services.slice(0, 7).map(p => {
            const failing = p.dimensions.filter(d => d.check && d.check !== "PASS");
            return <Link key={p.id} href={path(workspace, "policies", p.id)} className="health-row">
              <ServiceMark id={p.id} name={p.name} size={28} />
              <span style={{ minWidth: 0, flex: 1 }}><span className="ellipsis" style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{p.name}</span>
                <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{p.fetch_status !== "OK" && p.fetch_status !== "PENDING" ? "Terms can't be read" : failing.length ? `${failing.map(d => d.label.toLowerCase()).join(", ")}: ${failing.map(d => d.status === "MISSING" ? "not stated" : valueText(d.dimension, d.value)).join(", ")}` : "Meets every requirement"}</span></span>
              <span className="health-dims" aria-hidden="true">{p.dimensions.map(d => <i key={d.dimension} className={d.check === "PASS" ? "allow" : d.check === "FAIL" ? "block" : "hold"} />)}</span>
            </Link>;
          })}
        </div>}
      </div>

      <div className="metal pad">
        <div className="section-head"><h2>Agent activity</h2><Link className="link" href={path(workspace, "agents")}>Governance</Link></div>
        {overview.actors.length === 0 ? <Empty title="No agents registered" /> : <div className="health-list">
          {overview.actors.slice(0, 7).map(actor => {
            const held = actor.tasks.WAITING_POLICY ?? 0, delivered = actor.tasks.DELIVERED ?? 0;
            return <Link key={actor.id} href={path(workspace, "agents", actor.id)} className="health-row">
              <Avatar name={actor.name} />
              <span style={{ minWidth: 0, flex: 1 }}><span className="ellipsis" style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{actor.name}</span>
                <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{actor.workflows.map(w => name("provider", w.provider)).filter((v, i, a) => a.indexOf(v) === i).join(", ") || actor.department}</span></span>
              <span className="mono faint" style={{ textAlign: "right" }}><span style={{ color: "var(--allow)" }}>{delivered}</span>{held > 0 && <> · <span style={{ color: "var(--hold)" }}>{held} held</span></>}</span>
            </Link>;
          })}
        </div>}
      </div>

      <div className="metal pad">
        <div className="section-head"><h2>Recent decisions</h2><Link className="link" href={path(workspace, "activity")}>Audit</Link></div>
        {!tasks.data ? <div className="skeleton" style={{ height: 180 }} /> : tasks.data.length === 0 ? <Empty title="Nothing sent yet" /> : <div className="health-list">
          {tasks.data.slice(0, 7).map(task => <Link key={task.id + task.status} href={path(workspace, "activity", task.id)} className="health-row">
            <span style={{ minWidth: 0, flex: 1 }}><span className="row" style={{ gap: 8 }}><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{task.resource.title}</span><Classification value={task.resource.classification} /></span>
              <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{task.actor.name} → {task.provider.name}</span></span>
            <State status={task.status} />
          </Link>)}
        </div>}
      </div>
    </section>
  </>;
}


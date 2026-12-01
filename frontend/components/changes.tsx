"use client";

import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { api, type ChangeBrief, type ChangeDetail } from "@/lib/api";
import { ago, reason, stance } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { Avatar, Classification, Empty, Pill, Trace } from "./ui";
import { TypeText } from "./type-text";

export function ChangesView({ workspace, selected, openTask }: { workspace: string; selected?: string; openTask: (id: string) => void }) {
  const list = usePoll(signal => api<ChangeBrief[]>(workspace, "changes?limit=60", { signal }), 4000, workspace);
  const changes = (list.data ?? []).filter(item => item.previous_version !== null);
  const current = selected ? Number(selected) : changes[0]?.id;
  const now = useNow();
  return <div className="view">
    <header className="page-head"><div><h1><TypeText text="Policy changes" speed={70} delay={120} /></h1>
      <p>Every time a service publishes different terms, Privora records what changed, what it means, and which work it affects.</p></div></header>
    <div className="split">
      <nav className="list" aria-label="Policy changes">
        {changes.length === 0 && <p className="faint" style={{ padding: 16 }}>No changes observed yet. First versions of each policy are under Services.</p>}
        {changes.map(change => <a key={change.id} className="list-item" href={href(workspace, "changes", change.id)} aria-current={change.id === current}
          style={{ textDecoration: "none", color: "inherit" }}>
          <span className="row"><strong>{change.service}</strong><span className="faint" style={{ fontSize: 12 }}>{ago(change.observed_at, now)}</span></span>
          <small>{change.relevance === "UNRELATED" ? "Wording only, meaning unchanged" : change.dimensions.length
            ? change.dimensions.map(item => item.dimension.replace("_", " ")).join(", ") : reason(change.reason)}
            {change.held > 0 ? ` · ${change.held} held` : ""}</small>
        </a>)}
      </nav>
      {current ? <Investigation key={current} workspace={workspace} id={current} openTask={openTask} />
        : <div className="panel"><Empty title="Nothing to investigate">Edit a provider’s terms on the Policy Sandbox site and watch them arrive here.</Empty></div>}
    </div>
  </div>;
}

function highlight(text: string, other: string) {
  // Mark sentences that are new on this side.
  const others = new Set(other.split(/(?<=[.!?])\s+/).map(item => item.trim()));
  return text.split(/(?<=[.!?])\s+/).map((sentence, index) => others.has(sentence.trim())
    ? <span key={index}>{sentence} </span> : <mark key={index}>{sentence}</mark>);
}

function Investigation({ workspace, id, openTask }: { workspace: string; id: number; openTask: (id: string) => void }) {
  const { data, error, refresh } = usePoll(signal => api<ChangeDetail>(workspace, `changes/${id}`, { signal }), 3000, workspace + id);
  const [reviewing, setReviewing] = useState(false);
  const [evidence, setEvidence] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const now = useNow();
  if (!data) return <div className="panel panel-pad">{error ? <p className="message error">{error.message}</p> : <p className="faint">Loading…</p>}</div>;
  const main = data.dimensions[0];
  const passage = data.passages.find(item => item.new || item.old);
  const affected = data.workflows.filter(item => Object.values(item.outcomes).some(outcome => outcome.decision !== "ALLOW") || item.held > 0);
  const delivered = data.after_observation.DELIVERED ?? 0;
  const isCurrent = data.is_current && data.service_status !== "APPROVED";

  async function approve() {
    setBusy(true);
    setMessage("");
    try {
      await api(workspace, `services/${data!.service_id}/review`, { body: { version: data!.version, evidence } });
      setReviewing(false);
      setMessage("Approved. Held work resumes now.");
      refresh();
    } catch (failure) { setMessage((failure as Error).message); } finally { setBusy(false); }
  }

  return <article className="story">
    <div style={{ display: "grid", gap: 10 }}>
      <span className="faint" style={{ fontSize: 13 }}>{data.service} · version {data.previous_version} → {data.version} · observed {ago(data.observed_at, now)}</span>
      <p className="headline">
        {data.relevance === "UNRELATED" ? <>{data.service} reworded its terms. <span className="hl-allow">Nothing about your data changed.</span></>
          : main ? <>{data.service} <span className={data.enforcement === "APPROVED" ? "hl-allow" : "hl-hold"}>{stance(main.dimension, main.after.value, main.after.status)}</span>.</>
            : <>{data.service} changed its terms.</>}
      </p>
      {main?.before && data.relevance !== "UNRELATED" && <span className="faint">The previous version said it {stance(main.dimension, main.before.value, main.before.status)}.</span>}
      <span className="muted" style={{ fontSize: 15 }}>{data.carried_forward ? "Same meaning as an approved version, so approval carried forward automatically."
        : data.relevance === "UNRELATED" ? (data.enforcement === "APPROVED" ? "Its approval stays in place." : `${data.service} still needs a reviewer’s approval, as before.`)
          : data.enforcement === "APPROVED" ? reason(data.reason) : `${reason(data.reason)}. Confidential work to ${data.service} is held; everything else keeps running.`}</span>
    </div>

    {passage && data.relevance === "UNRELATED" && <details className="quiet">
      <summary>Show the reworded passage</summary>
      <div className="clauses" style={{ marginTop: 12 }}>
        <div className="clause"><span>Before</span><p>{highlight(passage.old, passage.new)}</p></div>
        <div className="clause after"><span>After</span><p>{highlight(passage.new, passage.old)}</p></div>
      </div>
    </details>}

    {passage && data.relevance !== "UNRELATED" && <div className="clauses">
      <div className="clause"><span>Before</span><p>{passage.old ? highlight(passage.old, passage.new)
        : main?.before?.quotes[0] ? <>“{main.before.quotes[0]}”</> : <span className="faint">Not in the earlier version</span>}</p></div>
      <div className="clause after"><span>After</span><p>{passage.new ? highlight(passage.new, passage.old) : <del>Removed</del>}</p></div>
    </div>}

    {(data.relevance !== "UNRELATED" || data.held_tasks.length > 0) && <div className="panel panel-pad" style={{ display: "grid", gap: 18 }}>
      <h3>What happened to the work</h3>
      <div style={{ display: "flex", gap: 34, flexWrap: "wrap" }}>
        <Stat value={data.held_tasks.length} label={`held for ${data.service}`} tone="hold" />
        <Stat value={delivered} label={`delivered to ${data.service} since (public or approved)`} tone="allow" />
        <Stat value={data.delivered_elsewhere} label="delivered to other services meanwhile" tone="allow" />
      </div>
      {affected.length > 0 && <div style={{ display: "grid", gap: 10 }}>
        {affected.map(item => <div key={item.workflow} style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          <span className="who" style={{ display: "flex", gap: 10, alignItems: "center" }}><Avatar name={item.actor_name} />
            <span>{item.actor_name} <span className="faint">· {item.name}</span></span></span>
          <span style={{ display: "flex", gap: 8 }}>{Object.entries(item.outcomes).map(([classification, outcome]) =>
            <span key={classification} style={{ display: "flex", gap: 6, alignItems: "center" }}><Classification value={classification} />
              <Pill status={outcome.decision === "ALLOW" ? "DELIVERED" : outcome.decision === "BLOCK" ? "BLOCKED" : "WAITING_POLICY"}
                label={outcome.decision === "ALLOW" ? "continues" : outcome.decision === "BLOCK" ? "blocked" : "held"} /></span>)}</span>
        </div>)}
      </div>}
    </div>}

    {data.trace && <section><h3 style={{ marginBottom: 10 }}>How Privora decided</h3><Trace steps={data.trace} /></section>}

    {data.held_tasks.length > 0 && <section>
      <h3 style={{ marginBottom: 10 }}>Held requests</h3>
      <div className="list">{data.held_tasks.slice(0, 8).map(task => <button key={task.id} className="list-item" onClick={() => openTask(task.id)}>
        <span className="row"><span>{task.actor.name} · {task.resource.title}</span><span className="faint" style={{ fontSize: 12 }}>{ago(task.created_at, now)}</span></span>
      </button>)}</div>
    </section>}

    {data.review_candidates.length > 0 && <section>
      <h3 style={{ marginBottom: 6 }}>Sent under the earlier terms</h3>
      <p className="faint" style={{ fontSize: 13, marginBottom: 10 }}>{data.review_candidates.length} confidential documents were delivered while version {data.previous_version} applied. A change can’t recall them; they are listed for review.</p>
    </section>}

    {isCurrent && <section className="panel panel-pad" style={{ display: "grid", gap: 12 }}>
      <h3>Approve this version anyway?</h3>
      <p className="muted">Only if you have verified something the public terms don’t show, such as an enterprise agreement or an account setting that excludes your data.</p>
      {reviewing ? <>
        <textarea className="textarea" value={evidence} onChange={event => setEvidence(event.target.value)} placeholder="What did you verify? For example: our enterprise agreement section 4 excludes our content from training." />
        <div style={{ display: "flex", gap: 10 }}>
          <button className="btn primary" disabled={busy || evidence.trim().length < 10} onClick={() => void approve()}><ShieldCheck size={15} aria-hidden="true" />Approve version {data.version}</button>
          <button className="btn" onClick={() => setReviewing(false)}>Cancel</button>
        </div>
      </> : <div><button className="btn" onClick={() => setReviewing(true)}>Review and approve</button></div>}
    </section>}
    {message && <p className="message" role="status">{message}</p>}
  </article>;
}

function Stat({ value, label, tone }: { value: number; label: string; tone: "allow" | "hold" }) {
  return <div style={{ display: "grid", gap: 2 }}>
    <span className="num" style={{ fontSize: 28, fontWeight: 600, color: value ? `var(--${tone}-deep)` : "var(--ink-3)" }}>{value}</span>
    <span className="faint" style={{ fontSize: 13, maxWidth: 180 }}>{label}</span>
  </div>;
}

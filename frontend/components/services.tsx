"use client";

import { ExternalLink, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type Provider, type ServiceDetail } from "@/lib/api";
import { ago, reason, valueText } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { fetchProblem } from "./add-provider";
import { BlastRadius } from "./blast";
import { Empty, Pill } from "./ui";

const ORIGIN: Record<string, string> = {
  AUTO: "approved automatically: the terms meet every requirement",
  ADMIN_REVIEW: "approved by a reviewer",
  CARRIED_FORWARD: "carried forward: same meaning as an approved version",
};

export function ServicesView({ workspace, selected }: { workspace: string; selected?: string }) {
  const list = usePoll(signal => api<Provider[]>(workspace, "services", { signal }), 4000, workspace);
  const providers = list.data ?? [];
  const current = selected ?? providers.find(item => item.kind === "PROVIDER")?.id;
  const now = useNow();
  return <div className="view">
    <header className="page-head"><div><h1>Services</h1>
      <p>Each service’s published terms, as Privora last read them, checked against your organization’s rule.</p></div></header>
    {list.error && !list.data && <p className="message error">{list.error.message}</p>}
    <div className="split">
      <nav className="list" aria-label="Services">
        {providers.map(provider => <a key={provider.id} className="list-item" href={href(workspace, "services", provider.id)}
          aria-current={provider.id === current} style={{ textDecoration: "none", color: "inherit" }}>
          <span className="row"><strong>{provider.name}</strong>
            {provider.kind === "SOURCE" ? <span className="faint" style={{ fontSize: 12 }}>data source</span> : <Pill status={provider.status} label={provider.status === "APPROVED" ? "Approved" : provider.status === "REVIEW_REQUIRED" ? "Needs review" : "Pending"} />}</span>
          <small>{provider.category || "Internal"} · {provider.fetch_status === "INTERNAL" ? "no public policy" : `checked ${ago(provider.last_checked, now)}`}</small>
        </a>)}
      </nav>
      {current ? <ServicePanel key={current} workspace={workspace} id={current} /> : <div className="panel"><Empty title="No services yet" /></div>}
    </div>
  </div>;
}

function ReviewBox({ workspace, service, done }: { workspace: string; service: ServiceDetail; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [evidence, setEvidence] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const problems = service.dimensions.filter(dim => dim.check && dim.check !== "PASS");
  async function approve() {
    setBusy(true);
    setMessage("");
    try {
      await api(workspace, `services/${service.id}/review`, { body: { version: service.current_version, evidence } });
      setOpen(false);
      done();
    } catch (failure) { setMessage((failure as Error).message); } finally { setBusy(false); }
  }
  return <section className="panel panel-pad" style={{ display: "grid", gap: 12, background: "var(--surface-2)" }}>
    <h3>Review version {service.current_version}</h3>
    <p className="muted">{problems.length
      ? `As published, these terms don’t meet the rule on ${problems.map(dim => dim.label.toLowerCase()).join(", ")}. Approve only if your organization’s own agreement or account settings cover it.`
      : "The published terms meet every requirement. Confirm they apply to your organization’s account before approving."}</p>
    {open ? <>
      <textarea className="textarea" value={evidence} onChange={event => setEvidence(event.target.value)}
        placeholder="What did you verify? For example: our enterprise agreement (section 4) excludes our content from training and limits retention to 30 days." />
      <div style={{ display: "flex", gap: 10 }}>
        <button className="btn primary" disabled={busy || evidence.trim().length < 10} onClick={() => void approve()}>Approve version {service.current_version}</button>
        <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </> : <div><button className="btn" onClick={() => setOpen(true)}>Review and approve</button></div>}
    {message && <p className="message error" role="alert">{message}</p>}
  </section>;
}

function WithdrawBox({ workspace, service, done }: { workspace: string; service: ServiceDetail; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function withdraw() {
    setBusy(true);
    setMessage("");
    try {
      await api(workspace, `services/${service.id}/revoke`, { body: { reason: why.trim() } });
      setOpen(false);
      setWhy("");
      done();
    } catch (failure) { setMessage((failure as Error).message); } finally { setBusy(false); }
  }
  return <section className="panel panel-pad" style={{ display: "grid", gap: 12, background: "var(--surface-2)" }}>
    <h3>Withdraw the approval of version {service.current_version}</h3>
    <p className="muted">Confidential work to {service.name} waits again until someone re-approves; public work and other services carry on. Rewording the terms won’t silently restore it.</p>
    {open ? <>
      <textarea className="textarea" value={why} onChange={event => setWhy(event.target.value)} maxLength={2000}
        placeholder="Why? For example: our enterprise agreement lapsed and legal asked us to pause confidential work." aria-label="Reason for withdrawing" />
      <div style={{ display: "flex", gap: 10 }}>
        <button className="btn stop" disabled={busy || why.trim().length < 10} onClick={() => void withdraw()}>{busy ? "Withdrawing…" : "Withdraw approval"}</button>
        <button className="btn" onClick={() => setOpen(false)}>Keep it</button>
      </div>
    </> : <div><button className="btn" onClick={() => setOpen(true)}>Withdraw approval</button></div>}
    {message && <p className="message error" role="alert">{message}</p>}
  </section>;
}

function RemoveProvider({ workspace, id, name }: { workspace: string; id: string; name: string }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    setBusy(true);
    setError("");
    try {
      await api(workspace, `providers/${id}`, { method: "DELETE" });
      window.location.hash = href(workspace, "services");
    } catch (failure) { setError((failure as Error).message); setBusy(false); }
  }
  return <span style={{ display: "grid", gap: 6, justifyItems: "end" }}>
    {confirming ? <span style={{ display: "flex", gap: 8 }}>
      <button className="btn" onClick={() => setConfirming(false)} disabled={busy}>Keep</button>
      <button className="btn stop" onClick={() => void remove()} disabled={busy}>{busy ? "Removing…" : `Stop watching ${name}`}</button>
    </span> : <button className="btn stop" onClick={() => setConfirming(true)}><Trash2 size={14} aria-hidden="true" />Remove</button>}
    {confirming && <span className="faint" style={{ fontSize: 12, maxWidth: 280, textAlign: "right" }}>Its history stays in the audit. Adding the same address again resumes it.</span>}
    {error && <span className="message error" role="alert">{error}</span>}
  </span>;
}

function ServicePanel({ workspace, id }: { workspace: string; id: string }) {
  const { data, error, refresh } = usePoll(signal => api<ServiceDetail>(workspace, `services/${id}`, { signal }), 4000, workspace + id);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [showTerms, setShowTerms] = useState(false);
  const now = useNow();
  if (!data) return <div className="panel panel-pad">{error ? <p className="message error">{error.message}</p> : <p className="faint">Loading…</p>}</div>;

  async function fetchNow() {
    setBusy(true);
    try {
      const result = await api<{ status: string; changed: boolean }>(workspace, `services/${id}/refresh`, { body: {} });
      setNote(result.status !== "OK" ? `Couldn’t read the terms: ${fetchProblem(result.status)}.` : result.changed ? "A new version was found." : "No change since the last read.");
      refresh();
    } catch (failure) { setNote((failure as Error).message); } finally { setBusy(false); }
  }

  return <div className="panel panel-pad" style={{ display: "grid", gap: 26 }}>
    <div style={{ display: "flex", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
      <div style={{ display: "grid", gap: 6 }}>
        <h2 style={{ fontSize: 22 }}>{data.name}</h2>
        <span className="muted">{data.description || data.category}</span>
        {data.policy_url && <a href={data.policy_url} target="_blank" rel="noreferrer" className="mono" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
          {data.policy_url.replace(/^https:\/\//, "")} <ExternalLink size={12} aria-hidden="true" /></a>}
      </div>
      {data.policy_url && <div style={{ display: "grid", gap: 6, justifyItems: "end" }}>
        <button className="btn" onClick={() => void fetchNow()} disabled={busy}><RefreshCw size={14} aria-hidden="true" className={busy ? "spin" : ""} />{busy ? "Reading…" : "Read terms now"}</button>
        {data.fetch_status !== "OK" && <span className="faint" style={{ fontSize: 12, maxWidth: 280, textAlign: "right" }}>{data.fetch_status === "PENDING"
          ? "Not read yet" : `Last attempt failed: ${fetchProblem(data.fetch_status)}`}</span>}
        {data.added && <RemoveProvider workspace={workspace} id={data.id} name={data.name} />}
      </div>}
    </div>
    {note && <p className="message" role="status">{note}</p>}

    {data.kind === "PROVIDER" && <div style={{ display: "grid", gap: 4 }}>
      <span style={{ fontSize: 15 }}>Terms version {data.current_version ?? "—"} is <strong>{data.status === "APPROVED" ? "approved" : "not approved"}</strong></span>
      <span className="muted">{data.status === "APPROVED" ? ORIGIN[data.approval_origin ?? ""] ?? "approved" : reason(data.reason)}</span>
    </div>}

    {data.dimensions.length > 0 && <section>
      <h3 style={{ marginBottom: 6 }}>What the terms say about your data</h3>
      <div className="dims">{data.dimensions.map(dim => <div className="dim" key={dim.dimension}>
        <span className="muted">{dim.label}</span>
        <div>
          <span style={{ fontSize: 15 }}>{dim.status === "AMBIGUOUS" ? "Unclear wording" : valueText(dim.dimension, dim.value)}</span>
          {dim.status === "AMBIGUOUS" && dim.value && <span className="faint" style={{ display: "block", fontSize: 12 }}>Elsewhere it says: {valueText(dim.dimension, dim.value)}</span>}
          {(dim.quotes.length > 0 || dim.ambiguous.length > 0) && <details>
            <summary>Show the sentence{dim.quotes.length + dim.ambiguous.length > 1 ? "s" : ""}</summary>
            {dim.quotes.slice(0, 2).map(quote => <blockquote key={quote}>“{quote}”</blockquote>)}
            {dim.ambiguous.slice(0, 2).map(quote => <blockquote key={quote}>Unclear: “{quote}”</blockquote>)}
          </details>}
        </div>
        <Pill status={dim.check ?? dim.status} label={dim.check === "PASS" ? "Meets rule" : dim.check === "FAIL" ? "Breaks rule" : dim.check === "AMBIGUOUS" ? "Unclear" : dim.check === "MISSING" ? "Not stated" : "—"} />
      </div>)}</div>
    </section>}

    {data.changes.length > 0 && <section>
      <h3 style={{ marginBottom: 10 }}>History</h3>
      <div className="timeline">{data.changes.slice(0, 5).map(change => <HistoryRow key={change.id} workspace={workspace} change={change} now={now} />)}</div>
      {data.changes.length > 5 && <details className="history-more"><summary>{data.changes.length - 5} earlier versions</summary>
        <div className="timeline">{data.changes.slice(5).map(change => <HistoryRow key={change.id} workspace={workspace} change={change} now={now} />)}</div>
      </details>}
    </section>}

    {data.kind === "PROVIDER" && data.status !== "APPROVED" && data.current_version && data.fetch_status === "OK" &&
      <ReviewBox workspace={workspace} service={data} done={refresh} />}

    {data.kind === "PROVIDER" && data.status === "APPROVED" && data.approved_version === data.current_version &&
      <WithdrawBox workspace={workspace} service={data} done={refresh} />}

    {data.kind === "PROVIDER" && <BlastRadius workspace={workspace} serviceId={data.id} mode="service" />}

    {data.content && <section>
      <button className="btn" onClick={() => setShowTerms(value => !value)}>{showTerms ? "Hide" : "Show"} the full text Privora read</button>
      {showTerms && <pre className="panel panel-pad muted" style={{ whiteSpace: "pre-wrap", marginTop: 12, maxHeight: 420, overflowY: "auto", font: "13px/1.65 var(--font)" }}>{data.content}</pre>}
    </section>}
  </div>;
}

function HistoryRow({ workspace, change, now }: { workspace: string; change: ServiceDetail["changes"][number]; now: number }) {
  return <a className="tl" href={href(workspace, "changes", change.id)} style={{ textDecoration: "none", color: "inherit" }}>
    <span className="faint">{ago(change.observed_at, now)}</span>
    <i className={change.enforcement === "APPROVED" ? "allow" : "hold"} />
    <span>Version {change.version}{change.previous_version ? "" : " first read"}
      <span className="faint"> · {change.relevance === "UNRELATED" ? "wording only" : change.dimensions.map(item => item.dimension.replace("_", " ")).join(", ") || reason(change.reason)}</span></span>
  </a>;
}

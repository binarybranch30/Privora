"use client";

import { useState } from "react";
import { api, type RuleChangeResult, type RuleInput, type RuleVersion } from "@/lib/api";
import { valueText } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { Empty } from "./ui";
import { TypeText } from "./type-text";

const OPTIONS = {
  training: ["PROHIBITED", "OPT_IN", "OPT_OUT", "PERMITTED"],
  sharing: ["NONE", "SERVICE_PROVIDERS_ONLY", "PARTNERS", "SALE"],
  human_review: ["NONE", "ABUSE_ONLY", "PERMITTED"],
} as const;
const LABEL = { training: "AI training", sharing: "Sharing", human_review: "Human access" } as const;
type Dimension = keyof typeof OPTIONS;

export function RulesView({ workspace }: { workspace: string }) {
  const { data, error, refresh } = usePoll(signal => api<RuleVersion[]>(workspace, "rules", { signal }), 30000, workspace);
  const [editing, setEditing] = useState(false);
  const [result, setResult] = useState<RuleChangeResult>();
  const current = data?.find(rule => rule.current);
  return <div className="view">
    <header className="page-head"><div><h1><TypeText text="Rules" speed={70} delay={120} /></h1>
      <p>What your organization requires before confidential material may go to a service. Rules are versioned, so every past decision stays explainable.</p></div>
      {current && !editing && <button className="btn primary" onClick={() => { setEditing(true); setResult(undefined); }}>Edit rule</button>}
    </header>
    {error && !data && <p className="message error">{error.message}</p>}
    {result && <p className="message success" role="status" style={{ marginBottom: 18 }}>Version {result.version} is now in force. {result.approvals_withdrawn} approvals withdrawn, {result.providers_approved} services approved, {result.held_work_released} held requests released.</p>}
    {data && !current && <div className="panel"><Empty title="No rule configured" /></div>}
    {current && editing && <RuleEditor workspace={workspace} current={current} cancel={() => setEditing(false)}
      saved={changed => { setResult(changed); setEditing(false); refresh(); }} />}
    {current && !editing && <div className="panel panel-pad" style={{ display: "grid", gap: 22, maxWidth: 820 }}>
      <div style={{ display: "grid", gap: 6 }}>
        <span className="faint" style={{ fontSize: 13 }}>Version {current.version}{current.created_by === "dashboard" ? " · edited in the dashboard" : ""}</span>
        <p style={{ fontSize: 17, lineHeight: 1.55 }}>{current.summary}</p>
      </div>
      <dl className="facts" style={{ fontSize: 15 }}>
        <dt>AI training</dt><dd>{current.requirements.CONFIDENTIAL.training.map(value => valueText("training", value)).join(" or ")}</dd>
        <dt>Retention</dt><dd>at most {current.requirements.CONFIDENTIAL.retention_max_days} days</dd>
        <dt>Sharing</dt><dd>{current.requirements.CONFIDENTIAL.sharing.map(value => valueText("sharing", value)).join(" or ")}</dd>
        <dt>Human access</dt><dd>{current.requirements.CONFIDENTIAL.human_review.map(value => valueText("human_review", value)).join(" or ")}</dd>
        <dt>Public content</dt><dd>{current.requirements.PUBLIC.allow ? "may go to any registered service" : "may not be sent"}</dd>
      </dl>
      <p className="faint" style={{ fontSize: 13 }}>Unclear or missing wording never counts as meeting the rule. A reviewer can approve a specific version after verifying an agreement the public terms don’t show.</p>
    </div>}
    {data && data.length > 1 && <section className="section"><header><h2>Earlier versions</h2></header>
      {data.filter(rule => !rule.current).map(rule => <p key={rule.version} className="muted">
        Version {rule.version} · {new Date(rule.created_at).toLocaleDateString()}{rule.reason ? ` · “${rule.reason}”` : ""}</p>)}
    </section>}
  </div>;
}

function RuleEditor({ workspace, current, cancel, saved }: { workspace: string; current: RuleVersion; cancel: () => void; saved: (result: RuleChangeResult) => void }) {
  const start = current.requirements.CONFIDENTIAL;
  const [draft, setDraft] = useState<Omit<RuleInput, "reason" | "summary">>({ training: [...start.training], sharing: [...start.sharing],
    human_review: [...start.human_review], retention_max_days: start.retention_max_days, public_allowed: current.requirements.PUBLIC.allow });
  const [summary, setSummary] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const empty = (Object.keys(OPTIONS) as Dimension[]).find(dimension => draft[dimension].length === 0);
  const toggle = (dimension: Dimension, value: string) => setDraft(previous => ({ ...previous,
    [dimension]: previous[dimension].includes(value) ? previous[dimension].filter(item => item !== value) : [...previous[dimension], value] }));
  async function save() {
    setBusy(true);
    setMessage("");
    try { saved(await api<RuleChangeResult>(workspace, "rules", { body: { ...draft, summary: summary.trim(), reason: why.trim() } })); }
    catch (failure) { setMessage((failure as Error).message); } finally { setBusy(false); }
  }
  return <div className="panel panel-pad" style={{ display: "grid", gap: 20, maxWidth: 820 }}>
    <p className="muted">Saving creates version {current.version + 1}. Version {current.version} stays as it is, so decisions made under it remain explainable. Approvals are re-checked at once and held work is re-evaluated.</p>
    {(Object.keys(OPTIONS) as Dimension[]).map(dimension => <fieldset key={dimension} style={{ border: 0, padding: 0, margin: 0, display: "grid", gap: 8 }}>
      <legend style={{ marginBottom: 8 }}><strong>{LABEL[dimension]}</strong> <span className="faint">· accepted when the terms say</span></legend>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        {OPTIONS[dimension].map(value => <label key={value} style={{ display: "inline-flex", gap: 7, alignItems: "center", cursor: "pointer" }}>
          <input type="checkbox" checked={draft[dimension].includes(value)} onChange={() => toggle(dimension, value)} />{valueText(dimension, value)}
        </label>)}
      </div>
    </fieldset>)}
    <div style={{ display: "flex", gap: 28, flexWrap: "wrap", alignItems: "end" }}>
      <label style={{ display: "grid", gap: 6 }}><strong>Longest retention accepted (days)</strong>
        <input className="input" type="number" min={0} max={3650} value={draft.retention_max_days} style={{ width: 140 }}
          onChange={event => setDraft(previous => ({ ...previous, retention_max_days: Math.max(0, Math.min(3650, Number(event.target.value) || 0)) }))} /></label>
      <label style={{ display: "inline-flex", gap: 8, alignItems: "center", cursor: "pointer", paddingBottom: 10 }}>
        <input type="checkbox" checked={draft.public_allowed} onChange={() => setDraft(previous => ({ ...previous, public_allowed: !previous.public_allowed }))} />
        Public material may go to any registered service</label>
    </div>
    <label style={{ display: "grid", gap: 6 }}><strong>Summary <span className="faint" style={{ fontWeight: 400 }}>(optional, shown with decisions)</span></strong>
      <input className="input" value={summary} maxLength={500} onChange={event => setSummary(event.target.value)} placeholder={current.summary} /></label>
    <label style={{ display: "grid", gap: 6 }}><strong>Why are you changing it?</strong>
      <textarea className="textarea" value={why} maxLength={2000} onChange={event => setWhy(event.target.value)}
        placeholder="For example: legal now accepts providers that only share with their own sub-processors." /></label>
    {empty && <p className="message" role="status">Choose at least one accepted value for {LABEL[empty].toLowerCase()}.</p>}
    {message && <p className="message error" role="alert">{message}</p>}
    <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <button className="btn primary" disabled={busy || Boolean(empty) || why.trim().length < 10} onClick={() => void save()}>{busy ? "Saving…" : `Save as version ${current.version + 1}`}</button>
      <button className="btn" onClick={cancel}>Cancel</button>
      <span className="faint" style={{ fontSize: 12 }}>The reason needs at least 10 characters and is kept with the version.</span>
    </div>
  </div>;
}

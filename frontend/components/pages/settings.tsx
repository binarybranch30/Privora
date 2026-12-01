"use client";

import { AnimatePresence, motion } from "framer-motion";
import { History, Pencil } from "lucide-react";
import { useState } from "react";
import { api, type RuleChangeResult, type RuleInput, type RuleVersion, type WorkspaceInfo } from "@/lib/api";
import { ago, valueText } from "@/lib/format";
import { DEMO_MEMBERS, DEMO_NOTIFICATIONS } from "@/lib/demo";
import { useNow, usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";
import { Avatar, DemoTag, Empty, ErrorNotice, Loading, PageHead, Tabs } from "../kit";

const OPTIONS = {
  training: ["PROHIBITED", "OPT_IN", "OPT_OUT", "PERMITTED"],
  sharing: ["NONE", "SERVICE_PROVIDERS_ONLY", "PARTNERS", "SALE"],
  human_review: ["NONE", "ABUSE_ONLY", "PERMITTED"],
} as const;
const DIMENSION_LABEL = { training: "AI training", sharing: "Sharing", human_review: "Human access" } as const;
type Dim = keyof typeof OPTIONS;

function duration(seconds: number) {
  if (seconds % 86400 === 0) return `${seconds / 86400} ${seconds === 86400 ? "day" : "days"}`;
  if (seconds % 3600 === 0) return `${seconds / 3600} ${seconds === 3600 ? "hour" : "hours"}`;
  if (seconds % 60 === 0) return `${seconds / 60} minutes`;
  return `${seconds} seconds`;
}

export function SettingsPage() {
  const [tab, setTab] = useState<"rule" | "workspace" | "team">("rule");
  return <>
    <PageHead title="Settings">The rule Privora enforces, how this workspace watches providers, and who can make decisions.</PageHead>
    <Tabs label="Settings sections" value={tab} onChange={setTab} items={[{ id: "rule", label: "Rule" }, { id: "workspace", label: "Workspace" }, { id: "team", label: "Team & notifications" }]} />
    <AnimatePresence mode="wait">
      <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.2 }} className="stack" style={{ gap: 18 }}>
        {tab === "rule" && <RuleSection />}
        {tab === "workspace" && <WorkspaceSection />}
        {tab === "team" && <TeamSection />}
      </motion.div>
    </AnimatePresence>
  </>;
}

function RuleSection() {
  const { workspace, refresh } = useWorkspace();
  const rules = usePoll(signal => api<RuleVersion[]>(workspace, "rules", { signal }), 20000, workspace);
  const [editing, setEditing] = useState(false);
  const [result, setResult] = useState<RuleChangeResult>();
  const now = useNow(30000);
  const current = rules.data?.find(rule => rule.current);
  if (!rules.data) return <Loading rows={6} />;
  if (!current) return <div className="metal"><Empty title="No rule configured" /></div>;
  const c = current.requirements.CONFIDENTIAL;
  return <>
    {result && <div className="notice success" role="status">Rule version {result.version} is in force. {result.approvals_withdrawn} approvals withdrawn, {result.providers_approved} services approved, {result.held_work_released} held requests released.</div>}
    <section className="metal pad-l">
      <div className="between wrap" style={{ alignItems: "flex-start" }}>
        <div><span className="faint mono" style={{ fontSize: 11 }}>RULE · VERSION {current.version} · {current.created_by === "dashboard" ? "EDITED IN THE DASHBOARD" : "FROM THE REGISTRY"} · {ago(current.created_at, now).toUpperCase()}</span>
          <p style={{ fontSize: 16, lineHeight: 1.55, marginTop: 8, maxWidth: 680 }}>{current.summary}</p></div>
        {!editing && <button type="button" className="btn primary" onClick={() => { setEditing(true); setResult(undefined); }}><Pencil size={14} />Edit rule</button>}
      </div>
      {!editing ? <div className="dim-grid" style={{ marginTop: 18 }}>
        {(Object.keys(OPTIONS) as Dim[]).map(d => <div key={d} className="dim-cell">
          <span className="faint mono" style={{ fontSize: 11 }}>{DIMENSION_LABEL[d].toUpperCase()}</span>
          <strong>{c[d].map(v => valueText(d, v)).join(" or ")}</strong>
        </div>)}
        <div className="dim-cell"><span className="faint mono" style={{ fontSize: 11 }}>RETENTION</span><strong>at most {c.retention_max_days} days</strong></div>
        <div className="dim-cell"><span className="faint mono" style={{ fontSize: 11 }}>PUBLIC MATERIAL</span><strong>{current.requirements.PUBLIC.allow ? "may go to any registered service" : "may not be sent"}</strong></div>
      </div> : <RuleEditor current={current} onCancel={() => setEditing(false)} onSaved={r => { setResult(r); setEditing(false); void rules.refresh(); refresh(); }} />}
      <p className="faint" style={{ fontSize: 12.5, marginTop: 16 }}>Unclear or missing wording never counts as meeting the rule. Editing creates a new version; earlier versions never change, so every past decision stays explainable.</p>
    </section>
    <section className="metal pad">
      <div className="section-head"><span className="row"><History size={15} /><h2>Version history</h2></span></div>
      <ol className="versions">{rules.data.map(rule => <li key={rule.version} className={rule.current ? "current" : ""}>
        <span className="mono">v{rule.version}</span>
        <span style={{ minWidth: 0 }}><span style={{ display: "block", fontSize: 13 }}>{rule.summary}</span>
          <span className="faint" style={{ fontSize: 12 }}>{new Date(rule.created_at).toLocaleString()} · {rule.created_by ?? "registry"}{rule.reason ? ` · “${rule.reason}”` : ""}</span></span>
        {rule.current && <span className="state allow">In force</span>}
      </li>)}</ol>
    </section>
  </>;
}

function RuleEditor({ current, onCancel, onSaved }: { current: RuleVersion; onCancel: () => void; onSaved: (result: RuleChangeResult) => void }) {
  const { workspace } = useWorkspace();
  const c = current.requirements.CONFIDENTIAL;
  const [draft, setDraft] = useState<Omit<RuleInput, "reason" | "summary">>({ training: [...c.training], sharing: [...c.sharing], human_review: [...c.human_review],
    retention_max_days: c.retention_max_days, public_allowed: current.requirements.PUBLIC.allow });
  const [summary, setSummary] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error>();
  const toggle = (d: Dim, value: string) => setDraft(prev => ({ ...prev, [d]: prev[d].includes(value) ? prev[d].filter(v => v !== value) : [...prev[d], value] }));
  const empty = (Object.keys(OPTIONS) as Dim[]).find(d => draft[d].length === 0);
  async function save() {
    setBusy(true); setError(undefined);
    try { onSaved(await api<RuleChangeResult>(workspace, "rules", { body: { ...draft, summary: summary.trim(), reason: why.trim() } })); }
    catch (failure) { setError(failure as Error); } finally { setBusy(false); }
  }
  return <div className="stack" style={{ gap: 18, marginTop: 18 }}>
    {(Object.keys(OPTIONS) as Dim[]).map(d => <fieldset key={d} className="field">
      <legend className="label">{DIMENSION_LABEL[d]} <span className="faint">· accepted when the terms say</span></legend>
      <div className="row wrap">{OPTIONS[d].map(value => <button key={value} type="button" className="chip" aria-pressed={draft[d].includes(value)} onClick={() => toggle(d, value)}>{valueText(d, value)}</button>)}</div>
    </fieldset>)}
    <div className="row wrap" style={{ gap: 24 }}>
      <label className="field"><span className="label">Longest retention accepted (days)</span>
        <input className="input" type="number" min={0} max={3650} value={draft.retention_max_days} style={{ width: 140 }}
          onChange={event => setDraft(prev => ({ ...prev, retention_max_days: Math.max(0, Math.min(3650, Number(event.target.value) || 0)) }))} /></label>
      <label className="toggle-row" style={{ minWidth: 280 }}><span>Public material may go to any registered service</span>
        <button type="button" role="switch" aria-checked={draft.public_allowed} className="switch" onClick={() => setDraft(prev => ({ ...prev, public_allowed: !prev.public_allowed }))}><span /></button></label>
    </div>
    <label className="field"><span className="label">Summary <span className="faint">(optional, shown on decisions)</span></span>
      <input className="input" value={summary} maxLength={500} onChange={event => setSummary(event.target.value)} placeholder={current.summary} /></label>
    <label className="field"><span className="label">Why are you changing it?</span>
      <textarea className="input textarea" value={why} maxLength={2000} onChange={event => setWhy(event.target.value)} placeholder="For example: legal now accepts providers that only share with their own sub-processors." /></label>
    <ErrorNotice error={error} />
    {empty && <div className="notice warn">Pick at least one accepted value for {DIMENSION_LABEL[empty].toLowerCase()}.</div>}
    <div className="row wrap">
      <button type="button" className="btn primary" disabled={busy || Boolean(empty) || why.trim().length < 10} onClick={() => void save()}>{busy ? "Saving…" : `Save as version ${current.version + 1}`}</button>
      <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
      <span className="faint" style={{ fontSize: 12 }}>Approvals are re-checked at once and held work is re-evaluated against the new version.</span>
    </div>
  </div>;
}

function WorkspaceSection() {
  const { workspace } = useWorkspace();
  const info = usePoll(signal => api<WorkspaceInfo>(workspace, "workspace", { signal }), 30000, workspace);
  if (!info.data) return info.error ? <ErrorNotice error={info.error} /> : <Loading />;
  const w = info.data;
  return <section className="metal pad-l">
    <h2 style={{ marginBottom: 14 }}>{w.name}</h2>
    <dl className="facts">
      <dt>Workspace</dt><dd className="mono">{w.id}</dd>
      <dt>Environment</dt><dd>{w.environment === "production" ? "Production: real provider terms" : "Sandbox: fictional providers and data"}</dd>
      <dt>Approval</dt><dd>{w.auto_authorize ? "Automatic when terms clearly meet the rule; otherwise a reviewer decides" : "A reviewer approves every version"}</dd>
      <dt>Terms checked every</dt><dd>{duration(w.check_seconds)}</dd>
      <dt>Terms considered stale after</dt><dd>{duration(w.stale_seconds)}</dd>
      <dt>Held requests expire after</dt><dd>{duration(w.task_ttl_minutes * 60)}</dd>
    </dl>
    <p className="faint" style={{ fontSize: 12.5, marginTop: 16 }}>These come from the workspace configuration and environment file. Each workspace runs as its own instance with its own database and credentials; nothing here is shared with the other workspace.</p>
  </section>;
}

function TeamSection() {
  const [prefs, setPrefs] = useState<Record<string, boolean>>(() => Object.fromEntries(DEMO_NOTIFICATIONS.map(n => [n.id, n.on])));
  return <>
    <section className="metal pad">
      <div className="section-head"><span className="row"><h2>Members</h2><DemoTag /></span><button type="button" className="btn sm" disabled title="Not available yet">Invite</button></div>
      <p className="faint" style={{ fontSize: 12.5, marginBottom: 10 }}>Privora uses one administrator credential per workspace today. Named members and roles are shown as a demo.</p>
      <div className="health-list">{DEMO_MEMBERS.map(m => <div key={m.email} className="health-row">
        <Avatar name={m.name} />
        <span style={{ minWidth: 0, flex: 1 }}><span style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{m.name}</span><span className="faint mono" style={{ fontSize: 11.5 }}>{m.email}</span></span>
        <span className="chip" aria-hidden="true">{m.role}</span><span className="faint" style={{ fontSize: 12, width: 72, textAlign: "right" }}>{m.last}</span>
      </div>)}</div>
    </section>
    <section className="metal pad">
      <div className="section-head"><span className="row"><h2>Notifications</h2><DemoTag /></span></div>
      <p className="faint" style={{ fontSize: 12.5, marginBottom: 10 }}>Today a workspace can post one webhook when a policy change holds work (LIVE_ALERT_WEBHOOK). Per-person preferences are a demo and aren’t saved.</p>
      {DEMO_NOTIFICATIONS.map(n => <label key={n.id} className="toggle-row">
        <span><span style={{ display: "block" }}>{n.label}</span><span className="faint" style={{ fontSize: 12 }}>{n.detail}</span></span>
        <button type="button" role="switch" aria-checked={prefs[n.id]} className="switch" onClick={() => setPrefs(prev => ({ ...prev, [n.id]: !prev[n.id] }))}><span /></button>
      </label>)}
    </section>
  </>;
}

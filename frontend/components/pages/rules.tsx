"use client";

import { Pencil } from "lucide-react";
import { useState } from "react";
import { api, type Requirements, type RuleChangeResult, type RuleInput, type RuleVersion } from "@/lib/api";
import { dateTime, plural, ruleText, TOPIC, valueText } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";
import { Badge, Empty, ErrorText, Loading, PageHeader, Section } from "../ui";

const OPTIONS = {
  training: ["PROHIBITED", "OPT_IN", "OPT_OUT", "PERMITTED"],
  sharing: ["NONE", "SERVICE_PROVIDERS_ONLY", "PARTNERS", "SALE"],
  human_review: ["NONE", "ABUSE_ONLY", "PERMITTED"],
} as const;

export function RulesPage() {
  const { workspace, overview, info, refresh } = useWorkspace();
  const rules = usePoll(signal => api<RuleVersion[]>(workspace, "rules", { signal }), 15000, workspace);
  const [editing, setEditing] = useState(false);
  const [result, setResult] = useState<RuleChangeResult>();
  const current = rules.data?.find(r => r.current);
  const providerName = (id: string) => overview?.providers.find(p => p.id === id)?.name ?? id;

  return <>
    <PageHeader title="Rules & setup" description="The rule Privora enforces for every request, who may send what where, and how this workspace watches services." />

    <Section title="Your rule" description="Confidential documents may only go to a service whose current terms meet every line below. Unclear or missing wording never counts as meeting it."
      actions={current && !editing && <button type="button" className="btn" onClick={() => { setEditing(true); setResult(undefined); }}><Pencil size={14} />Change the rule</button>}>
      {!current ? <Loading /> : editing
        ? <RuleForm current={current.requirements} summary={current.summary} onCancel={() => setEditing(false)}
            onSaved={saved => { setResult(saved); setEditing(false); void rules.refresh(); refresh(); }} />
        : <>
          {current.summary && <p className="mb-3 text-[15px]">{current.summary}</p>}
          <table className="tbl rounded-md border border-line">
            <tbody>
              {(["training", "retention", "sharing", "human_review"] as const).map(name => <tr key={name}>
                <td className="w-48 font-medium">{TOPIC[name]}</td><td>{ruleText(name, current.requirements.CONFIDENTIAL)}</td>
              </tr>)}
              <tr><td className="font-medium">Public documents</td><td>{current.requirements.PUBLIC.allow ? "may go to any registered service, whatever its terms" : "may not be sent"}</td></tr>
            </tbody>
          </table>
          <p className="mt-2 text-xs text-muted">Version {current.version} · {current.created_by === "dashboard" ? "changed in the dashboard" : "from the workspace registry file"} · {dateTime(current.created_at)}</p>
        </>}
      {result && <p role="status" className="mt-3 text-[13px] text-ok">Rule version {result.version} is in force. {plural(result.approvals_withdrawn, "approval")} withdrawn, {plural(result.providers_approved, "service")} newly approved, {plural(result.held_work_released, "held request")} released.</p>}
    </Section>

    <Section title="Rule history" description="Rule versions never change after they're created, so every past decision stays explainable against the version it used." flush>
      {!rules.data ? <Loading /> : rules.data.length === 0 ? <Empty>No versions.</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Version</th><th>Created</th><th>By</th><th>Why</th></tr></thead>
          <tbody>{rules.data.map(rule => <tr key={rule.version}>
            <td className="font-medium">v{rule.version} {rule.current && <Badge tone="ok">In force</Badge>}</td>
            <td className="whitespace-nowrap text-muted">{dateTime(rule.created_at)}</td>
            <td className="text-muted">{rule.created_by === "dashboard" ? "Dashboard" : "Registry file"}</td>
            <td>{rule.reason || <span className="text-faint">—</span>}</td>
          </tr>)}</tbody>
        </table></div>}
    </Section>

    <Section title="Agents and what they may send" description={`Each agent has its own credential and may only send its registered documents to its registered services. Defined in workspaces/${workspace}.toml.`} flush>
      {!overview?.actors.length ? <Empty>No agents registered.</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Agent</th><th>Workflows</th><th className="text-right">Requests</th></tr></thead>
          <tbody>{overview.actors.map(actor => <tr key={actor.id}>
            <td><div className="font-medium">{actor.name}</div><div className="text-xs text-faint">{[actor.title, actor.department].filter(Boolean).join(" · ")}</div></td>
            <td>{actor.workflows.length ? actor.workflows.map(flow => <div key={flow.id}>{flow.name} <span className="text-muted">→ {providerName(flow.provider)}</span></div>) : <span className="text-faint">none</span>}</td>
            <td className="text-right tabular-nums text-muted">{Object.values(actor.tasks).reduce((a, b) => a + b, 0).toLocaleString()}</td>
          </tr>)}</tbody>
        </table></div>}
    </Section>

    {info && <Section title="Workspace settings" description={`Set in workspaces/${workspace}.toml; the instance reads them at start-up.`}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-[13px]">
        <dt className="text-muted">Environment</dt><dd>{info.environment === "sandbox" ? "Sandbox (fictional organisation)" : "Production"}</dd>
        <dt className="text-muted">Terms checked every</dt><dd>{info.check_seconds} seconds</dd>
        <dt className="text-muted">If a read fails</dt><dd>the last version read keeps deciding for {Math.round(info.stale_seconds / 60)} minutes, then confidential work is held</dd>
        <dt className="text-muted">Held requests expire after</dt><dd>{info.task_ttl_minutes} minutes</dd>
        <dt className="text-muted">Automatic approval</dt><dd>{info.auto_authorize ? "on: terms that meet every requirement are approved without a reviewer" : "off: every new version needs a reviewer"}</dd>
      </dl>
    </Section>}
  </>;
}

function RuleForm({ current, summary: initialSummary, onCancel, onSaved }: { current: Requirements; summary: string; onCancel: () => void; onSaved: (result: RuleChangeResult) => void }) {
  const { workspace } = useWorkspace();
  const [draft, setDraft] = useState({ ...current.CONFIDENTIAL, public_allowed: current.PUBLIC.allow });
  const [summary, setSummary] = useState(initialSummary);
  const [why, setWhy] = useState("");
  const action = useAction();
  const toggle = (name: keyof typeof OPTIONS, value: string) => setDraft(previous => {
    const list = previous[name] as string[];
    return { ...previous, [name]: list.includes(value) ? list.filter(item => item !== value) : [...list, value] };
  });
  const empty = (Object.keys(OPTIONS) as (keyof typeof OPTIONS)[]).find(name => (draft[name] as string[]).length === 0);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const body: RuleInput = { training: draft.training, retention_max_days: draft.retention_max_days, sharing: draft.sharing,
      human_review: draft.human_review, public_allowed: draft.public_allowed, summary, reason: why };
    const saved = await action.run(() => api<RuleChangeResult>(workspace, "rules", { body }));
    if (saved) onSaved(saved);
  }

  return <form onSubmit={event => void submit(event)} className="space-y-4 text-[13px]">
    <p className="text-muted">Saving creates a new rule version. Every service is re-checked at once: approvals that no longer meet it are withdrawn (reviewer approvals stay), and held work that now meets it is released.</p>
    <div className="grid gap-4 md:grid-cols-2">
      {(Object.keys(OPTIONS) as (keyof typeof OPTIONS)[]).map(name => <fieldset key={name} className="rounded-md border border-line p-3">
        <legend className="px-1 font-medium">{TOPIC[name]}: terms may say</legend>
        {OPTIONS[name].map(value => <label key={value} className="flex items-center gap-2 py-0.5">
          <input type="checkbox" checked={(draft[name] as string[]).includes(value)} onChange={() => toggle(name, value)} />{valueText(name, value)}
        </label>)}
      </fieldset>)}
      <fieldset className="rounded-md border border-line p-3">
        <legend className="px-1 font-medium">{TOPIC.retention}</legend>
        <label className="flex items-center gap-2">At most
          <input type="number" min={0} max={3650} className="input w-24" value={draft.retention_max_days}
            onChange={event => setDraft({ ...draft, retention_max_days: Math.max(0, Number(event.target.value) || 0) })} /> days</label>
      </fieldset>
      <fieldset className="rounded-md border border-line p-3">
        <legend className="px-1 font-medium">Public documents</legend>
        <label className="flex items-center gap-2"><input type="checkbox" checked={draft.public_allowed} onChange={event => setDraft({ ...draft, public_allowed: event.target.checked })} />
          may go to any registered service, whatever its terms</label>
      </fieldset>
    </div>
    <div><label className="label" htmlFor="summary">Summary in plain words (optional)</label>
      <textarea id="summary" className="textarea min-h-[60px]" value={summary} onChange={event => setSummary(event.target.value)} /></div>
    <div><label className="label" htmlFor="why">Why are you changing it? (recorded, at least 10 characters)</label>
      <input id="why" className="input" value={why} onChange={event => setWhy(event.target.value)} minLength={10} required placeholder="e.g. Legal now allows 60-day retention for support tickets." /></div>
    {empty && <p className="text-bad">Choose at least one option for {TOPIC[empty].toLowerCase()}.</p>}
    <ErrorText message={action.error} />
    <div className="flex gap-2">
      <button className="btn btn-primary" disabled={action.busy || Boolean(empty) || why.trim().length < 10}>{action.busy ? "Saving…" : "Save as a new version"}</button>
      <button type="button" className="btn" onClick={onCancel}>Cancel</button>
    </div>
  </form>;
}

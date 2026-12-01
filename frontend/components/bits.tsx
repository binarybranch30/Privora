"use client";

import { Check, CircleSlash, HelpCircle, Minus, Pause, Play } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, type DimensionState, type Provider, type Task } from "@/lib/api";
import { reason, shortValue, TOPIC, valueText } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { serviceState } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { Badge, Classification, Empty, ErrorText, RowLink, TaskStatus, When } from "./ui";

/** One topic of a service's terms against the rule: a mark plus the value the terms state. */
export function DimCell({ item, short }: { item?: DimensionState; short?: boolean }) {
  if (!item) return <span className="text-faint">—</span>;
  const unclear = item.status === "AMBIGUOUS" && item.value === null;
  const text = unclear ? "unclear" : short ? shortValue(item.dimension, item.value) : valueText(item.dimension, item.value);
  const [Icon, color, word] = item.check === "PASS" ? [Check, "text-ok", "meets the rule"]
    : item.check === "FAIL" ? [CircleSlash, "text-bad", "breaks the rule"]
    : item.check === "AMBIGUOUS" || item.check === "MISSING" ? [HelpCircle, "text-warn", "unclear or not stated"]
    : [Minus, "text-faint", "not checked"];
  return <span className={`inline-flex items-start gap-1 ${short ? "whitespace-nowrap" : ""} ${color}`} title={`${TOPIC[item.dimension]}: ${unclear ? "unclear wording" : valueText(item.dimension, item.value)} (${word})`}>
    <Icon size={14} className="mt-0.5 shrink-0" aria-hidden /><span className={item.check === "PASS" ? "text-fg" : ""}>{text}</span>
  </span>;
}

export function ServiceBadge({ service }: { service: Provider }) {
  const state = serviceState(service);
  return <Badge tone={state.tone} title={state.detail}>{state.label}</Badge>;
}

/** Requests as a plain table. Pass `live` to show that it refreshes on its own. */
export function RequestTable({ tasks, showService = true, empty = "No requests yet." }: { tasks: Task[]; showService?: boolean; empty?: string }) {
  const { base } = useWorkspace();
  if (!tasks.length) return <Empty>{empty}</Empty>;
  return <div className="overflow-x-auto"><table className="tbl">
    <thead><tr><th>When</th><th>Sent by</th><th>Document</th>{showService && <th>To service</th>}<th>Result</th><th>Why</th></tr></thead>
    <tbody>{tasks.map(task => <RowLink key={task.id} href={`${base}/requests/${task.id}`}>
      <td className="text-muted"><When at={task.updated_at} /></td>
      <td><div>{task.actor.name}</div><div className="text-xs text-faint">{task.workflow.name}</div></td>
      <td><div className="font-medium">{task.resource.title}</div><Classification value={task.resource.classification} /></td>
      {showService && <td>{task.provider.name}</td>}
      <td><TaskStatus status={task.status} /></td>
      <td className="max-w-[280px] text-muted">{reason(task.reason)}</td>
    </RowLink>)}</tbody>
  </table></div>;
}

/** Sandbox only: the fictional employees' everyday work. Enforcement runs whether or not this is on. */
export function TeamControl() {
  const { workspace, overview, refresh } = useWorkspace();
  const action = useAction();
  const [rate] = useState(30);
  if (!overview || overview.workspace.environment !== "sandbox") return null;
  const active = overview.workload.active;
  async function toggle() {
    await action.run(() => api(workspace, "workload/session", active ? { method: "DELETE" } : { body: { rate_per_min: rate } }));
    refresh();
  }
  return <div className="flex flex-col items-end">
    <button type="button" className={`btn ${active ? "" : "btn-primary"}`} onClick={() => void toggle()} disabled={action.busy}>
      {active ? <><Pause size={14} />Pause the team</> : <><Play size={14} />Start the team</>}
    </button>
    <span className="mt-1 text-xs text-muted">{active
      ? <>8 employees working · ~{overview.workload.rate_per_min}/min · since <When at={overview.workload.started_at} /></>
      : "The 8 employees are idle. Enforcement is on either way."}</span>
    <ErrorText message={action.error} />
  </div>;
}

export function ServiceLink({ id, name }: { id: string; name: string }) {
  const { base } = useWorkspace();
  return <Link href={`${base}/services/${id}`} className="link">{name}</Link>;
}

/** Approve a service's current version with written evidence. Used from a change and from the service page. */
export function ApproveForm({ serviceId, version, onDone, id = "evidence" }: { serviceId: string; version: number; onDone: (message: string) => void; id?: string }) {
  const { workspace } = useWorkspace();
  const [evidence, setEvidence] = useState("");
  const action = useAction();
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (await action.run(() => api(workspace, `services/${serviceId}/review`, { body: { version, evidence } }))) {
      setEvidence(""); onDone(`Version ${version} approved. Held requests resume now.`);
    }
  }
  return <form onSubmit={event => void submit(event)}>
    <label className="label" htmlFor={id}>Evidence (recorded with the approval)</label>
    <textarea id={id} className="textarea" value={evidence} onChange={event => setEvidence(event.target.value)} minLength={10} required
      placeholder="e.g. Enterprise agreement §4.2 (signed 12 Oct) excludes our content from model training." />
    <ErrorText message={action.error} />
    <button className="btn btn-primary mt-2" disabled={action.busy || evidence.trim().length < 10}>{action.busy ? "Approving…" : `Approve version ${version}`}</button>
  </form>;
}

"use client";

import { Download } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Fragment, useMemo, useState } from "react";
import { api, type Task, type TaskDetail } from "@/lib/api";
import { ago, clock, reason, STATUS_LABEL, tone } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { path, useWorkspace } from "@/lib/workspace";
import { ActivityField } from "../three/activity-field";
import { Avatar, Classification, Drawer, Empty, ErrorNotice, Loading, PageHead, State, Trace } from "../kit";

const OUTCOMES = [
  { id: "", label: "All" },
  { id: "DELIVERED", label: "Delivered" },
  { id: "WAITING_POLICY", label: "Held" },
  { id: "BLOCKED", label: "Blocked" },
  { id: "EXPIRED,CANCELLED,FAILED,INTERRUPTED", label: "Ended" },
] as const;

export function ActivityPage() {
  const { workspace, overview } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const selected = params.get("id") ?? undefined;
  const [status, setStatus] = useState("");
  const [provider, setProvider] = useState("");
  const [actor, setActor] = useState(params.get("actor") ?? "");
  const now = useNow(5000);
  const query = new URLSearchParams({ limit: "120", ...(status && { status }), ...(provider && { provider }), ...(actor && { actor }) }).toString();
  const tasks = usePoll(signal => api<Task[]>(workspace, `tasks?${query}`, { signal }), 4000, workspace + query);
  const open = (id: string) => router.push(`${path(workspace, "activity", id)}${actor ? `&actor=${encodeURIComponent(actor)}` : ""}`);

  const days = useMemo(() => {
    const groups = new Map<string, Task[]>();
    for (const task of tasks.data ?? []) {
      const key = new Date(task.updated_at).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
      groups.set(key, [...(groups.get(key) ?? []), task]);
    }
    return [...groups.entries()];
  }, [tasks.data]);

  return <>
    <PageHead title="Activity & Audit" actions={<>
      <a className="btn sm" href={`/api/ws/${workspace}/audit/export?format=csv`} download><Download size={14} />CSV</a>
      <a className="btn sm" href={`/api/ws/${workspace}/audit/export?format=json`} download><Download size={14} />JSON with history</a>
    </>}>
      Every request an agent sent through Privora, what was decided and why. Each decision records the policy version and rule version it used, so it stays explainable after either changes.
    </PageHead>

    <section className="stage field-stage" aria-label="Requests in time">
      {tasks.data && tasks.data.length > 0 ? <ActivityField tasks={tasks.data} onSelect={open} /> : <Empty title={tasks.data ? "No requests match" : "Loading…"} />}
      <div className="field-axes faint mono" aria-hidden="true"><span>← OLDER</span><span>TIME</span><span>NOW →</span></div>
    </section>

    <div className="between wrap">
      <div className="row wrap">{OUTCOMES.map(o => <button key={o.id} type="button" className="chip" aria-pressed={status === o.id} onClick={() => setStatus(o.id)}>{o.label}</button>)}</div>
      <div className="row wrap">
        <select className="input select" value={provider} onChange={event => setProvider(event.target.value)} aria-label="Service">
          <option value="">All services</option>
          {(overview?.providers ?? []).filter(p => p.kind === "PROVIDER").map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select className="input select" value={actor} onChange={event => setActor(event.target.value)} aria-label="Agent">
          <option value="">All agents</option>
          {(overview?.actors ?? []).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </div>
    </div>
    <ErrorNotice error={tasks.error} />

    {!tasks.data ? <Loading rows={8} /> : tasks.data.length === 0 ? <div className="metal"><Empty title="No requests match these filters" /></div>
      : <div className="metal audit">
        {days.map(([day, list]) => <Fragment key={day}>
          <div className="audit-day mono faint">{day.toUpperCase()} · {list.length}</div>
          {list.map(task => <button key={task.id} type="button" className="audit-row" onClick={() => open(task.id)} aria-current={task.id === selected}>
            <span className="mono faint audit-time">{clock(task.updated_at)}</span>
            <span className={`audit-mark ${tone(task.status)}`} />
            <span className="audit-main">
              <span className="row" style={{ gap: 8, minWidth: 0 }}><span className="ellipsis" style={{ fontWeight: 600 }}>{task.resource.title}</span><Classification value={task.resource.classification} /></span>
              <span className="faint ellipsis" style={{ fontSize: 12 }}>{task.actor.name} → {task.provider.name}{task.reason && task.status !== "DELIVERED" ? ` · ${reason(task.reason)}` : ""}</span>
            </span>
            <span className="mono faint audit-ver">{task.policy_version ? `terms v${task.policy_version}` : ""}{task.rule_version ? ` · rule v${task.rule_version}` : ""}</span>
            <State status={task.status} />
          </button>)}
        </Fragment>)}
        {tasks.data.length === 120 && <p className="faint" style={{ fontSize: 12, padding: "12px 18px" }}>Showing the latest 120. The exports include up to the audit limit.</p>}
      </div>}

    <TaskInspector id={selected} now={now} onClose={() => router.push(path(workspace, "activity"))} />
  </>;
}

function TaskInspector({ id, now, onClose }: { id?: string; now: number; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const detail = usePoll(signal => id ? api<TaskDetail>(workspace, `tasks/${id}`, { signal }) : Promise.resolve(undefined), 2500, workspace + (id ?? ""));
  const data = detail.data && detail.data.id === id ? detail.data : undefined;
  const decision = data ? [...data.events].reverse().find(event => event.trace) : undefined;
  return <Drawer open={Boolean(id)} onClose={onClose} label="Request details" title={data ? data.resource.title : detail.error ? "Couldn’t load this request" : "Loading…"}
    subtitle={data ? `${data.actor.name} → ${data.provider.name} · ${data.workflow.name}` : undefined}>
    {!data ? (detail.error ? <ErrorNotice error={detail.error} /> : <Loading />) : <div className="stack" style={{ gap: 22 }}>
      <div className="row wrap"><State status={data.status} /><Classification value={data.resource.classification} /><span className="mono faint">{data.id.slice(0, 12)}</span></div>
      {data.reason && <p>{reason(data.reason)}.{data.status === "WAITING_POLICY" && " It’s kept safely and continues on its own once the terms meet the rule again, or when a reviewer approves them."}</p>}
      <dl className="facts">
        <dt>Requested</dt><dd>{ago(data.created_at, now)}</dd>
        <dt>Terms version</dt><dd className="mono">{data.policy_version ? `v${data.policy_version}` : "—"}{data.policy_change_id && <> · <Link className="link" href={`${path(workspace, "policies", data.provider.id)}&change=${data.policy_change_id}`}>the change</Link></>}</dd>
        <dt>Rule version</dt><dd className="mono">{data.rule_version ? `v${data.rule_version}` : "—"}</dd>
        <dt>Attempts</dt><dd className="mono">{data.attempts}</dd>
        {data.delivery && <><dt>Handled by</dt><dd>{data.delivery.handled_by}{data.delivery.left_this_machine ? "" : " (on this machine)"}</dd></>}
      </dl>
      {decision?.trace && <section><h3 style={{ marginBottom: 10 }}>Why Privora decided this</h3><Trace steps={decision.trace} /></section>}
      {data.receipt && <section className="receipt">
        <h3>Receiver receipt</h3>
        <span className="faint" style={{ fontSize: 12.5 }}>Recorded by {data.receipt.receiver ?? "the receiver"} · {data.receipt.byte_count ?? "?"} bytes · {clock(data.receipt.received_at)}</span>
        {data.receipt.result && <pre className="mono receipt-body">{JSON.stringify(data.receipt.result, null, 2).slice(0, 1600)}</pre>}
      </section>}
      <section>
        <h3 style={{ marginBottom: 10 }}>History</h3>
        <ol className="history">{data.events.map(event => <li key={event.id}>
          <span className="mono faint">{clock(event.at)}</span><span className={`audit-mark ${tone(event.status)}`} />
          <span>{STATUS_LABEL[event.status] ?? event.status}{event.reason && event.status !== "QUEUED" && <span className="faint"> · {reason(event.reason)}</span>}</span>
        </li>)}</ol>
      </section>
      <div className="row"><Avatar name={data.actor.name} size={22} /><span className="faint" style={{ fontSize: 12 }}>{data.actor.department}</span></div>
    </div>}
  </Drawer>;
}

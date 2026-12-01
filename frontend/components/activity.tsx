"use client";

import { useState } from "react";
import { api, type Task } from "@/lib/api";
import { ago, reason } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { Avatar, Classification, Empty, Pill } from "./ui";

const FILTERS = [
  { id: "", label: "Everything" },
  { id: "DELIVERED", label: "Delivered" },
  { id: "WAITING_POLICY", label: "Held" },
  { id: "BLOCKED,EXPIRED,INTERRUPTED,FAILED,CANCELLED", label: "Stopped" },
];

export function ActivityView({ workspace, openTask }: { workspace: string; openTask: (id: string) => void }) {
  const [filter, setFilter] = useState("");
  const { data, error } = usePoll(signal => api<Task[]>(workspace, `tasks?limit=100${filter ? "&status=" + filter : ""}`, { signal }), 2000, workspace + filter);
  const now = useNow();
  return <div className="view">
    <header className="page-head"><div><h1>Activity</h1>
      <p>Every request that reached the gateway, what Privora decided, and what the service returned.</p></div>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <a className="btn" href={`/api/ws/${workspace}/audit/export?format=csv`} download>Export CSV</a>
      <a className="btn" href={`/api/ws/${workspace}/audit/export?format=json`} download title="Includes every task's history and decision traces">Export JSON</a>
      <div role="tablist" aria-label="Filter activity" className="segmented">
        {FILTERS.map(item => <button key={item.id} role="tab" aria-selected={filter === item.id}
          onClick={() => setFilter(item.id)}>{item.label}</button>)}
      </div>
      </div>
    </header>
    {error && !data && <p className="message error">{error.message}</p>}
    {data && data.length === 0 && <div className="panel"><Empty title="Nothing here yet" /></div>}
    {data && data.length > 0 && <table className="table">
      <thead><tr><th>Who</th><th>Document</th><th className="hide-sm">Service</th><th>Outcome</th><th className="hide-sm">Result</th><th className="hide-sm" style={{ textAlign: "right" }}>When</th></tr></thead>
      <tbody>{data.map(task => <tr key={task.id + task.status} className="enter" onClick={() => openTask(task.id)}>
        <td><span className="who"><Avatar name={task.actor.name} /><span>{task.actor.name}</span></span></td>
        <td><span style={{ display: "grid", gap: 3 }}>{task.resource.title}<span><Classification value={task.resource.classification} /></span></span></td>
        <td className="hide-sm">{task.provider.name}</td>
        <td><span style={{ display: "grid", gap: 4, justifyItems: "start" }}><Pill status={task.status} />
          {task.status !== "DELIVERED" && task.reason && <span className="faint" style={{ fontSize: 12 }}>{reason(task.reason)}</span>}</span></td>
        <td className="hide-sm muted">{summary(task)}</td>
        <td className="hide-sm faint num" style={{ textAlign: "right" }}>{ago(task.updated_at, now)}</td>
      </tr>)}</tbody>
    </table>}
  </div>;
}

function summary(task: Task) {
  const result = task.receipt?.result as Record<string, unknown> | undefined;
  if (!result) return "";
  switch (result.kind) {
    case "code_review": { const s = result.summary as Record<string, number>; return `${s.high} high, ${s.medium} medium findings`; }
    case "invoice": return `${result.currency} ${(result.totals as Record<string, string>).total ?? "?"} · ${result.status}`;
    case "ticket": return `${String(result.category).replace("_", " ")} · ${result.priority}`;
    case "contract": return String(result.recommendation);
    case "summary": return `${(result.action_items as unknown[]).length} action items`;
    default: return "";
  }
}

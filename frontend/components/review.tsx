"use client";

import { api, type Task } from "@/lib/api";
import { ago, reason } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { Avatar, Classification, Empty, HoldMeter, ServiceRoute } from "./ui";
import { TypeText } from "./type-text";

export function ReviewView({ workspace, openTask }: { workspace: string; openTask: (id: string) => void }) {
  const { data, error } = usePoll(signal => api<Task[]>(workspace, "tasks?status=WAITING_POLICY&limit=200", { signal }), 2000, workspace);
  const now = useNow();
  const groups = new Map<string, Task[]>();
  for (const task of data ?? []) {
    const key = `${task.provider.id}|${task.reason}|${task.policy_change_id ?? ""}`;
    groups.set(key, [...(groups.get(key) ?? []), task]);
  }
  return <div className="view">
    <header className="page-head"><div><h1><TypeText text="Review queue" speed={70} delay={120} /></h1>
      <p>Work Privora is holding because a service’s current terms don’t meet the rule. Nothing here is lost: it continues as soon as the terms are acceptable again, or once you approve them after checking.</p></div></header>
    {error && !data && <p className="message error">{error.message}</p>}
    {data && data.length === 0 && <div className="panel"><Empty title="Nothing is waiting">When a provider’s terms change in a way your rule doesn’t allow, the affected requests wait here.</Empty></div>}
    <div style={{ display: "grid", gap: 18 }}>
      {[...groups.values()].map(tasks => {
        const first = tasks[0];
        return <section key={first.id} className="panel panel-pad spot" style={{ display: "grid", gap: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
            <div style={{ display: "grid", gap: 4 }}>
              <h2>{tasks.length} {tasks.length === 1 ? "request" : "requests"} for {first.provider.name}</h2>
              <span className="muted">{reason(first.reason)}</span>
            </div>
            {first.policy_change_id && <a className="btn primary" href={href(workspace, "changes", first.policy_change_id)}>See the change and decide</a>}
          </div>
          <div className="list">{tasks.slice(0, 6).map(task => <button key={task.id} className="list-item" onClick={() => openTask(task.id)}>
            <span className="row"><span style={{ display: "flex", gap: 10, alignItems: "center" }}><Avatar name={task.actor.name} />{task.actor.name} · {task.resource.title}</span>
              <span style={{ display: "flex", gap: 10, alignItems: "center" }}><Classification value={task.resource.classification} /><span className="faint num" style={{ fontSize: 12 }}>{ago(task.created_at, now)}</span></span></span>
            {task.rerouted_from && <small><ServiceRoute task={task} /></small>}
            <HoldMeter hold={task.hold} now={now} />
          </button>)}</div>
          {tasks.length > 6 && <span className="faint" style={{ fontSize: 13 }}>and {tasks.length - 6} more</span>}
        </section>;
      })}
    </div>
  </div>;
}

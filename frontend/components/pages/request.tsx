"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type TaskDetail } from "@/lib/api";
import { dateTime, reason, STATUS_LABEL } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";
import { Badge, Classification, Collapsible, ErrorText, Loading, PageHeader, Section, TaskStatus, taskTone, Trace, When } from "../ui";

function summary(task: TaskDetail) {
  const doc = task.resource.classification === "CONFIDENTIAL" ? "confidential document" : "public document";
  switch (task.status) {
    case "DELIVERED": return `Privora allowed this ${doc} and ${task.provider.name} confirmed receiving it.`;
    case "WAITING_POLICY": return `Privora is holding this ${doc}: ${reason(task.reason).toLowerCase()}. It hasn't been sent, and resumes on its own if ${task.provider.name}'s terms meet the rule again or a reviewer approves them.`;
    case "BLOCKED": return `Privora refused this ${doc}: ${reason(task.reason).toLowerCase()}.`;
    case "CANCELLED": return "A reviewer cancelled this request. It was never sent.";
    case "EXPIRED": return "This request waited longer than the workspace allows and expired without being sent.";
    case "INTERRUPTED": return "Privora was interrupted while delivering this request. Whether it arrived is unknown, so it is never resent.";
    case "QUEUED": case "RUNNING": return "Waiting for its turn to be checked and sent.";
    default: return reason(task.reason);
  }
}

export function RequestPage() {
  const { id } = useParams<{ id: string }>();
  const { workspace, base } = useWorkspace();
  const detail = usePoll(signal => api<TaskDetail>(workspace, `tasks/${id}`, { signal }), 4000, `${workspace}:${id}`);
  const cancel = useAction();
  const task = detail.data;
  if (detail.error && !task) return <><PageHeader title="Request" back={{ href: `${base}/requests`, label: "Requests" }} /><ErrorText message={detail.error.message} /></>;
  if (!task) return <Loading />;

  const decided = [...task.events].reverse().find(event => event.trace?.length);
  const tone = taskTone(task.status);
  const canCancel = task.status === "QUEUED" || task.status === "WAITING_POLICY";

  return <>
    <PageHeader back={{ href: `${base}/requests`, label: "Requests" }}
      title={<span className="flex flex-wrap items-center gap-2">{task.resource.title} → {task.provider.name} <TaskStatus status={task.status} /></span>}
      description={<>Sent by {task.actor.name} ({task.actor.department}) · {task.workflow.name}</>}
      actions={canCancel && <button type="button" className="btn btn-danger" disabled={cancel.busy}
        onClick={async () => { if (await cancel.run(() => api(workspace, `tasks/${task.id}/cancel`, { method: "POST" }))) void detail.refresh(); }}>Cancel request</button>} />
    <ErrorText message={cancel.error} />

    <section className={`card mb-5 border-l-4 p-4 tint-${tone === "info" ? "neutral" : tone} ${tone === "ok" ? "border-l-ok" : tone === "warn" ? "border-l-warn" : tone === "bad" ? "border-l-bad" : "border-l-line-strong"}`}>
      <p className="text-[15px]">{summary(task)}</p>
      {task.policy_change_id && <p className="mt-2 text-[13px]"><Link className="link" href={`${base}/changes/${task.policy_change_id}`}>See the policy change that caused this →</Link></p>}
    </section>

    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="min-w-0">
        {decided?.trace && <Section title="Why" description={`Every check Privora made for this decision (${dateTime(decided.at)}), against ${task.provider.name}'s terms version ${decided.policy_version ?? "—"} and rule version ${decided.rule_version ?? "—"}.`}>
          <Trace steps={decided.trace} />
        </Section>}
        <Section title="Timeline" flush>
          <ol className="divide-y divide-line">{task.events.map(event => <li key={event.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-4 py-2.5 text-[13px]">
            <span className="w-36 shrink-0 text-muted">{dateTime(event.at)}</span>
            <Badge tone={taskTone(event.status === "ADMITTED" || event.status === "RESUMED" ? "DELIVERED" : event.status)}>{STATUS_LABEL[event.status] ?? event.status}</Badge>
            <span className="text-muted">{reason(event.reason)}</span>
          </li>)}</ol>
        </Section>
        {task.receipt && <Collapsible summary="What the receiving service returned (its receipt)">
          <p className="mb-2 text-[13px] text-muted">Written by {task.receipt.receiver ?? task.provider.name} itself, not by Privora{task.receipt.byte_count !== null && <>, for {task.receipt.byte_count.toLocaleString()} bytes</>}.</p>
          <pre className="max-h-[420px] overflow-auto rounded-md bg-subtle p-3 font-mono text-xs whitespace-pre-wrap">{JSON.stringify(task.receipt.result, null, 2)}</pre>
        </Collapsible>}
      </div>
      <Section title="Details">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
          <Row label="Document">{task.resource.title} <Classification value={task.resource.classification} /></Row>
          <Row label="Service"><Link className="link" href={`${base}/services/${task.provider.id}`}>{task.provider.name}</Link></Row>
          <Row label="Sent by">{task.actor.name}</Row>
          <Row label="Workflow">{task.workflow.name}</Row>
          <Row label="Requested"><When at={task.created_at} /></Row>
          {task.delivered_at && <Row label="Delivered"><When at={task.delivered_at} /></Row>}
          {task.delivery && <Row label="Processed by">{task.delivery.handled_by}{task.delivery.left_this_machine ? " (left this machine)" : " (on this machine)"}</Row>}
          {task.expires_at && canCancel && <Row label="Expires"><When at={task.expires_at} /></Row>}
          <Row label="Terms version">{task.policy_version ?? "—"}</Row>
          <Row label="Rule version">{task.rule_version ?? "—"}</Row>
          <Row label="Attempts">{task.attempts}</Row>
          <Row label="Request ID"><span className="font-mono text-xs break-all">{task.id}</span></Row>
        </dl>
      </Section>
    </div>
  </>;
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <><dt className="text-muted">{label}</dt><dd className="min-w-0">{children}</dd></>;
}

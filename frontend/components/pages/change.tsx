"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { api, type ChangeDetail } from "@/lib/api";
import { dateTime, plural, reason, ruleText, TOPIC, valueText, wordDiff } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { isOpen, pastTense, verdict } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { ActivityChart, useActivity } from "../activity";
import { ApproveForm, DimCell } from "../bits";
import { Badge, Classification, Collapsible, Dialog, ErrorText, Loading, PageHeader, RowLink, Section, Trace, When } from "../ui";

const OUTCOME: Record<string, { word: string; tone: "ok" | "warn" | "bad" }> = {
  ALLOW: { word: "Continues", tone: "ok" }, REVIEW_REQUIRED: { word: "Held", tone: "warn" }, BLOCK: { word: "Blocked", tone: "bad" },
};

export function ChangePage() {
  const { id } = useParams<{ id: string }>();
  const { workspace, base, overview, info, refresh: refreshWorkspace } = useWorkspace();
  const change = usePoll(signal => api<ChangeDetail>(workspace, `changes/${id}`, { signal }), 3000, `${workspace}:${id}`);
  const data = change.data;
  const activity = useActivity(data?.service_id, 60, Boolean(data));
  if (change.error && !data) return <><PageHeader title="Policy change" back={{ href: `${base}/changes`, label: "Policy changes" }} /><ErrorText message={change.error.message} /></>;
  if (!data) return <Loading />;

  const v = verdict(data);
  const open = isOpen(data);
  const service = overview?.providers.find(p => p.id === data.service_id);
  const requirements = info?.rule.requirements && "CONFIDENTIAL" in info.rule.requirements ? info.rule.requirements.CONFIDENTIAL : undefined;
  const sameServiceDelivered = data.after_observation.DELIVERED ?? 0;
  const refresh = () => { void change.refresh(); refreshWorkspace(); };

  return <>
    <PageHeader back={{ href: `${base}/changes`, label: "Policy changes" }}
      title={data.previous_version !== null ? `${data.service} changed its terms` : `${data.service}: first reading`}
      description={<>Version {data.previous_version !== null ? `${data.previous_version} → ${data.version}` : data.version} · observed {dateTime(data.observed_at)} · checked against {data.rule} · <Link className="link" href={`${base}/services/${data.service_id}`}>open service</Link></>} />

    <section className={`card mb-5 border-l-4 p-4 tint-${open ? v.tone : data.is_current && data.service_status === "APPROVED" ? "ok" : "neutral"} ${v.tone === "bad" ? "border-l-bad" : v.tone === "warn" ? "border-l-warn" : v.tone === "ok" ? "border-l-ok" : "border-l-line-strong"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={v.tone}>{v.label}</Badge>
        {open ? <Badge tone="warn">Open</Badge> : data.is_current ? <Badge tone="ok">{data.service_status === "APPROVED" ? "Resolved" : "Current"}</Badge> : <Badge tone="neutral">Superseded by a newer version</Badge>}
      </div>
      <p className="mt-2 text-[15px]">{open ? v.sentence : pastTense(v.sentence)}</p>
      {data.is_current && !open && service?.status === "APPROVED" && v.tone !== "ok" && v.tone !== "neutral" && <p className="mt-1 text-[13px] text-ok">
        {service.approval_origin === "ADMIN_REVIEW" ? `Resolved: a reviewer approved version ${data.version} with written evidence, so confidential work flows again.` : "Resolved: the service's terms meet your rule again."}</p>}
      {data.previous_version !== null && data.relevance !== "UNRELATED" && <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Impact label={`Held now (to ${data.service})`} value={data.held} tone={data.held ? "warn" : undefined} />
        <Impact label={`Delivered to ${data.service} since`} value={sameServiceDelivered} hint="Public documents keep flowing to the same service." />
        <Impact label="Delivered to other services since" value={data.delivered_elsewhere} hint="Other services are unaffected." />
        <Impact label="Sent under the old terms" value={data.review_candidates.length} hint="Confidential documents delivered under the previous version. Shown below for review." />
      </div>}
    </section>

    <ActivityChart data={activity.data} title={`Requests to ${data.service}, per minute`}
      description={`The last hour of decisions for ${data.service} only. The dashed line marks when Privora read the new terms.`} />

    {open && service && <Decide serviceId={data.service_id} serviceName={data.service} version={data.version!} held={data.held} changeId={data.id} onDone={refresh} />}

    {data.dimensions.length > 0 && <Section title="What changed for your data" description="Read by fixed rules from the exact sentences; no AI model takes part in the decision." flush>
      <div className="overflow-x-auto"><table className="tbl">
        <thead><tr><th>Topic</th><th>Before</th><th>Now</th><th>Your rule (confidential)</th>{data.is_current && <th>Result</th>}</tr></thead>
        <tbody>{data.dimensions.map(item => {
          const current = service?.dimensions.find(d => d.dimension === item.dimension);
          return <tr key={item.dimension}>
            <td className="font-medium whitespace-nowrap">{TOPIC[item.dimension]}</td>
            <td>{item.before ? <><div>{readingText(item.dimension, item.before)}</div>{item.before.quotes[0] && <blockquote className="quote mt-1">“{item.before.quotes[0]}”</blockquote>}</> : <span className="text-faint">—</span>}</td>
            <td><div className="font-medium">{readingText(item.dimension, item.after)}</div>{(item.after.quotes[0] ?? item.after.ambiguous[0]) && <blockquote className="quote mt-1">“{item.after.quotes[0] ?? item.after.ambiguous[0]}”</blockquote>}</td>
            <td className="text-muted">{ruleText(item.dimension, requirements)}</td>
            {data.is_current && <td>{current ? <DimCell item={current} /> : "—"}</td>}
          </tr>;
        })}</tbody>
      </table></div>
    </Section>}

    {data.passages.length > 0 && <Section title="Exact wording that changed" description="Removed words are struck through on the left; added words are highlighted on the right.">
      <div className="space-y-4">{data.passages.map((passage, index) => {
        const diff = wordDiff(passage.old, passage.new);
        return <div key={index} className="grid gap-3 md:grid-cols-2">
          <div className="rounded-md border border-line p-3 text-[13px] leading-relaxed"><div className="mb-1 text-xs text-faint">Version {data.previous_version}</div>
            {diff.before.map((run, i) => run.changed ? <del key={i} className="diff">{run.text}</del> : <span key={i}>{run.text}</span>)}</div>
          <div className="rounded-md border border-line p-3 text-[13px] leading-relaxed"><div className="mb-1 text-xs text-faint">Version {data.version}</div>
            {diff.after.map((run, i) => run.changed ? <ins key={i} className="diff">{run.text}</ins> : <span key={i}>{run.text}</span>)}</div>
        </div>;
      })}</div>
    </Section>}

    {data.workflows.length > 0 && <Section title="Who it affects" description={`Every registered workflow that sends documents to ${data.service}, and what happens to each kind of document now.`} flush>
      <div className="overflow-x-auto"><table className="tbl">
        <thead><tr><th>Employee</th><th>Workflow</th><th>Confidential documents</th><th>Public documents</th><th className="text-right">Held</th></tr></thead>
        <tbody>{data.workflows.map(flow => <tr key={flow.workflow}>
          <td><div className="font-medium">{flow.actor_name}</div><div className="text-xs text-faint">{flow.department}</div></td>
          <td>{flow.name}</td>
          {(["CONFIDENTIAL", "PUBLIC"] as const).map(kind => {
            const outcome = flow.outcomes[kind];
            if (!outcome) return <td key={kind} className="text-faint">none in this workflow</td>;
            const o = OUTCOME[outcome.decision] ?? { word: outcome.decision, tone: "warn" as const };
            return <td key={kind}><Badge tone={o.tone}>{o.word}</Badge><div className="mt-0.5 text-xs text-muted">{reason(outcome.reason)}</div></td>;
          })}
          <td className={`text-right tabular-nums ${flow.held ? "font-medium text-warn" : "text-faint"}`}>{flow.held}</td>
        </tr>)}</tbody>
      </table></div>
    </Section>}

    {data.held > 0 && <Section title={`Held requests (${data.held})`} description="Agents keep resubmitting their documents, so held requests are grouped by document. None of these has been sent."
      actions={<Link className="link text-[13px]" href={`${base}/requests?change=${data.id}&status=WAITING_POLICY`}>See each request</Link>} flush>
      <div className="overflow-x-auto"><table className="tbl">
        <thead><tr><th>Document</th><th>Sent by</th><th className="text-right">Times held</th><th>First held</th><th>Latest</th></tr></thead>
        <tbody>{data.held_groups.map(group => <tr key={`${group.workflow.id}-${group.resource.id}`}>
          <td><div className="font-medium">{group.resource.title}</div><Classification value={group.resource.classification} /></td>
          <td><div>{group.actor.name}</div><div className="text-xs text-faint">{group.workflow.name}</div></td>
          <td className="text-right tabular-nums">{group.count}</td>
          <td className="text-muted"><When at={group.first_held} /></td>
          <td className="text-muted"><When at={group.last_held} /></td>
        </tr>)}</tbody>
      </table></div>
    </Section>}

    {data.previous_version !== null && <Section title="Already sent under the previous terms" flush
      description={data.review_candidates.length
        ? `${plural(data.review_candidates.length, "confidential document")} went to ${data.service} under version ${data.previous_version}, when the terms met your rule. Delivered data can't be recalled; this list is for your review, not proof of misuse.`
        : `No confidential documents were delivered to ${data.service} under version ${data.previous_version}.`}>
      {data.review_candidates.length > 0 && <div className="overflow-x-auto"><table className="tbl">
        <thead><tr><th>Document</th><th>Sent by</th><th>Delivered</th></tr></thead>
        <tbody>{data.review_candidates.map(task => <RowLink key={task.id} href={`${base}/requests/${task.id}`}>
          <td className="font-medium">{task.resource.title}</td><td>{task.actor.name}</td><td className="text-muted"><When at={task.delivered_at} /></td>
        </RowLink>)}</tbody>
      </table></div>}
    </Section>}

    {data.trace && <Collapsible summary="How Privora decided (decision trace for the latest held request)"><Trace steps={data.trace} /></Collapsible>}
    <Collapsible summary={`Full text of version ${data.version}`}><pre className="max-h-[480px] overflow-auto text-[13px] whitespace-pre-wrap">{data.content || "Not available."}</pre></Collapsible>
    {data.previous_version !== null && <Collapsible summary={`Full text of version ${data.previous_version}`}><pre className="max-h-[480px] overflow-auto text-[13px] whitespace-pre-wrap">{data.previous_content || "Not available."}</pre></Collapsible>}
  </>;
}

function readingText(dimension: string, reading: { status: string; value: string | null }) {
  if (reading.status === "AMBIGUOUS" && reading.value === null) return "unclear wording";
  if (reading.status === "MISSING" || (reading.value === null && reading.status !== "RESOLVED")) return "not stated";
  return valueText(dimension, reading.value);
}

function Impact({ label, value, tone, hint }: { label: string; value: number; tone?: "warn"; hint?: string }) {
  return <div title={hint}><div className={`text-xl font-semibold tabular-nums ${tone === "warn" ? "text-warn" : ""}`}>{value.toLocaleString()}</div><div className="text-xs text-muted">{label}</div></div>;
}

/** The decisions a person can make about an open change. */
function Decide({ serviceId, serviceName, version, held, changeId, onDone }: { serviceId: string; serviceName: string; version: number; held: number; changeId: number; onDone: () => void }) {
  const { workspace } = useWorkspace();
  const [confirm, setConfirm] = useState(false);
  const cancel = useAction();
  const [note, setNote] = useState("");

  async function cancelAll() {
    const result = await cancel.run(() => api<{ cancelled: number }>(workspace, `changes/${changeId}/cancel-held`, { method: "POST" }));
    setConfirm(false);
    if (result) { setNote(`${plural(result.cancelled, "held request")} cancelled.`); onDone(); }
  }

  return <Section title="What you can do" description={`Held requests wait safely. If ${serviceName} publishes terms that meet your rule again, they resume on their own.`}>
    <div className="grid gap-5 md:grid-cols-2">
      <div>
        <h3 className="text-sm">Approve version {version} anyway</h3>
        <p className="mb-2 text-[13px] text-muted">Only if you have something the public terms don&apos;t show, such as a signed agreement that opts your data out. Held requests resume immediately. The approval covers this exact version only.</p>
        <ApproveForm serviceId={serviceId} version={version} onDone={message => { setNote(message); onDone(); }} />
      </div>
      <div>
        <h3 className="text-sm">Cancel the held requests</h3>
        <p className="mb-2 text-[13px] text-muted">If the work is no longer needed. Cancelled requests are never sent, even if the terms change back. New requests from agents will still be held.</p>
        <button type="button" className="btn btn-danger" disabled={held === 0 || cancel.busy} onClick={() => setConfirm(true)}>Cancel {plural(held, "held request")}</button>
        <ErrorText message={cancel.error} />
      </div>
    </div>
    {note && <p role="status" className="mt-3 text-[13px] text-ok">{note}</p>}
    <Dialog open={confirm} onClose={() => setConfirm(false)} title="Cancel held requests?">
      <p className="text-[13px]">This cancels the {plural(held, "request")} currently held for {serviceName}. They will never be delivered. This can&apos;t be undone.</p>
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" className="btn" onClick={() => setConfirm(false)}>Keep them held</button>
        <button type="button" className="btn btn-primary" onClick={() => void cancelAll()} disabled={cancel.busy}>{cancel.busy ? "Cancelling…" : "Cancel them"}</button>
      </div>
    </Dialog>
  </Section>;
}


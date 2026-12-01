"use client";

import { ExternalLink, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { api, type ServiceDetail } from "@/lib/api";
import { changeHeadline, dateTime, DIMENSIONS, fetchProblem, plural, ruleText, STATUS_LABEL, TOPIC } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { sandboxSite, serviceState, verdict } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { ActivityChart, useActivity } from "../activity";
import { BlastRadius } from "../blast";
import { ApproveForm, DimCell } from "../bits";
import { Badge, Collapsible, Dialog, Empty, ErrorText, Loading, PageHeader, RowLink, Section, When } from "../ui";

export function ServicePage() {
  const { id } = useParams<{ id: string }>();
  const { workspace, base, overview, info, refresh: refreshWorkspace } = useWorkspace();
  const router = useRouter();
  const detail = usePoll(signal => api<ServiceDetail>(workspace, `services/${id}`, { signal }), 4000, `${workspace}:${id}`);
  const reread = useAction();
  const [note, setNote] = useState("");
  const data = detail.data;
  const activity = useActivity(id, 60, Boolean(data) && data?.kind !== "SOURCE");
  if (detail.error && !data) return <><PageHeader title="Service" back={{ href: `${base}/services`, label: "Services" }} /><ErrorText message={detail.error.message} /></>;
  if (!data) return <Loading />;

  const state = serviceState(data);
  const requirements = info?.rule.requirements && "CONFIDENTIAL" in info.rule.requirements ? info.rule.requirements.CONFIDENTIAL : undefined;
  const refresh = () => { void detail.refresh(); refreshWorkspace(); };
  const site = overview?.workspace.environment === "sandbox" ? sandboxSite(data.policy_url) : null;
  const actorName = (actorId: string) => overview?.actors.find(a => a.id === actorId)?.name ?? actorId;
  const total = Object.values(data.tasks).reduce((a, b) => a + b, 0);
  const latestReview = data.reviews?.[0];

  async function readNow() {
    const result = await reread.run(() => api<{ status: string; changed?: boolean }>(workspace, `services/${id}/refresh`, { method: "POST" }));
    if (result) { setNote(result.status === "OK" ? (result.changed ? "Read just now: the terms changed." : "Read just now: no change.") : `Couldn't read the terms: ${fetchProblem(result.status)}.`); refresh(); }
  }

  return <>
    <PageHeader back={{ href: `${base}/services`, label: "Services" }}
      title={<span className="flex flex-wrap items-center gap-2">{data.name} <Badge tone={state.tone}>{state.label}</Badge></span>}
      description={<>{data.description || data.category}{data.policy_url && <> · <a className="link inline-flex items-center gap-1" href={data.policy_url} target="_blank" rel="noreferrer">published terms<ExternalLink size={12} /></a></>}
        {site && <> · <a className="link inline-flex items-center gap-1" href={site.edit} target="_blank" rel="noreferrer">edit on the Policy Sandbox site<ExternalLink size={12} /></a></>}</>}
      actions={<>
        {data.policy_url && <button type="button" className="btn" onClick={() => void readNow()} disabled={reread.busy}><RefreshCw size={14} className={reread.busy ? "animate-spin" : ""} />Read terms now</button>}
        {data.added && <RemoveService id={data.id} name={data.name} onRemoved={() => { refreshWorkspace(); router.push(`${base}/services`); }} />}
      </>} />
    {note && <p role="status" className="-mt-3 mb-4 text-[13px] text-muted">{note}</p>}
    <ErrorText message={reread.error} />

    <section className={`card mb-5 border-l-4 p-4 tint-${state.tone} ${state.tone === "ok" ? "border-l-ok" : state.tone === "bad" ? "border-l-bad" : state.tone === "warn" ? "border-l-warn" : "border-l-line-strong"}`}>
      <p className="text-[15px]">{data.kind === "SOURCE"
        ? (data.status === "APPROVED" ? "Confidential documents may be read from this source." : "Confidential documents from this source are held.")
        : (data.status === "APPROVED" ? "Confidential documents may be sent to this service." : "Confidential documents to this service are held.")} <span className="text-muted">{state.detail}</span></p>
      <p className="mt-2 text-[13px] text-muted">
        Current terms: {data.current_version ? `version ${data.current_version}` : "not read yet"}
        {data.last_checked && <>, last read successfully <When at={data.last_checked} /></>}
        {data.fetch_status !== "OK" && data.fetch_status !== "INTERNAL" && data.fetch_status !== "PENDING" && <span className="text-bad"> · latest read failed: {fetchProblem(data.fetch_status)}</span>}
        {data.approved_version && <> · approved version {data.approved_version} {data.approval_origin === "ADMIN_REVIEW" ? "by a reviewer" : "automatically (meets the rule)"}</>}
      </p>
    </section>

    {data.kind !== "SOURCE" && <ActivityChart data={activity.data} title={`Requests to ${data.name}, per minute`} description="The last hour of decisions for this service. Dashed lines mark policy changes." />}

    <Section title="Do the current terms meet your rule?" description="What the terms say on each topic, the sentence it comes from, and what your rule allows for confidential documents. Public documents don't depend on the terms." flush>
      {data.dimensions.length === 0 ? <Empty>The terms haven&apos;t been read yet.</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Topic</th><th>The terms say</th><th>Your rule allows</th></tr></thead>
          <tbody>{DIMENSIONS.map(name => {
            const item = data.dimensions.find(d => d.dimension === name);
            if (!item) return null;
            const quote = item.quotes[0] ?? item.ambiguous[0];
            return <tr key={name}>
              <td className="font-medium whitespace-nowrap">{TOPIC[name]}</td>
              <td><DimCell item={item} />{quote ? <blockquote className="quote mt-1">“{quote}”</blockquote> : <div className="mt-1 text-xs text-faint">No sentence about this topic was found.</div>}</td>
              <td className="text-muted">{ruleText(name, requirements)}</td>
            </tr>;
          })}</tbody>
        </table></div>}
    </Section>

    {data.current_version !== null && <Section title="Approval" description={data.status === "APPROVED"
      ? "Withdraw the approval to hold confidential work to this service again, for example while a contract is renegotiated."
      : "Approve this exact version if you have evidence the public terms don't show. A new version needs its own approval unless it means the same thing."}>
      {data.status === "APPROVED"
        ? <Withdraw serviceId={data.id} onDone={message => { setNote(message); refresh(); }} />
        : data.fetch_status !== "OK" && data.fetch_status !== "INTERNAL"
          ? <p className="text-[13px] text-muted">Read the terms successfully before approving them.</p>
          : <ApproveForm serviceId={data.id} version={data.current_version} onDone={message => { setNote(message); refresh(); }} />}
      {latestReview && <p className="mt-3 text-xs text-muted">Last review: {latestReview.action === "APPROVED" ? "approved" : "withdrawn"} version {latestReview.version}, {dateTime(latestReview.at)}: “{latestReview.text}”</p>}
    </Section>}

    {data.kind === "PROVIDER" && <BlastRadius workspace={workspace} serviceId={data.id} mode="service" />}

    <Section title="Who sends work here" description="Workflows are registered in the workspace configuration; an agent can't add a new destination." flush>
      {data.workflows.length === 0 ? <Empty>No workflow sends documents to this service.</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Employee</th><th>Workflow</th><th>Documents</th></tr></thead>
          <tbody>{data.workflows.map(flow => <tr key={flow.id}><td className="font-medium">{actorName(flow.actor)}</td><td>{flow.name}</td><td className="text-muted">{plural(flow.resources.length, "registered document")}</td></tr>)}</tbody>
        </table></div>}
      {total > 0 && <p className="border-t border-line px-4 py-3 text-[13px] text-muted">
        All-time requests: {Object.entries(data.tasks).map(([status, count]) => `${count.toLocaleString()} ${(STATUS_LABEL[status] ?? status).toLowerCase()}`).join(" · ")} ·{" "}
        <Link className="link" href={`${base}/requests?service=${data.id}`}>See requests</Link></p>}
    </Section>

    <Section title="Version history" description="Every distinct text Privora has read. A new version whose meaning matches an approved one keeps the approval." flush>
      {data.versions.length === 0 ? <Empty>No versions yet.</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Version</th><th>First seen</th><th>What changed</th><th>Result</th><th>Fingerprint</th></tr></thead>
          <tbody>{data.versions.map(version => {
            const change = data.changes.find(c => c.version === version.number);
            const v = change ? verdict(change) : undefined;
            const row = <>
              <td className="font-medium">v{version.number}{version.number === data.current_version && <span className="ml-1.5 text-xs text-faint">current</span>}</td>
              <td className="text-muted"><When at={version.observed_at} /></td>
              <td>{change ? changeHeadline(change) : "—"}</td>
              <td>{v ? <Badge tone={v.tone}>{v.label}</Badge> : "—"}</td>
              <td className="font-mono text-xs text-faint" title={version.digest}>{version.digest.slice(0, 12)}</td>
            </>;
            return change ? <RowLink key={version.number} href={`${base}/changes/${change.id}`}>{row}</RowLink> : <tr key={version.number}>{row}</tr>;
          })}</tbody>
        </table></div>}
    </Section>

    {data.content && <Collapsible summary={`Full text of version ${data.current_version}`}><pre className="max-h-[480px] overflow-auto text-[13px] whitespace-pre-wrap">{data.content}</pre></Collapsible>}
  </>;
}

function Withdraw({ serviceId, onDone }: { serviceId: string; onDone: (message: string) => void }) {
  const { workspace } = useWorkspace();
  const [reason, setReason] = useState("");
  const action = useAction();
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (await action.run(() => api(workspace, `services/${serviceId}/revoke`, { body: { reason } }))) {
      setReason(""); onDone("Approval withdrawn. Confidential work to this service is held from now on.");
    }
  }
  return <form onSubmit={event => void submit(event)}>
    <label className="label" htmlFor="withdraw">Reason (recorded)</label>
    <textarea id="withdraw" className="textarea" value={reason} onChange={event => setReason(event.target.value)} minLength={10} required
      placeholder="e.g. Legal asked us to pause confidential work until the new DPA is signed." />
    <ErrorText message={action.error} />
    <button className="btn btn-danger mt-2" disabled={action.busy || reason.trim().length < 10}>{action.busy ? "Withdrawing…" : "Withdraw approval"}</button>
  </form>;
}

function RemoveService({ id, name, onRemoved }: { id: string; name: string; onRemoved: () => void }) {
  const { workspace } = useWorkspace();
  const [open, setOpen] = useState(false);
  const action = useAction();
  return <>
    <button type="button" className="btn btn-danger" onClick={() => setOpen(true)}><Trash2 size={14} />Stop watching</button>
    <Dialog open={open} onClose={() => setOpen(false)} title={`Stop watching ${name}?`}>
      <p className="text-[13px]">Privora stops reading these terms. Its versions and audit history are kept, and adding the same address again resumes them.</p>
      <ErrorText message={action.error} />
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" className="btn" onClick={() => setOpen(false)}>Keep watching</button>
        <button type="button" className="btn btn-primary" disabled={action.busy}
          onClick={async () => { if (await action.run(() => api(workspace, `providers/${id}`, { method: "DELETE" }))) onRemoved(); }}>Stop watching</button>
      </div>
    </Dialog>
  </>;
}

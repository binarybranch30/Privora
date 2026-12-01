"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ShieldCheck, ShieldOff, X } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { api, type Provider, type Task } from "@/lib/api";
import { ago, reason, valueText } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { path, useWorkspace } from "@/lib/workspace";
import { Avatar, Classification, Empty, ErrorNotice, PageHead, ServiceMark, State, Tabs } from "../kit";

function until(value: string, now: number) {
  const minutes = Math.round((new Date(value).getTime() - now) / 60000);
  if (minutes <= 0) return "expiring";
  return minutes < 90 ? `expires in ${minutes}m` : `expires in ${Math.round(minutes / 60)}h`;
}

export function ReviewsPage() {
  const { workspace, refresh } = useWorkspace();
  const held = usePoll(signal => api<Task[]>(workspace, "tasks?status=WAITING_POLICY&limit=200", { signal }), 2500, workspace);
  const services = usePoll(signal => api<Provider[]>(workspace, "services", { signal }), 6000, workspace);
  const [tab, setTab] = useState<"providers" | "held" | "approved">("providers");
  const pending = useMemo(() => (services.data ?? []).filter(p => p.kind === "PROVIDER" && p.status !== "APPROVED" && p.current_version), [services.data]);
  const approved = useMemo(() => (services.data ?? []).filter(p => p.kind === "PROVIDER" && p.status === "APPROVED"), [services.data]);
  const changed = () => { void held.refresh(); void services.refresh(); refresh(); };

  return <>
    <PageHead title="Reviews">
      Decisions only a person can make. Approving a service’s terms is tied to the exact version you read; if the terms change again, the approval doesn’t carry over unless the meaning is the same.
    </PageHead>
    <ErrorNotice error={held.error ?? services.error} />
    <Tabs label="Review queues" value={tab} onChange={setTab} items={[
      { id: "providers", label: <>Terms to review <span className="count">{pending.length}</span></> },
      { id: "held", label: <>Held requests <span className="count">{held.data?.length ?? 0}</span></> },
      { id: "approved", label: <>Approved <span className="count">{approved.length}</span></> },
    ]} />
    <AnimatePresence mode="wait">
      <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.2 }} className="stack" style={{ gap: 14 }}>
        {tab === "providers" && (!services.data ? <div className="skeleton" style={{ height: 160 }} /> : pending.length === 0
          ? <div className="metal"><Empty title="Every service with readable terms is approved" /></div>
          : pending.map(p => <ApproveCard key={`${p.id}-${p.current_version}`} provider={p} held={(held.data ?? []).filter(t => t.provider.id === p.id).length} onDone={changed} />))}
        {tab === "held" && <HeldList tasks={held.data} onDone={changed} />}
        {tab === "approved" && (approved.length === 0 ? <div className="metal"><Empty title="Nothing approved yet" /></div>
          : approved.map(p => <RevokeCard key={`${p.id}-${p.approved_version}`} provider={p} onDone={changed} />))}
      </motion.div>
    </AnimatePresence>
  </>;
}

function ApproveCard({ provider, held, onDone }: { provider: Provider; held: number; onDone: () => void }) {
  const { workspace } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [evidence, setEvidence] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error>();
  const unreadable = provider.fetch_status !== "OK";
  const issues = provider.dimensions.filter(d => d.check && d.check !== "PASS");
  async function approve() {
    setBusy(true); setError(undefined);
    try { await api(workspace, `services/${provider.id}/review`, { body: { version: provider.current_version, evidence: evidence.trim() } }); onDone(); }
    catch (failure) { setError(failure as Error); } finally { setBusy(false); }
  }
  return <motion.section layout className="metal pad review-card">
    <div className="between wrap" style={{ alignItems: "flex-start" }}>
      <div className="row" style={{ minWidth: 0 }}><ServiceMark id={provider.id} name={provider.name} />
        <div style={{ minWidth: 0 }}><h2>{provider.name}</h2><span className="faint" style={{ fontSize: 12.5 }}>Terms v{provider.current_version} · {reason(provider.reason)}</span></div></div>
      <div className="row wrap">
        {held > 0 && <span className="risk hold">{held} held</span>}
        <Link className="btn sm" href={path(workspace, "policies", provider.id)}>Read the terms</Link>
        {!open && <button type="button" className="btn sm primary" disabled={unreadable} title={unreadable ? "Read the terms successfully first" : undefined} onClick={() => setOpen(true)}><ShieldCheck size={14} />Approve v{provider.current_version}</button>}
      </div>
    </div>
    {issues.length > 0 && <div className="issue-list">
      {issues.map(d => <div key={d.dimension} className="issue">
        <State status={d.check} label={d.check === "FAIL" ? "Breaks rule" : d.check === "AMBIGUOUS" ? "Unclear" : "Not stated"} />
        <span><strong>{d.label}</strong> <span className="faint">· {d.status === "MISSING" ? "the terms don’t say" : d.status === "AMBIGUOUS" ? "the wording is unclear" : valueText(d.dimension, d.value)}</span></span>
      </div>)}
    </div>}
    <AnimatePresence>{open && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} style={{ overflow: "hidden" }}>
      <div className="stack" style={{ gap: 10, paddingTop: 14 }}>
        <label className="label" htmlFor={`evidence-${provider.id}`}>What did you verify that the public terms don’t show?</label>
        <textarea id={`evidence-${provider.id}`} className="input textarea" value={evidence} onChange={event => setEvidence(event.target.value)} maxLength={2000}
          placeholder="For example: our enterprise agreement, section 4, excludes our content from training and limits retention to 30 days." />
        <ErrorNotice error={error} />
        <div className="row wrap">
          <button type="button" className="btn primary" disabled={busy || evidence.trim().length < 10} onClick={() => void approve()}><ShieldCheck size={15} />{busy ? "Approving…" : `Approve version ${provider.current_version}`}</button>
          <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancel</button>
          <span className="faint" style={{ fontSize: 12 }}>At least 10 characters. Recorded in the audit trail with this exact version.</span>
        </div>
      </div>
    </motion.div>}</AnimatePresence>
  </motion.section>;
}

function RevokeCard({ provider, onDone }: { provider: Provider; onDone: () => void }) {
  const { workspace } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error>();
  const manual = provider.approval_origin && provider.approval_origin !== "AUTOMATIC";
  async function revoke() {
    setBusy(true); setError(undefined);
    try { await api(workspace, `services/${provider.id}/revoke`, { body: { reason: why.trim() } }); onDone(); }
    catch (failure) { setError(failure as Error); } finally { setBusy(false); }
  }
  return <motion.section layout className="metal pad review-card">
    <div className="between wrap">
      <div className="row" style={{ minWidth: 0 }}><ServiceMark id={provider.id} name={provider.name} />
        <div style={{ minWidth: 0 }}><h2>{provider.name}</h2><span className="faint" style={{ fontSize: 12.5 }}>Approved v{provider.approved_version} · {manual ? "by a reviewer" : "terms meet the rule"}</span></div></div>
      {!open && <button type="button" className="btn sm danger" onClick={() => setOpen(true)}><ShieldOff size={14} />Withdraw approval</button>}
    </div>
    <AnimatePresence>{open && <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} style={{ overflow: "hidden" }}>
      <div className="stack" style={{ gap: 10, paddingTop: 14 }}>
        <label className="label" htmlFor={`why-${provider.id}`}>Why are you withdrawing it?</label>
        <textarea id={`why-${provider.id}`} className="input textarea" value={why} onChange={event => setWhy(event.target.value)} maxLength={2000} placeholder="For example: the enterprise agreement lapsed." />
        <ErrorNotice error={error} />
        <div className="row wrap">
          <button type="button" className="btn danger" disabled={busy || why.trim().length < 10} onClick={() => void revoke()}>{busy ? "Withdrawing…" : "Withdraw approval"}</button>
          <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Keep it</button>
          <span className="faint" style={{ fontSize: 12 }}>Confidential work to {provider.name} waits again until someone re-approves.</span>
        </div>
      </div>
    </motion.div>}</AnimatePresence>
  </motion.section>;
}

function HeldList({ tasks, onDone }: { tasks?: Task[]; onDone: () => void }) {
  const { workspace } = useWorkspace();
  const now = useNow(10000);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<Error>();
  if (!tasks) return <div className="skeleton" style={{ height: 160 }} />;
  if (tasks.length === 0) return <div className="metal"><Empty title="Nothing is held">When a service’s terms stop meeting the rule, confidential requests to it wait here instead of leaving.</Empty></div>;
  const groups = new Map<string, Task[]>();
  for (const task of tasks) groups.set(task.provider.id, [...(groups.get(task.provider.id) ?? []), task]);
  async function cancel(id: string) {
    setBusy(id); setError(undefined);
    try { await api(workspace, `tasks/${id}/cancel`, { body: {} }); onDone(); }
    catch (failure) { setError(failure as Error); } finally { setBusy(""); }
  }
  return <>
    <ErrorNotice error={error} />
    {[...groups.values()].map(group => {
      const first = group[0];
      return <section key={first.provider.id} className="metal pad review-card">
        <div className="between wrap">
          <div className="row"><ServiceMark id={first.provider.id} name={first.provider.name} />
            <div><h2>{group.length} {group.length === 1 ? "request" : "requests"} for {first.provider.name}</h2><span className="faint" style={{ fontSize: 12.5 }}>{reason(first.reason)}</span></div></div>
          {first.policy_change_id ? <Link className="btn sm primary" href={`${path(workspace, "policies", first.provider.id)}&change=${first.policy_change_id}`}>See the change</Link>
            : <Link className="btn sm" href={path(workspace, "policies", first.provider.id)}>Read the terms</Link>}
        </div>
        <div className="health-list" style={{ marginTop: 10 }}>
          {group.slice(0, 8).map(task => <div key={task.id} className="health-row">
            <Avatar name={task.actor.name} />
            <Link href={path(workspace, "activity", task.id)} style={{ minWidth: 0, flex: 1 }}>
              <span className="row" style={{ gap: 8 }}><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{task.resource.title}</span><Classification value={task.resource.classification} /></span>
              <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{task.actor.name} · held {ago(task.created_at, now)}{task.expires_at ? ` · ${until(task.expires_at, now)}` : ""}</span>
            </Link>
            <button type="button" className="icon-btn" aria-label={`Cancel ${task.resource.title}`} title="Cancel this request" disabled={busy === task.id} onClick={() => void cancel(task.id)}><X size={14} /></button>
          </div>)}
        </div>
        {group.length > 8 && <p className="faint" style={{ fontSize: 12.5, marginTop: 8 }}>and {group.length - 8} more</p>}
      </section>;
    })}
  </>;
}

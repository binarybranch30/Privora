"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, FileText, GitCommitHorizontal, Scale } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { api, type ChangeBrief, type ChangeDetail, type Provider, type ServiceDetail } from "@/lib/api";
import { ago, reason, stance, valueText } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { path, useWorkspace } from "@/lib/workspace";
import { Empty, ErrorNotice, Loading, PageHead, ServiceMark, State, Tabs, Trace } from "../kit";

function risk(p: Provider) {
  if (p.fetch_status !== "OK" && p.fetch_status !== "PENDING" && p.fetch_status !== "INTERNAL") return { level: "Unverified", tone: "block" };
  const fails = p.dimensions.filter(d => d.check === "FAIL").length, unclear = p.dimensions.filter(d => d.check && d.check !== "PASS" && d.check !== "FAIL").length;
  if (fails >= 2) return { level: "High", tone: "block" };
  if (fails === 1) return { level: "Elevated", tone: "hold" };
  if (unclear) return { level: "Review", tone: "hold" };
  return { level: "Low", tone: "allow" };
}

/** Split into sentences and mark the ones that don't appear on the other side. */
function marked(text: string, other: string) {
  const others = new Set(other.split(/(?<=[.!?])\s+/).map(s => s.trim()));
  return text.split(/(?<=[.!?])\s+/).map((sentence, i) => others.has(sentence.trim()) ? <span key={i}>{sentence} </span> : <mark key={i}>{sentence}</mark>);
}

export function PoliciesPage() {
  const { workspace } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const list = usePoll(signal => api<Provider[]>(workspace, "services", { signal }), 8000, workspace);
  const policies = useMemo(() => (list.data ?? []).filter(p => p.policy_url), [list.data]);
  const selected = params.get("id") ?? policies[0]?.id;
  const changeParam = params.get("change");
  const now = useNow(15000);

  return <>
    <PageHead title="Policy Intelligence">
      Every version of every provider’s published terms, what changed between them, and what that means for your rule. Readings are deterministic: each one points at the sentence it came from.
    </PageHead>
    <ErrorNotice error={list.error} />
    <div className="split">
      <nav className="metal policy-list" aria-label="Monitored policies">
        {!list.data ? <div className="pad"><Loading /></div> : policies.length === 0 ? <Empty title="No policies monitored" />
          : policies.map(p => {
            const r = risk(p);
            return <Link key={p.id} href={path(workspace, "policies", p.id)} className="policy-item" aria-current={p.id === selected}>
              <ServiceMark id={p.id} name={p.name} size={30} />
              <span style={{ minWidth: 0, flex: 1 }}>
                <span className="between"><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{p.name}</span><span className={`risk ${r.tone}`}>{r.level}</span></span>
                <span className="faint ellipsis mono" style={{ display: "block", fontSize: 11 }}>
                  {p.current_version ? `v${p.current_version}${p.current_version > 1 ? ` · prev v${p.current_version - 1}` : ""}` : "not read"} · {ago(p.last_checked, now)}
                </span>
              </span>
            </Link>;
          })}
      </nav>
      {selected ? <PolicyDetail key={selected} id={selected} changeId={changeParam ? Number(changeParam) : undefined}
        onChange={id => router.push(`${path(workspace, "policies", selected)}&change=${id}`)} /> : <div className="metal"><Empty title="Select a policy" /></div>}
    </div>
  </>;
}

function PolicyDetail({ id, changeId, onChange }: { id: string; changeId?: number; onChange: (id: number) => void }) {
  const { workspace } = useWorkspace();
  const detail = usePoll(signal => api<ServiceDetail>(workspace, `services/${id}`, { signal }), 8000, workspace + id);
  const data = detail.data;
  const changes = useMemo(() => (data?.changes ?? []).filter(c => c.previous_version !== null), [data]);
  const active = changeId ?? changes[0]?.id;
  const now = useNow(15000);
  if (!data) return <div className="metal pad"><Loading rows={6} /></div>;
  const r = risk(data);
  return <div className="stack" style={{ gap: 18 }}>
    <section className="metal pad-l">
      <div className="between wrap" style={{ alignItems: "flex-start" }}>
        <div className="row" style={{ minWidth: 0 }}><ServiceMark id={data.id} name={data.name} size={40} />
          <div style={{ minWidth: 0 }}><h2 style={{ fontSize: 19 }}>{data.name}</h2><span className="faint ellipsis" style={{ display: "block", fontSize: 12.5 }}>{data.category} · <a className="link" href={data.policy_url ?? "#"} target="_blank" rel="noreferrer">{(data.policy_url ?? "").replace(/^https:\/\//, "")}</a></span></div></div>
        <div className="row wrap"><span className={`risk ${r.tone}`}>{r.level} risk</span><State status={data.status === "APPROVED" ? "ALLOW" : "REVIEW_REQUIRED"} label={data.status === "APPROVED" ? "Approved" : "Needs review"} /></div>
      </div>
      <Timeline versions={data.versions} changes={data.changes} active={active} onSelect={onChange} now={now} />
    </section>
    {active ? <ChangeView key={active} id={active} service={data} /> : <CurrentReading service={data} />}
  </div>;
}

function Timeline({ versions, changes, active, onSelect, now }: { versions: ServiceDetail["versions"]; changes: ChangeBrief[]; active?: number; onSelect: (id: number) => void; now: number }) {
  const ordered = [...versions].sort((a, b) => a.number - b.number);
  if (ordered.length === 0) return null;
  return <div className="timeline" aria-label="Version timeline">
    <div className="timeline-track" />
    {ordered.map(version => {
      const change = changes.find(c => c.version === version.number && c.previous_version !== null);
      const selected = change && change.id === active;
      return <button key={version.number} type="button" className={`tl-node ${selected ? "active" : ""} ${change ? (change.relevance === "UNRELATED" ? "quiet" : change.enforcement === "APPROVED" ? "allow" : "hold") : "first"}`}
        disabled={!change} onClick={() => change && onSelect(change.id)} title={version.digest}>
        <GitCommitHorizontal size={14} />
        <span className="mono">v{version.number}</span>
        <span className="faint" style={{ fontSize: 11 }}>{ago(version.observed_at, now)}</span>
        {version.authorized_by && <span className="tl-auth" title={`Approved: ${version.authorized_by}`} />}
      </button>;
    })}
  </div>;
}

function CurrentReading({ service }: { service: ServiceDetail }) {
  return <section className="metal pad-l">
    <h2 style={{ marginBottom: 6 }}>Current reading</h2>
    <p className="faint" style={{ marginBottom: 14, fontSize: 13 }}>Only one version has been read so far, so there is nothing to compare yet.</p>
    <div className="dim-grid">{service.dimensions.map(d => <div key={d.dimension} className="dim-cell">
      <span className="faint mono" style={{ fontSize: 11 }}>{d.label.toUpperCase()}</span>
      <strong>{d.status === "AMBIGUOUS" ? "Unclear" : d.status === "MISSING" ? "Not stated" : valueText(d.dimension, d.value)}</strong>
      {d.quotes[0] && <blockquote className="quote">“{d.quotes[0]}”</blockquote>}
    </div>)}</div>
  </section>;
}

function DocStack({ before, after }: { before: string; after: string }) {
  // The two versions as layered sheets in 3D space: the earlier one sits behind; changed lines glow on each.
  const lines = (text: string, other: string) => {
    const others = new Set(other.split(/(?<=[.!?])\s+/).map(s => s.trim()));
    return text.split(/(?<=[.!?])\s+/).slice(0, 18).map((s, i) => ({ id: i, changed: !others.has(s.trim()), width: 40 + ((s.length * 7) % 55) }));
  };
  return <div className="docstack" aria-hidden="true">
    <motion.div className="sheet back" initial={{ rotateY: -24, rotateX: 8, z: -60, opacity: 0 }} animate={{ rotateY: -18, rotateX: 6, z: -40, opacity: 1 }} transition={{ duration: 0.8, ease: [0.16, 1, 0.3, 1] }}>
      <span className="sheet-label mono">PREVIOUS</span>
      {lines(before, after).map(l => <span key={l.id} className={`sheet-line ${l.changed ? "removed" : ""}`} style={{ width: `${l.width}%` }} />)}
    </motion.div>
    <motion.div className="sheet front" initial={{ rotateY: -24, rotateX: 8, z: 0, x: 40, opacity: 0 }} animate={{ rotateY: -18, rotateX: 6, z: 40, x: 70, opacity: 1 }} transition={{ duration: 0.8, delay: 0.12, ease: [0.16, 1, 0.3, 1] }}>
      <span className="sheet-label mono">CURRENT</span>
      {lines(after, before).map(l => <span key={l.id} className={`sheet-line ${l.changed ? "added" : ""}`} style={{ width: `${l.width}%` }} />)}
    </motion.div>
  </div>;
}

function ChangeView({ id, service }: { id: number; service: ServiceDetail }) {
  const { workspace } = useWorkspace();
  const detail = usePoll(signal => api<ChangeDetail>(workspace, `changes/${id}`, { signal }), 8000, workspace + id);
  const [tab, setTab] = useState<"diff" | "clauses" | "trace">("diff");
  const data = detail.data;
  if (!data) return <div className="metal pad"><Loading rows={8} /></div>;
  const added = data.passages.filter(p => p.new && !p.old), removed = data.passages.filter(p => p.old && !p.new), modified = data.passages.filter(p => p.old && p.new);
  const wordingOnly = data.relevance === "UNRELATED";
  return <>
    <section className="metal pad-l change-hero">
      <div className="change-copy">
        <span className="faint mono" style={{ fontSize: 11 }}>VERSION {data.previous_version} → {data.version} · {new Date(data.observed_at).toLocaleString()}</span>
        <h2 style={{ fontSize: 20, marginTop: 8 }}>{wordingOnly ? `${data.service} reworded its terms; nothing about your data changed.` : data.dimensions[0]
          ? `${data.service} ${stance(data.dimensions[0].dimension, data.dimensions[0].after.value, data.dimensions[0].after.status)}.` : `${data.service} changed its terms.`}</h2>
        <p className="muted" style={{ marginTop: 8 }}>{data.carried_forward ? "Same meaning as an approved version, so the approval carried forward automatically." : reason(data.reason)}.</p>
        <div className="row wrap" style={{ marginTop: 14 }}>
          <span className="pill-stat allow">+{added.length + modified.length} added or changed</span>
          <span className="pill-stat block">−{removed.length + modified.length} removed or replaced</span>
          {data.held > 0 && <Link href={path(workspace, "reviews")} className="pill-stat hold">{data.held} requests held <ArrowRight size={12} /></Link>}
        </div>
      </div>
      <DocStack before={data.previous_content} after={data.content} />
    </section>

    {!wordingOnly && data.dimensions.length > 0 && <section className="metal pad-l">
      <div className="section-head"><h2>What changed for your data</h2><span className="faint mono" style={{ fontSize: 11 }}>READ BY RULES · NO AI</span></div>
      <div className="stack">
        {data.dimensions.map(d => <div key={d.dimension} className="impact-row">
          <span className="faint mono impact-dim">{d.dimension.replace("_", " ").toUpperCase()}</span>
          <div style={{ minWidth: 0 }}>
            <div className="row wrap" style={{ gap: 8 }}>
              <span className="impact-before">{d.before ? (d.before.status === "MISSING" ? "not stated" : d.before.value === null ? "unclear" : valueText(d.dimension, d.before.value)) : "first reading"}</span>
              <ArrowRight size={13} className="faint" />
              <strong className={d.after.status === "AMBIGUOUS" ? "impact-hold" : ""}>{d.after.status === "MISSING" ? "not stated" : d.after.value === null ? "unclear" : valueText(d.dimension, d.after.value)}</strong>
            </div>
            <p className="faint" style={{ fontSize: 12.5, marginTop: 4 }}>{data.service} {stance(d.dimension, d.after.value, d.after.status)}.</p>
            {(d.after.quotes[0] ?? d.after.ambiguous[0]) && <blockquote className="quote">“{d.after.quotes[0] ?? d.after.ambiguous[0]}”</blockquote>}
          </div>
        </div>)}
      </div>
    </section>}

    <section className="metal pad-l">
      <div className="between wrap" style={{ marginBottom: 14 }}>
        <Tabs label="Change views" value={tab} onChange={setTab} items={[{ id: "diff", label: "Side by side" }, { id: "clauses", label: `Clauses (${data.passages.length})` }, { id: "trace", label: "Decision trace" }]} />
        <span className="row faint" style={{ fontSize: 12 }}><Scale size={13} />Rule: <Link className="link" href={path(workspace, "settings")}>{data.rule}</Link></span>
      </div>
      <AnimatePresence mode="wait">
        <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.2 }}>
          {tab === "diff" && (data.passages.length === 0 ? <Empty title="No passages differ" /> : <div className="stack" style={{ gap: 14 }}>
            {data.passages.slice(0, 6).map((p, i) => <div key={i} className="diff-pair">
              <div className="diff-side"><span className="faint mono" style={{ fontSize: 10.5 }}>v{data.previous_version}</span><div className="diff-col before">{p.old ? marked(p.old, p.new) : <em className="faint">Not in the earlier version</em>}</div></div>
              <div className="diff-side"><span className="faint mono" style={{ fontSize: 10.5 }}>v{data.version}</span><div className="diff-col after">{p.new ? marked(p.new, p.old) : <em className="faint">Removed</em>}</div></div>
            </div>)}
          </div>)}
          {tab === "clauses" && <div className="clause-cols">
            <ClauseList title="Added" tone="allow" items={added.map(p => p.new)} />
            <ClauseList title="Modified" tone="hold" items={modified.map(p => p.new)} />
            <ClauseList title="Removed" tone="block" items={removed.map(p => p.old)} />
          </div>}
          {tab === "trace" && (data.trace ? <Trace steps={data.trace} /> : <Empty title="No decision recorded for this version yet" />)}
        </motion.div>
      </AnimatePresence>
    </section>

    {(data.workflows.length > 0 || data.review_candidates.length > 0) && <section className="metal pad-l">
      <h2 style={{ marginBottom: 12 }}>Who it affects</h2>
      <div className="stack">
        {data.workflows.map(w => <div key={w.workflow} className="between" style={{ fontSize: 13, padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
          <span>{w.actor_name} <span className="faint">· {w.name}</span></span>
          <span className="row" style={{ gap: 6 }}>{Object.entries(w.outcomes).map(([classification, outcome]) => <State key={classification}
            status={outcome.decision === "ALLOW" ? "DELIVERED" : outcome.decision === "BLOCK" ? "BLOCKED" : "WAITING_POLICY"}
            label={`${classification.toLowerCase()}: ${outcome.decision === "ALLOW" ? "continues" : outcome.decision === "BLOCK" ? "blocked" : "held"}`} />)}</span>
        </div>)}
        {data.review_candidates.length > 0 && <p className="faint" style={{ fontSize: 12.5 }}>{data.review_candidates.length} confidential documents were delivered under version {data.previous_version}. A change can’t recall them; they’re listed for review.</p>}
      </div>
    </section>}
    <p className="faint" style={{ fontSize: 12 }}><FileText size={12} style={{ verticalAlign: -2 }} /> {service.name} has {service.versions.length} recorded versions.</p>
  </>;
}

function ClauseList({ title, tone, items }: { title: string; tone: "allow" | "hold" | "block"; items: string[] }) {
  return <div>
    <div className="row" style={{ marginBottom: 8 }}><span className={`dot ${tone}`} /><h3>{title}</h3><span className="faint mono">{items.length}</span></div>
    {items.length === 0 ? <p className="faint" style={{ fontSize: 12.5 }}>None</p> : items.slice(0, 6).map((text, i) => <p key={i} className={`clause-card ${tone}`}>{text.length > 360 ? `${text.slice(0, 360)}…` : text}</p>)}
  </div>;
}

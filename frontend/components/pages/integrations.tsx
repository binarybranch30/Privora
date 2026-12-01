"use client";

import { motion } from "framer-motion";
import { ExternalLink, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { api, type Provider, type ServiceDetail } from "@/lib/api";
import { ago, reason, valueText } from "@/lib/format";
import { DEMO_CONNECTORS } from "@/lib/demo";
import { useNow, usePoll } from "@/lib/hooks";
import { path, useWorkspace } from "@/lib/workspace";
import { AddProvider, fetchProblem } from "../add-provider";
import { DemoTag, Drawer, Empty, ErrorNotice, Loading, PageHead, ServiceMark, State } from "../kit";

function classify(p: Provider) {
  if (p.fetch_status !== "OK" && p.fetch_status !== "PENDING") return { status: "BLOCK", label: "Can't read terms" };
  if (p.status === "APPROVED") return { status: "ALLOW", label: "Approved" };
  if (!p.current_version) return { status: "QUEUED", label: "Reading…" };
  return { status: "REVIEW_REQUIRED", label: "Needs review" };
}

export function IntegrationsPage() {
  const { workspace, overview, refresh } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const selected = params.get("id") ?? undefined;
  const list = usePoll(signal => api<Provider[]>(workspace, "services", { signal }), 6000, workspace);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "attention" | "approved">("all");
  const [adding, setAdding] = useState(false);
  const now = useNow(10000);
  const production = overview?.workspace.environment === "production";
  const agentsFor = (id: string) => (overview?.actors ?? []).filter(a => a.workflows.some(w => w.provider === id));

  const rows = useMemo(() => (list.data ?? []).filter(p => {
    const q = query.trim().toLowerCase();
    if (q && !`${p.name} ${p.category} ${p.policy_url ?? ""}`.toLowerCase().includes(q)) return false;
    if (filter === "approved") return p.status === "APPROVED";
    if (filter === "attention") return p.status !== "APPROVED" || (p.fetch_status !== "OK" && p.fetch_status !== "PENDING");
    return true;
  }), [list.data, query, filter]);

  return <>
    <PageHead title="Integrations" actions={production ? <button type="button" className="btn primary" onClick={() => setAdding(true)}><Plus size={15} />Add integration</button> : undefined}>
      The services your agents send work to, and the published terms Privora reads for each.{" "}
      {production ? "Add any provider by its website." : "Sandbox services are fictional; their terms live on the Policy Sandbox site."}
    </PageHead>

    <div className="between wrap">
      <div className="row wrap">
        {(["all", "attention", "approved"] as const).map(id => <button key={id} type="button" className="chip" aria-pressed={filter === id} onClick={() => setFilter(id)}>
          {id === "all" ? "All" : id === "attention" ? "Needs attention" : "Approved"}</button>)}
      </div>
      <label className="search" style={{ maxWidth: 300, cursor: "text" }}><Search size={14} />
        <input value={query} onChange={event => setQuery(event.target.value)} placeholder="Filter services" style={{ background: "none", border: 0, outline: "none", color: "var(--ink)", font: "inherit", width: "100%" }} />
      </label>
    </div>
    <ErrorNotice error={list.error} />

    {!list.data ? <Loading rows={6} /> : rows.length === 0 ? <div className="metal"><Empty title={query || filter !== "all" ? "No services match" : "No services yet"}>
      {production && !query ? "Select Add integration and enter a provider's website." : "Try a different filter."}</Empty></div>
      : <div className="tile-grid">
        {rows.map((p, index) => {
          const c = classify(p), agents = agentsFor(p.id);
          return <motion.button key={p.id} type="button" className="tile metal" onClick={() => router.push(path(workspace, "integrations", p.id))}
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index, 12) * 0.025, duration: 0.3 }}
            whileHover={{ y: -3 }} aria-label={`${p.name}, ${c.label}`}>
            <span className="between" style={{ alignItems: "flex-start" }}>
              <span className="row" style={{ minWidth: 0 }}><ServiceMark id={p.id} name={p.name} />
                <span style={{ minWidth: 0, textAlign: "left" }}><span className="ellipsis" style={{ display: "block", fontWeight: 600 }}>{p.name}</span>
                  <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{p.category || (p.kind === "SOURCE" ? "Document source" : "Service")}</span></span></span>
              <State status={c.status} label={c.label} />
            </span>
            <span className="tile-facts">
              <span><span className="faint">Agents</span>{agents.length ? agents.map(a => a.name.split(" ")[0]).join(", ") : "—"}</span>
              <span><span className="faint">Terms</span>{p.current_version ? `v${p.current_version}` : "—"}</span>
              <span><span className="faint">Checked</span>{p.fetch_status === "INTERNAL" ? "no public terms" : ago(p.last_checked, now)}</span>
            </span>
            <span className="tile-dims" aria-hidden="true">{p.dimensions.map(d => <span key={d.dimension} className={d.check === "PASS" ? "allow" : d.check === "FAIL" ? "block" : "hold"} title={`${d.label}: ${d.text}`} />)}</span>
            <span className="tile-hover faint mono">{p.policy_url ? p.policy_url.replace(/^https:\/\//, "") : "internal"}</span>
          </motion.button>;
        })}
      </div>}

    <section className="metal pad">
      <div className="section-head"><span className="row"><h2>Connect a service</h2><DemoTag /></span></div>
      <p className="faint" style={{ marginBottom: 14, fontSize: 13 }}>OAuth connections aren’t part of Privora yet: it watches a provider’s published terms and decides each transfer. These connectors show what a future “connect” flow would offer; none of them is connected.</p>
      <div className="connector-row">
        {DEMO_CONNECTORS.map(connector => <div key={connector.id} className="connector">
          <ServiceMark id={connector.id} name={connector.name} size={30} />
          <span style={{ minWidth: 0 }}><span style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{connector.name}</span><span className="faint" style={{ fontSize: 11.5 }}>{connector.kind}</span></span>
          <button type="button" className="btn sm" disabled title="Not available yet">Connect</button>
        </div>)}
      </div>
    </section>

    <ServiceDrawer id={selected} onClose={() => router.push(path(workspace, "integrations"))} onChanged={() => { void list.refresh(); refresh(); }} />
    {adding && <AddProvider workspace={workspace} providers={list.data ?? []} close={() => setAdding(false)} added={() => { void list.refresh(); refresh(); }} />}
  </>;
}

export function ServiceDrawer({ id, onClose, onChanged }: { id?: string; onClose: () => void; onChanged: () => void }) {
  const { workspace } = useWorkspace();
  const detail = usePoll(signal => id ? api<ServiceDetail>(workspace, `services/${id}`, { signal }) : Promise.resolve(undefined), 5000, workspace + (id ?? ""));
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const now = useNow(10000);
  const data = detail.data;
  async function act(kind: "refresh" | "remove") {
    if (!id) return;
    setBusy(kind); setNote("");
    try {
      if (kind === "refresh") {
        const result = await api<{ status: string; changed: boolean }>(workspace, `services/${id}/refresh`, { body: {} });
        setNote(result.status !== "OK" ? `Couldn't read the terms: ${fetchProblem(result.status)}.` : result.changed ? "A new version was found." : "No change since the last read.");
      } else { await api(workspace, `providers/${id}`, { method: "DELETE" }); onChanged(); onClose(); return; }
      void detail.refresh(); onChanged();
    } catch (failure) { setNote((failure as Error).message); } finally { setBusy(""); }
  }
  return <Drawer open={Boolean(id)} onClose={onClose} label="Service details"
    title={data ? <span className="row"><ServiceMark id={data.id} name={data.name} /><span><h2>{data.name}</h2><span className="faint" style={{ fontSize: 12.5 }}>{data.description || data.category}</span></span></span> : "Loading…"}>
    {!data ? <Loading /> : <div className="stack" style={{ gap: 18 }}>
      <div className="row wrap">
        <State status={classify(data).status} label={classify(data).label} />
        {data.current_version && <span className="mono faint">terms v{data.current_version} · read {ago(data.last_checked, now)}</span>}
      </div>
      {data.policy_url && <a href={data.policy_url} target="_blank" rel="noreferrer" className="link row" style={{ gap: 6 }}>{data.policy_url.replace(/^https:\/\//, "")}<ExternalLink size={12} /></a>}
      <div className="row wrap">
        {data.policy_url && <button type="button" className="btn sm" onClick={() => void act("refresh")} disabled={Boolean(busy)}><RefreshCw size={13} className={busy === "refresh" ? "spin" : ""} />{busy === "refresh" ? "Reading…" : "Read terms now"}</button>}
        <Link className="btn sm" href={path(workspace, "policies", data.id)}>Open in Policy Intelligence</Link>
        {data.added && <button type="button" className="btn sm danger" onClick={() => void act("remove")} disabled={Boolean(busy)}><Trash2 size={13} />Disconnect</button>}
      </div>
      {note && <div className="notice" role="status">{note}</div>}
      {data.fetch_status !== "OK" && data.fetch_status !== "PENDING" && data.fetch_status !== "INTERNAL" && <div className="notice error">Last read failed: {fetchProblem(data.fetch_status)}</div>}
      {data.dimensions.length > 0 && <div>
        <h3 style={{ marginBottom: 8 }}>What the terms say</h3>
        <div className="dim-grid">{data.dimensions.map(d => <div key={d.dimension} className="dim-cell">
          <span className="faint mono" style={{ fontSize: 11 }}>{d.label.toUpperCase()}</span>
          <strong>{d.status === "AMBIGUOUS" ? "Unclear" : d.status === "MISSING" ? "Not stated" : valueText(d.dimension, d.value)}</strong>
          <State status={d.check ?? d.status} label={d.check === "PASS" ? "Meets rule" : d.check === "FAIL" ? "Breaks rule" : d.check === "AMBIGUOUS" ? "Unclear" : "Not stated"} />
        </div>)}</div>
      </div>}
      <div>
        <h3 style={{ marginBottom: 8 }}>Agents using it</h3>
        {data.workflows.length === 0 ? <p className="faint" style={{ fontSize: 13 }}>No workflow sends work here yet, so Privora watches its terms but sends it nothing.</p>
          : data.workflows.map(w => <div key={w.id} className="between" style={{ padding: "6px 0", borderBottom: "1px solid var(--line)", fontSize: 13 }}><span>{w.name}</span><span className="faint mono">{w.actor} · {w.resources.length} documents</span></div>)}
      </div>
      {(data.reviews ?? []).length > 0 && <div>
        <h3 style={{ marginBottom: 8 }}>Reviews</h3>
        {data.reviews!.slice(0, 5).map(r => <div key={`${r.version}-${r.at}`} style={{ padding: "8px 0", borderBottom: "1px solid var(--line)", fontSize: 13 }}>
          <div className="between"><State status={r.action === "APPROVED" ? "ALLOW" : "BLOCK"} label={r.action === "APPROVED" ? `Approved v${r.version}` : `Withdrawn v${r.version}`} /><span className="faint mono">{ago(r.at, now)}</span></div>
          <p className="faint" style={{ marginTop: 4 }}>{r.text}</p>
        </div>)}
      </div>}
      <p className="faint" style={{ fontSize: 12 }}>{reason(data.reason)}</p>
    </div>}
  </Drawer>;
}

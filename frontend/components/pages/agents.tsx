"use client";

import { motion } from "framer-motion";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { api, type Task } from "@/lib/api";
import { ago, sum } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { path, useWorkspace } from "@/lib/workspace";
import { AgentNetwork, type NetEdge, type NetNode } from "../three/network";
import { Avatar, Classification, DemoTag, Empty, PageHead, ServiceMark, State } from "../kit";

const PERMISSIONS = [
  { id: "read", label: "Read registered documents", on: true },
  { id: "public", label: "Send public material", on: true },
  { id: "confidential", label: "Send confidential material", on: true },
  { id: "new-service", label: "Use services outside its workflows", on: false },
] as const;

export function AgentsPage() {
  const { workspace, overview, onEvents } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const selected = params.get("id") ?? overview?.actors[0]?.id;
  const now = useNow(10000);

  const graph = useMemo(() => {
    if (!overview) return { nodes: [] as NetNode[], edges: [] as NetEdge[] };
    const used = new Set(overview.actors.flatMap(a => a.workflows.map(w => w.provider)));
    const services = overview.providers.filter(p => used.has(p.id));
    const nodes: NetNode[] = [
      ...overview.actors.map(a => ({ id: a.id, label: a.name, sub: a.department, side: "agent" as const,
        tone: (a.tasks.WAITING_POLICY ?? 0) > 0 ? "hold" as const : (a.tasks.BLOCKED ?? 0) > 0 ? "block" as const : "allow" as const })),
      ...services.map(p => ({ id: p.id, label: p.name, sub: p.status === "APPROVED" ? "approved" : "needs review", side: "service" as const,
        tone: p.fetch_status !== "OK" && p.fetch_status !== "PENDING" && p.fetch_status !== "INTERNAL" ? "block" as const : p.status === "APPROVED" ? "allow" as const : "hold" as const })),
    ];
    const edges: NetEdge[] = overview.actors.flatMap(a => [...new Set(a.workflows.map(w => w.provider))].map(provider => {
      const service = services.find(p => p.id === provider);
      return { id: `${a.id}>${provider}`, agent: a.id, service: provider, enabled: true,
        tone: !service ? "neutral" as const : service.status === "APPROVED" ? "allow" as const : "hold" as const };
    }));
    return { nodes, edges };
  }, [overview]);

  if (!overview) return null;
  const actor = overview.actors.find(a => a.id === selected);
  const select = (id: string) => router.push(path(workspace, overview.actors.some(a => a.id === id) ? "agents" : "integrations", id));

  return <>
    <PageHead title="Agent Governance">
      Each agent, the workflows it’s registered for, and the services those workflows send to. Agents can only reach the services and documents their workflows name; Privora decides every transfer.
    </PageHead>
    <section className="stage net-stage" aria-label="Agent network">
      <AgentNetwork nodes={graph.nodes} edges={graph.edges} selected={selected} onSelect={select} subscribe={onEvents} />
      <div className="net-caption faint mono">AGENTS · PRIVORA GATE · SERVICES — lines carry real requests as they happen</div>
    </section>

    <div className="split">
      <nav className="metal policy-list" aria-label="Agents">
        {overview.actors.length === 0 ? <Empty title="No agents registered" /> : overview.actors.map(a => {
          const total = sum(a.tasks, Object.keys(a.tasks)), held = a.tasks.WAITING_POLICY ?? 0;
          return <Link key={a.id} href={path(workspace, "agents", a.id)} className="policy-item" aria-current={a.id === selected}>
            <Avatar name={a.name} size={30} />
            <span style={{ minWidth: 0, flex: 1 }}>
              <span className="between"><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{a.name}</span>
                {held > 0 ? <span className="risk hold">{held} held</span> : <span className="faint mono" style={{ fontSize: 11 }}>{total}</span>}</span>
              <span className="faint ellipsis" style={{ display: "block", fontSize: 11.5 }}>{a.title || a.department}</span>
            </span>
          </Link>;
        })}
      </nav>
      {actor ? <AgentDetail key={actor.id} id={actor.id} now={now} /> : <div className="metal"><Empty title="Select an agent">Pick one from the list or the network to see its workflows, permissions and recent requests.</Empty></div>}
    </div>
  </>;
}

function AgentDetail({ id, now }: { id: string; now: number }) {
  const { workspace, overview } = useWorkspace();
  const tasks = usePoll(signal => api<Task[]>(workspace, `tasks?actor=${encodeURIComponent(id)}&limit=12`, { signal }), 4000, workspace + id);
  const [perms, setPerms] = useState<Record<string, boolean>>(() => Object.fromEntries(PERMISSIONS.map(p => [p.id, p.on])));
  const actor = overview!.actors.find(a => a.id === id)!;
  const providers = [...new Set(actor.workflows.map(w => w.provider))].map(pid => overview!.providers.find(p => p.id === pid)).filter(Boolean);
  const counts = [
    { label: "Delivered", value: actor.tasks.DELIVERED ?? 0, tone: "allow" },
    { label: "Held", value: actor.tasks.WAITING_POLICY ?? 0, tone: "hold" },
    { label: "Blocked", value: actor.tasks.BLOCKED ?? 0, tone: "block" },
  ];
  return <motion.div className="stack" style={{ gap: 18 }} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
    <section className="metal pad-l">
      <div className="between wrap">
        <div className="row"><Avatar name={actor.name} size={42} /><div><h2 style={{ fontSize: 19 }}>{actor.name}</h2><span className="faint" style={{ fontSize: 12.5 }}>{actor.title}{actor.title && actor.department ? " · " : ""}{actor.department}</span></div></div>
        <div className="row" style={{ gap: 22 }}>{counts.map(c => <div key={c.label} className="kpi"><strong className={`${c.tone}-ink`}>{c.value}</strong><span className="faint">{c.label}</span></div>)}</div>
      </div>
    </section>

    <div className="pair">
      <section className="metal pad">
        <h2 style={{ marginBottom: 12 }}>Workflows and services</h2>
        {actor.workflows.length === 0 ? <p className="faint">No workflows registered.</p> : <div className="stack" style={{ gap: 10 }}>
          {actor.workflows.map(w => {
            const p = overview!.providers.find(item => item.id === w.provider);
            return <Link key={w.id} href={path(workspace, "integrations", w.provider)} className="health-row">
              <ServiceMark id={w.provider} name={p?.name ?? w.provider} size={28} />
              <span style={{ minWidth: 0, flex: 1 }}><span className="ellipsis" style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{w.name}</span>
                <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>to {p?.name ?? w.provider}</span></span>
              {p && <State status={p.status === "APPROVED" ? "ALLOW" : "REVIEW_REQUIRED"} label={p.status === "APPROVED" ? "Approved" : "Needs review"} />}
            </Link>;
          })}
        </div>}
        <p className="faint" style={{ fontSize: 12, marginTop: 12 }}>{providers.length} {providers.length === 1 ? "service" : "services"}. Workflows are registered in the workspace configuration; an agent can’t name a new destination.</p>
      </section>

      <section className="metal pad">
        <div className="section-head"><span className="row"><h2>Permissions</h2><DemoTag /></span></div>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 12 }}>Per-agent switches aren’t part of Privora yet. Today the workflow registry and the rule decide what an agent may send. These toggles are local only and change nothing.</p>
        <div className="stack" style={{ gap: 4 }}>
          {PERMISSIONS.map(p => <label key={p.id} className="toggle-row">
            <span>{p.label}</span>
            <button type="button" role="switch" aria-checked={perms[p.id]} className="switch" onClick={() => setPerms(prev => ({ ...prev, [p.id]: !prev[p.id] }))}><span /></button>
          </label>)}
        </div>
      </section>
    </div>

    <section className="metal pad">
      <div className="section-head"><h2>Recent requests</h2><Link className="link" href={`${path(workspace, "activity")}?actor=${encodeURIComponent(id)}`}>All activity</Link></div>
      {!tasks.data ? <div className="skeleton" style={{ height: 120 }} /> : tasks.data.length === 0 ? <Empty title="No requests yet" /> : <div className="health-list">
        {tasks.data.map(task => <Link key={task.id + task.status} href={path(workspace, "activity", task.id)} className="health-row">
          <span style={{ minWidth: 0, flex: 1 }}><span className="row" style={{ gap: 8 }}><span className="ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>{task.resource.title}</span><Classification value={task.resource.classification} /></span>
            <span className="faint ellipsis" style={{ display: "block", fontSize: 12 }}>{task.workflow.name} → {task.provider.name} · {ago(task.created_at, now)}</span></span>
          <State status={task.status} />
        </Link>)}
      </div>}
    </section>
  </motion.div>;
}

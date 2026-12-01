"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, type Task } from "@/lib/api";
import { DIMENSIONS, plural } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { attention } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { DimCell, RequestTable, ServiceBadge, TeamControl } from "../bits";
import { GuidedTest } from "../guide";
import { ActivityChart, Sparkline, useActivity, useCountUp } from "../activity";
import { GateScene } from "../gate-scene";
import { Dot, Empty, RowLink, Section } from "../ui";
import type { Tone } from "@/lib/state";

export function HomePage() {
  const { workspace, base, overview } = useWorkspace();
  const [hovering, setHovering] = useState(false);
  const tasks = usePoll(signal => api<Task[]>(workspace, "tasks?limit=10", { signal }), 3000, workspace, !hovering);
  const activity = useActivity();
  if (!overview) return null;

  const sandbox = overview.workspace.environment === "sandbox";
  const services = overview.providers;
  const items = attention(overview, base);
  const meeting = services.filter(s => s.status === "APPROVED").length;
  const day = overview.counts_24h;

  const worst = items.find(i => i.tone === "bad") ?? items[0];
  const tone = !services.length ? "neutral" : worst ? (worst.tone === "bad" ? "bad" : "warn") : "ok";
  const toneText = { ok: "text-ok", warn: "text-warn", bad: "text-bad", neutral: "text-faint", info: "text-accent" }[tone];
  const perMinute = (key: "delivered" | "held") => (activity.data?.buckets ?? []).map(b => b[key]);

  return <>
    <section className="hero card mb-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="text-[11px] font-medium tracking-[0.08em] text-muted uppercase">{sandbox ? "Sandbox · fictional company, real enforcement" : "Production · real providers' published terms"}</div>
          <h1 className="mt-1 text-2xl">{overview.workspace.name}</h1>
          <p className="mt-2 flex items-center gap-2.5 text-[15px]">
            <span className={toneText}><span className="live-dot" aria-hidden /></span>
            {!services.length ? "Not watching any services yet."
              : worst ? <span><strong className={toneText}>{items.length === 1 ? "1 thing needs you" : `${items.length} things need you`}.</strong> <span className="text-muted">{worst.title}.</span></span>
              : <span><strong className="text-ok">All clear.</strong> <span className="text-muted">Every service meets your rule, so agents&apos; requests go through.</span></span>}
          </p>
        </div>
        <TeamControl />
      </div>
    </section>

    <Explainer open={sandbox} />

    <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
      <StatCard label="Delivered, last 24 h" value={day.DELIVERED ?? 0} tone={day.DELIVERED ? "ok" : "neutral"} trend={perMinute("delivered")} color="var(--ok)" hint="Requests the receiving service confirmed with its own receipt." />
      <StatCard label="Held right now" value={overview.waiting} tone={overview.waiting ? "warn" : "neutral"} trend={perMinute("held")} color="var(--warn)" hint="Confidential requests waiting because their service's terms don't meet your rule. They resume on their own." />
      <StatCard label="Blocked, last 24 h" value={day.BLOCKED ?? 0} tone={day.BLOCKED ? "bad" : "neutral"} hint="Requests refused outright." />
      <StatCard label="Services meeting your rule" value={meeting} suffix={` of ${services.length}`} tone={services.length && meeting === services.length ? "ok" : services.length ? "warn" : "neutral"} />
    </div>

    {/* The live gateway: every card is one real request, moved only by recorded events. */}
    <div className="gate-host mb-5"><GateScene workspace={workspace} overview={overview} /></div>

    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_400px]">
      <div className="min-w-0">
        <Section title={items.length ? `Needs your attention (${items.length})` : "Needs your attention"} flush>
          {items.length === 0
            ? <p className="flex items-center gap-2 px-4 py-4"><Dot tone="ok" />{services.length
              ? `Nothing. All ${plural(services.length, "service")} meet your rule, so agents' requests go through.`
              : "Nothing yet. Privora isn't watching any services."}</p>
            : <ul className="divide-y divide-line">{items.map(item => <li key={item.id} className="flex items-start gap-3 px-4 py-3">
              <span className="mt-1.5"><Dot tone={item.tone} /></span>
              <div className="min-w-0 flex-1"><div className="font-medium">{item.title}</div><p className="text-[13px] text-muted">{item.detail}</p></div>
              <Link href={item.href} className="btn btn-sm shrink-0">{item.action}<ArrowRight size={12} /></Link>
            </li>)}</ul>}
        </Section>

        <ActivityChart data={activity.data} />

        <Section title="Services" description="Each service's current terms, checked against your rule for confidential documents."
          actions={<Link className="link text-[13px]" href={`${base}/services`}>All services</Link>} flush>
          {services.length === 0
            ? <Empty>{sandbox ? "No services configured." : <>Not watching any services yet. <Link className="link" href={`${base}/services?add=1`}>Add a service&apos;s website</Link>.</>}</Empty>
            : <div className="overflow-x-auto"><table className="tbl">
              <thead><tr><th>Service</th><th>Status</th><th>AI training</th><th>Retention</th><th>Sharing</th><th>Human access</th></tr></thead>
              <tbody>{services.map(service => <RowLink key={service.id} href={`${base}/services/${service.id}`}>
                <td><div className="font-medium">{service.name}</div><div className="text-xs text-faint">{service.category}</div></td>
                <td><ServiceBadge service={service} />{(service.tasks.WAITING_POLICY ?? 0) > 0 && <div className="mt-0.5 text-xs font-medium text-warn">{plural(service.tasks.WAITING_POLICY, "request")} held</div>}</td>
                {DIMENSIONS.map(name => <td key={name}><DimCell short item={service.dimensions.find(d => d.dimension === name)} /></td>)}
              </RowLink>)}</tbody>
            </table></div>}
        </Section>

        <section className="card mb-5 overflow-hidden" onMouseEnter={() => setHovering(true)} onMouseLeave={() => setHovering(false)}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
            <div><h2 className="text-[15px]">Latest requests</h2>
              <p className="text-[13px] text-muted">Each row is one agent sending one document to one service. {hovering ? "Updates paused while your pointer is here." : "Updates every few seconds."}</p></div>
            <Link className="link text-[13px]" href={`${base}/requests`}>All requests</Link>
          </div>
          <RequestTable tasks={tasks.data ?? []} empty={sandbox && !overview.workload.active ? "No requests yet. Start the team to begin the employees' work." : "No requests yet. Requests appear when an agent sends work through Privora's MCP gateway."} />
        </section>
      </div>

      <div className="min-w-0 xl:sticky xl:top-6 xl:self-start">
        {sandbox ? <GuidedTest /> : <ConnectAgents />}
      </div>
    </div>
  </>;
}

function Explainer({ open }: { open: boolean }) {
  return <details open={open} className="card mb-5 text-[13px]">
    <summary className="cursor-pointer px-4 py-2.5 font-medium select-none">How Privora works</summary>
    <ol className="grid gap-3 border-t border-line px-4 py-3 md:grid-cols-3">
      <li><strong>1. Agents send work through Privora.</strong> <span className="text-muted">Every document an AI agent sends to an outside AI service goes through Privora&apos;s MCP gateway first. Each document is registered as public or confidential.</span></li>
      <li><strong>2. Privora reads each service&apos;s privacy terms.</strong> <span className="text-muted">It fetches the published terms regularly and pulls out what they say about AI training, retention, sharing and human access, quoting the exact sentences.</span></li>
      <li><strong>3. Confidential work only goes where the terms meet your rule.</strong> <span className="text-muted">When a service&apos;s terms change and break your rule, its confidential requests are held (not lost). Public work and other services keep going.</span></li>
    </ol>
  </details>;
}

function ConnectAgents() {
  const { overview, base } = useWorkspace();
  const change = overview?.latest_change;
  return <>
    <Section title="Latest policy change">
      {change ? <p className="text-[13px]"><strong>{change.service}</strong> published version {change.version}. <Link className="link" href={`${base}/changes/${change.id}`}>See what changed</Link></p>
        : <p className="text-[13px] text-muted">No service has changed its terms since Privora started watching.</p>}
    </Section>
    <Section title="Connect an agent">
      <div className="space-y-2 text-[13px] text-muted">
        <p>Agents reach services only through Privora&apos;s MCP endpoint. Each agent has its own token in <span className="kbd">secrets/{overview?.workspace.id}-actors.env</span>.</p>
        <p>For Claude Code: <span className="kbd">claude mcp add --transport http privora http://127.0.0.1:8001/mcp/ --header &quot;Authorization: Bearer &lt;token&gt;&quot;</span></p>
        <p>Which agent may send which documents where is set in <Link className="link" href={`${base}/rules`}>Rules &amp; setup</Link>.</p>
      </div>
    </Section>
  </>;
}

function StatCard({ label, value, suffix, tone, trend, color, hint }: { label: string; value: number; suffix?: string; tone: Tone; trend?: number[]; color?: string; hint?: string }) {
  const shown = useCountUp(value);
  const text = { ok: "text-ok", warn: "text-warn", bad: "text-bad", neutral: "text-fg", info: "text-accent" }[tone];
  return <div className="card flex items-end justify-between gap-2 px-4 py-3" title={hint}>
    <div><div className="text-xs text-muted">{label}</div>
      <div className={`mt-0.5 text-[26px] leading-tight font-semibold tabular-nums ${text}`}>{shown.toLocaleString()}<span className="text-base font-medium text-muted">{suffix}</span></div></div>
    {trend && color && <Sparkline values={trend} color={color} />}
  </div>;
}

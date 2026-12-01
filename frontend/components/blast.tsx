"use client";

import { Download } from "lucide-react";
import { api, type BlastRadius as Radius } from "@/lib/api";
import { dateTime, plural } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { Badge, Classification, Section } from "./ui";

type Entry = Radius["versions"][number];

function bytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

/** The exposure list as CSV, for whoever has to follow up with the provider. */
function download(radius: Radius, version?: number | null) {
  const rows = [["terms_version", "document_id", "document", "classification", "deliveries", "bytes", "first_sent", "last_sent", "sent_by"]];
  for (const entry of radius.versions.filter(item => version == null || item.version === version)) {
    for (const doc of entry.documents) {
      rows.push([String(entry.version ?? ""), doc.id, doc.title, doc.classification, String(doc.deliveries), String(doc.bytes), doc.first ?? "", doc.last ?? "", doc.agents.join("; ")]);
    }
  }
  const csv = rows.map(row => row.map(cell => /[",\n]/.test(cell) ? `"${cell.replaceAll('"', '""')}"` : cell).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
  link.download = `privora-blast-radius-${radius.service.id}${version != null ? `-v${version}` : ""}.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
}

/**
 * What a provider has already received, by the version of its terms each delivery was decided under.
 * On a policy change, `version` is the earlier version: everything that left under it was sent on terms
 * that no longer apply. Deliveries can't be recalled; this says exactly what and who.
 */
export function BlastRadius({ workspace, serviceId, version, mode }: { workspace: string; serviceId: string; version?: number | null; mode: "change" | "service" }) {
  const { data, error } = usePoll(signal => api<Radius>(workspace, `services/${serviceId}/blast-radius`, { signal }), 8000, `${workspace}:blast:${serviceId}`);
  if (!data) return error ? <Section title="Blast radius"><p className="text-[13px] text-bad">{error.message}</p></Section> : null;
  const entries = mode === "change" ? data.versions.filter(item => item.version === version) : data.versions;
  const entry = entries[0];
  const confidentialDocs = entries.flatMap(item => item.documents.filter(doc => doc.classification === "CONFIDENTIAL"));
  const confidential = entries.reduce((total, item) => total + item.confidential_deliveries, 0);
  const documents = new Set(confidentialDocs.map(doc => doc.id));
  const senders = entries.flatMap(item => item.agents.filter(agent => agent.confidential_deliveries > 0));
  const agents = new Set(senders.map(agent => agent.name));
  const teams = new Set(senders.map(agent => agent.department).filter(Boolean));
  const size = confidentialDocs.reduce((sum, doc) => sum + doc.bytes, 0);
  const nextUp = data.registered.documents.filter(doc => doc.classification === "CONFIDENTIAL");
  const name = data.service.name;

  return <Section title={<span className="flex items-center gap-2">Blast radius {confidential > 0 ? <Badge tone="bad">{plural(confidential, "confidential delivery", "confidential deliveries")}</Badge> : <Badge tone="ok">nothing to follow up</Badge>}</span>}
    description={mode === "change"
      ? `What ${name} already received while version ${version} of its terms applied${entry ? ` (${dateTime(entry.from)} to ${entry.until ? dateTime(entry.until) : "now"})` : ""}. Those terms no longer apply. Deliveries can't be recalled, but every one is recorded with the terms it was sent under, so you know exactly what to follow up on.`
      : `Everything ${name} has received through Privora, by the version of its terms each delivery was decided under. If its terms stopped meeting your rule today, this is your exposure.`}
    actions={confidential > 0 ? <button type="button" className="btn" onClick={() => download(data, mode === "change" ? version : null)}><Download size={14} />Exposure list (CSV)</button> : undefined}>

    {mode === "change" && confidential === 0
      ? <p className="text-[14px] text-muted">No confidential document reached {name} under version {version}{data.held.tasks ? `; ${plural(data.held.tasks, "request is", "requests are")} held now and were never sent` : ""}.</p>
      : <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Figure label={mode === "change" ? "Confidential deliveries under the old terms" : "Confidential deliveries so far"} value={confidential} tone="bad" />
        <Figure label="Distinct confidential documents" value={documents.size} tone="bad" />
        <Figure label={`Agents${teams.size ? ` in ${plural(teams.size, "team")}` : ""}`} value={agents.size} tone="bad" />
        <Figure label="Confidential content" value={bytes(size)} />
        <Figure label="Held now, never sent" value={data.held.tasks} tone={data.held.tasks ? "warn" : undefined} />
      </div>}

    {(confidential > 0 || data.held.tasks > 0) && <div className="mt-4"><BlastMap name={name} entries={entries} held={data.held.documents} /></div>}

    {entries.some(item => item.documents.length > 0) && <div className="mt-4 divide-y divide-line border-t border-line">
      {entries.map((item, index) => item.documents.length > 0 && <details key={String(item.version)} open={mode === "change" ? item.confidential_deliveries > 0 : index === 0} className="group py-2">
        <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-x-3 gap-y-1 py-1 text-[13.5px] select-none [&::-webkit-details-marker]:hidden">
          <span className="text-faint transition-transform group-open:rotate-90">›</span>
          <span className="font-medium">{mode === "service" ? `Terms version ${item.version ?? "unknown"}` : "What was sent"}</span>
          {mode === "service" && <span className="text-muted">{dateTime(item.from)} to {item.until ? dateTime(item.until) : "now"}{item.version === data.approved_version ? " · approved now" : ""}</span>}
          <span className={item.confidential_deliveries ? "text-bad" : "text-faint"}>{item.confidential_deliveries} confidential</span>
          <span className="text-faint">· {item.deliveries - item.confidential_deliveries} public · {plural(item.documents.length, "document")}</span>
        </summary>
        <div className="mt-2 overflow-x-auto"><table className="tbl">
          <thead><tr><th>Document</th><th>Sent</th><th>By</th><th>Last sent</th></tr></thead>
          <tbody>{item.documents.slice(0, 12).map(doc => <tr key={doc.id}>
            <td><div className="font-medium">{doc.title}</div><div className="mt-0.5"><Classification value={doc.classification} /></div></td>
            <td className="tabular-nums">{doc.deliveries}× <span className="text-faint">· {bytes(doc.bytes)}</span></td>
            <td className="text-muted">{doc.agents.join(", ")}</td>
            <td className="text-muted tabular-nums">{dateTime(doc.last)}</td>
          </tr>)}</tbody>
        </table></div>
        {item.documents.length > 12 && <p className="mt-1 text-[13px] text-faint">and {item.documents.length - 12} more in the CSV</p>}
      </details>)}
    </div>}

    {data.held.documents.length > 0 && <p className="mt-4 text-[13.5px]"><span className="font-medium">Stopped by Privora: </span>
      <span className="text-muted">{data.held.documents.slice(0, 6).map(doc => `${doc.title} (${doc.held}×)`).join(", ")}{data.held.documents.length > 6 ? ` and ${data.held.documents.length - 6} more` : ""}. These wait and were never sent.</span></p>}
    {mode === "service" && nextUp.length > 0 && <p className="mt-3 text-[13.5px]"><span className="font-medium">Could be sent next: </span>
      <span className="text-muted">{plural(nextUp.length, "confidential document is", "confidential documents are")} registered for {plural(data.registered.workflows, "workflow")} to {name} ({data.registered.agents.join(", ")}): {nextUp.slice(0, 5).map(doc => doc.title).join(", ")}{nextUp.length > 5 ? "…" : ""}.</span></p>}
  </Section>;
}

function Figure({ label, value, tone }: { label: string; value: number | string; tone?: "bad" | "warn" }) {
  const color = tone === "bad" && value ? "text-bad" : tone === "warn" ? "text-warn" : "text-fg";
  return <div className="rounded-lg border border-line px-3 py-2.5">
    <div className="text-xs text-muted">{label}</div>
    <div className={`mt-0.5 text-2xl font-semibold tabular-nums ${value ? color : "text-faint"}`}>{value}</div>
  </div>;
}

/**
 * The blast radius as a picture: the service in the centre, the documents that reached it on the first
 * ring (red for confidential, sized by how often they were sent), held documents as dashed amber circles
 * that never crossed, and the agents who sent them on a row underneath, each under its own documents.
 */
function BlastMap({ name, entries, held }: { name: string; entries: Entry[]; held: Radius["held"]["documents"] }) {
  const merged = new Map<string, { id: string; title: string; confidential: boolean; deliveries: number; agents: Set<string> }>();
  for (const entry of entries) for (const doc of entry.documents) {
    const item = merged.get(doc.id) ?? { id: doc.id, title: doc.title, confidential: doc.classification === "CONFIDENTIAL", deliveries: 0, agents: new Set<string>() };
    item.deliveries += doc.deliveries;
    doc.agents.forEach(agent => item.agents.add(agent));
    merged.set(doc.id, item);
  }
  const sent = [...merged.values()].sort((a, b) => Number(b.confidential) - Number(a.confidential) || b.deliveries - a.deliveries).slice(0, 9);
  const stopped = held.filter(doc => !merged.has(doc.id)).slice(0, 4);
  const docs = [
    ...sent.map(doc => ({ ...doc, held: 0 })),
    ...stopped.map(doc => ({ id: doc.id, title: doc.title, confidential: true, deliveries: 0, held: doc.held, agents: new Set(doc.agents) })),
  ];
  const W = 720, H = 450, cx = W / 2, cy = 190;
  const most = Math.max(1, ...docs.map(doc => doc.deliveries || doc.held));
  const docAt = new Map(docs.map((doc, index) => {
    const angle = -Math.PI / 2 + (index / Math.max(docs.length, 1)) * Math.PI * 2;
    return [doc.id, { x: cx + Math.cos(angle) * 152, y: cy + Math.sin(angle) * 105 }];
  }));
  const meanX = (agent: string) => {
    const xs = docs.filter(doc => doc.agents.has(agent)).map(doc => docAt.get(doc.id)!.x);
    return xs.reduce((a, b) => a + b, 0) / Math.max(xs.length, 1);
  };
  const agents = [...new Set(docs.flatMap(doc => [...doc.agents]))].slice(0, 8).sort((a, b) => meanX(a) - meanX(b));
  const agentAt = new Map(agents.map((agent, index) => [agent, { x: (W / (agents.length + 1)) * (index + 1), y: H - 22 }]));
  const short = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

  return <figure className="blast-map mx-auto my-0 max-w-[760px]">
    <svg viewBox={`0 0 ${W} ${H}`} role="img" className="block h-auto w-full overflow-visible"
      aria-label={`${name} at the centre; ${sent.length} documents reached it, ${stopped.length} were held, sent by ${agents.length} agents`}>
      {[60, 105, 150].map((r, i) => <ellipse key={r} className={`blast-ring ring-${i}`} cx={cx} cy={cy} rx={r * 1.45} ry={r} />)}
      {docs.map(doc => [...doc.agents].filter(agent => agentAt.has(agent)).map(agent => {
        const from = agentAt.get(agent)!, to = docAt.get(doc.id)!;
        return <line key={doc.id + agent} className={`blast-link ${doc.held ? "held" : doc.confidential ? "confidential" : ""}`} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />;
      }))}
      {docs.filter(doc => !doc.held).map(doc => {
        const at = docAt.get(doc.id)!;
        return <line key={`spoke-${doc.id}`} className={`blast-spoke ${doc.confidential ? "confidential" : ""}`} x1={at.x} y1={at.y} x2={cx} y2={cy} />;
      })}
      <circle className="blast-core" cx={cx} cy={cy} r={34} />
      <text className="blast-core-label" x={cx} y={cy + 4} textAnchor="middle">{short(name, 12)}</text>
      {docs.map((doc, index) => {
        const at = docAt.get(doc.id)!;
        const r = 7 + 13 * Math.sqrt((doc.deliveries || doc.held) / most);
        const anchor = at.x < cx - 8 ? "end" : at.x > cx + 8 ? "start" : "middle";
        const dx = anchor === "end" ? -(r + 6) : anchor === "start" ? r + 6 : 0;
        const dy = anchor === "middle" ? (at.y < cy ? -r - 8 : r + 14) : 4;
        return <g key={doc.id} className="blast-node" style={{ animationDelay: `${120 + index * 60}ms` }}>
          <circle cx={at.x} cy={at.y} r={r} className={doc.held ? "held" : doc.confidential ? "confidential" : "public"} />
          <text x={at.x + dx} y={at.y + dy} textAnchor={anchor} className="blast-doc">
            {short(doc.title, 26)}<tspan className="blast-count">{doc.held ? `  held ${doc.held}×` : `  ${doc.deliveries}×`}</tspan>
          </text>
        </g>;
      })}
      {agents.map(agent => {
        const at = agentAt.get(agent)!;
        return <g key={agent}>
          <rect className="blast-agent" x={at.x - 50} y={at.y - 12} width={100} height={24} rx={12} />
          <text className="blast-agent-label" x={at.x} y={at.y + 4} textAnchor="middle">{short(agent, 15)}</text>
        </g>;
      })}
    </svg>
    <figcaption className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      <span className="inline-flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-full bg-bad" />confidential, reached {name}</span>
      <span className="inline-flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-full bg-faint" />public</span>
      <span className="inline-flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-full border-[1.5px] border-dashed border-warn" />held, never sent</span>
      <span className="text-faint">size: how often it was sent</span>
    </figcaption>
  </figure>;
}

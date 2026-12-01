"use client";

import type { BlastRadius as Radius } from "@/lib/api";

type Entry = Radius["versions"][number];

/**
 * The blast radius as a picture: the service in the centre, the documents that reached it on the first
 * ring (red for confidential, sized by how often they were sent), the agents who sent them on the outer
 * ring, and held documents as dashed amber circles that never crossed.
 */
export function BlastMap({ name, entries, held }: { name: string; entries: Entry[]; held: Radius["held"]["documents"] }) {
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
  const agents = [...new Set(docs.flatMap(doc => [...doc.agents]))].slice(0, 8);
  const W = 720, H = 450, cx = W / 2, cy = 190;
  const most = Math.max(1, ...docs.map(doc => doc.deliveries || doc.held));
  const place = (index: number, count: number, radius: number, offset = 0) => {
    const angle = -Math.PI / 2 + offset + (index / Math.max(count, 1)) * Math.PI * 2;
    return { x: cx + Math.cos(angle) * radius * 1.45, y: cy + Math.sin(angle) * radius };
  };
  const docAt = new Map(docs.map((doc, index) => [doc.id, place(index, docs.length, 105)]));
  // Agents sit on their own row under the rings, so their labels never cover a document's.
  // Each agent sits under the documents it sent, so the lines don't cross.
  const meanX = (agent: string) => {
    const xs = docs.filter(doc => doc.agents.has(agent)).map(doc => docAt.get(doc.id)!.x);
    return xs.reduce((a, b) => a + b, 0) / Math.max(xs.length, 1);
  };
  const ordered = [...agents].sort((a, b) => meanX(a) - meanX(b));
  const agentAt = new Map(ordered.map((agent, index) => [agent, { x: (W / (ordered.length + 1)) * (index + 1), y: H - 22 }]));
  const anchorFor = (x: number) => (x < cx - 8 ? "end" : x > cx + 8 ? "start" : "middle");
  const short = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

  return <figure className="blast-map" style={{ margin: 0 }}>
    <svg viewBox={`0 0 ${W} ${H}`} role="img"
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
        const anchor = anchorFor(at.x);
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
    <figcaption className="blast-legend">
      <span><i className="confidential" />confidential, reached {name}</span>
      <span><i className="public" />public</span>
      <span><i className="held" />held, never sent</span>
      <span className="faint">size: how often it was sent</span>
    </figcaption>
  </figure>;
}

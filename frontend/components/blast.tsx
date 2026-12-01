"use client";

import { Download } from "lucide-react";
import { api, type BlastRadius as Radius } from "@/lib/api";
import { usePoll } from "@/lib/hooks";
import { BlastMap } from "./blast-map";
import { Classification } from "./ui";

function bytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function day(value: string | null) {
  return value ? new Date(value).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "now";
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
 * What a provider has already received, and what is stopped. On a policy change, `version` is the
 * earlier version: everything that left under it was sent on terms that no longer apply.
 */
export function BlastRadius({ workspace, serviceId, version, mode }: { workspace: string; serviceId: string; version?: number | null; mode: "change" | "service" }) {
  const { data, error } = usePoll(signal => api<Radius>(workspace, `services/${serviceId}/blast-radius`, { signal }), 8000, workspace + serviceId);
  if (!data) return error ? <p className="message error">{error.message}</p> : null;
  const entries = mode === "change" ? data.versions.filter(item => item.version === version) : data.versions;
  const entry = entries[0];
  const confidential = entries.reduce((total, item) => total + item.confidential_deliveries, 0);
  const documents = new Set(entries.flatMap(item => item.documents.filter(doc => doc.classification === "CONFIDENTIAL").map(doc => doc.id)));
  const agents = new Set(entries.flatMap(item => item.agents.filter(agent => agent.confidential_deliveries > 0).map(agent => agent.name)));
  const teams = new Set(entries.flatMap(item => item.agents.filter(agent => agent.confidential_deliveries > 0).map(agent => agent.department).filter(Boolean)));
  const size = entries.reduce((total, item) => total + item.documents.filter(doc => doc.classification === "CONFIDENTIAL").reduce((sum, doc) => sum + doc.bytes, 0), 0);
  const nextUp = data.registered.documents.filter(doc => doc.classification === "CONFIDENTIAL");
  const name = data.service.name;

  return <section className="panel panel-pad" style={{ display: "grid", gap: 18 }} aria-label="Blast radius">
    <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "flex-start" }}>
      <div style={{ display: "grid", gap: 4 }}>
        <h3>Blast radius</h3>
        <p className="muted" style={{ maxWidth: 640 }}>{mode === "change"
          ? `What ${name} already received while version ${version} of its terms applied${entry ? ` (${day(entry.from)} to ${day(entry.until)})` : ""}. Those terms no longer apply. Deliveries can’t be recalled, but every one is recorded, so you know exactly what to follow up on.`
          : `Everything ${name} has received through Privora, by the version of its terms it was sent under. If its terms stopped meeting your rule today, this is your exposure.`}</p>
      </div>
      {confidential > 0 && <button className="btn" onClick={() => download(data, mode === "change" ? version : null)}><Download size={14} aria-hidden="true" />Exposure list (CSV)</button>}
    </div>

    {mode === "change" && confidential === 0 ? <p style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 15 }}>
      <span className="pill allow">Nothing to follow up</span>
      <span className="muted">No confidential document reached {name} under version {version}{data.held.tasks ? `; ${data.held.tasks} held now, never sent` : ""}.</span>
    </p> : <div style={{ display: "flex", gap: 34, flexWrap: "wrap" }}>
      <Figure value={confidential} label={mode === "change" ? "confidential deliveries under the old terms" : "confidential deliveries so far"} tone="block" />
      <Figure value={documents.size} label="distinct confidential documents" tone="block" />
      <Figure value={agents.size} label={`agents${teams.size ? ` in ${teams.size} team${teams.size === 1 ? "" : "s"}` : ""}`} tone="block" />
      <Figure value={data.held.tasks} label={`held now, never sent`} tone="hold" />
      {size > 0 && <div style={{ display: "grid", gap: 2 }}><span className="num" style={{ fontSize: 28, fontWeight: 600 }}>{bytes(size)}</span><span className="faint" style={{ fontSize: 13 }}>of confidential content</span></div>}
    </div>}

    {mode === "service" && confidential === 0 && <p className="faint">No confidential document has reached {name} yet.</p>}

    {(confidential > 0 || data.held.tasks > 0) && <BlastMap name={name} entries={entries} held={data.held.documents} />}

    {entries.map((item, index) => item.documents.length > 0 && <details key={String(item.version)} open={mode === "change" ? item.confidential_deliveries > 0 : index === 0}
      style={{ display: "grid", gap: 8, borderTop: "1px solid var(--line)", paddingTop: 10 }}>
      <summary style={{ cursor: "pointer", fontSize: 13.5, display: "flex", gap: 10, flexWrap: "wrap", alignItems: "baseline" }}>
        <strong style={{ fontWeight: 600 }}>{mode === "service" ? `Terms version ${item.version ?? "unknown"}` : "What was sent"}</strong>
        {mode === "service" && <span className="faint">{day(item.from)} to {day(item.until)}{item.version === data.approved_version ? " · approved now" : ""}</span>}
        <span style={{ color: item.confidential_deliveries ? "var(--block)" : "var(--ink-3)" }}>{item.confidential_deliveries} confidential</span>
        <span className="faint">· {item.deliveries - item.confidential_deliveries} public · {item.documents.length} document{item.documents.length === 1 ? "" : "s"}</span>
      </summary>
      <table className="table" style={{ marginTop: 8 }}>
        <thead><tr><th>Document</th><th>Sent</th><th className="hide-sm">By</th><th className="hide-sm" style={{ textAlign: "right" }}>Last sent</th></tr></thead>
        <tbody>{item.documents.slice(0, 12).map(doc => <tr key={doc.id}>
          <td><span style={{ display: "grid", gap: 3 }}>{doc.title}<span><Classification value={doc.classification} /></span></span></td>
          <td className="num">{doc.deliveries}× <span className="faint">· {bytes(doc.bytes)}</span></td>
          <td className="hide-sm muted">{doc.agents.join(", ")}</td>
          <td className="hide-sm faint num" style={{ textAlign: "right" }}>{day(doc.last)}</td>
        </tr>)}</tbody>
      </table>
      {item.documents.length > 12 && <span className="faint" style={{ fontSize: 13 }}>and {item.documents.length - 12} more in the CSV</span>}
    </details>)}

    {data.held.documents.length > 0 && <div style={{ display: "grid", gap: 6 }}>
      <strong style={{ fontSize: 14 }}>Stopped by Privora</strong>
      <p className="muted" style={{ fontSize: 14 }}>{data.held.documents.slice(0, 6).map(doc => `${doc.title} (${doc.held}×)`).join(", ")}{data.held.documents.length > 6 ? ` and ${data.held.documents.length - 6} more` : ""}. These wait and were never sent.</p>
    </div>}

    {mode === "service" && nextUp.length > 0 && <div style={{ display: "grid", gap: 6 }}>
      <strong style={{ fontSize: 14 }}>Could be sent next</strong>
      <p className="muted" style={{ fontSize: 14 }}>{nextUp.length} confidential document{nextUp.length === 1 ? " is" : "s are"} registered for {data.registered.workflows} workflow{data.registered.workflows === 1 ? "" : "s"} to {name} ({data.registered.agents.join(", ")}): {nextUp.slice(0, 5).map(doc => doc.title).join(", ")}{nextUp.length > 5 ? "…" : ""}.</p>
    </div>}
  </section>;
}

function Figure({ value, label, tone }: { value: number; label: string; tone: "block" | "hold" }) {
  return <div style={{ display: "grid", gap: 2 }}>
    <span className="num" style={{ fontSize: 28, fontWeight: 600, color: value ? `var(--${tone})` : "var(--ink-3)" }}>{value}</span>
    <span className="faint" style={{ fontSize: 13, maxWidth: 190 }}>{label}</span>
  </div>;
}

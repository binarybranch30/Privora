"use client";

import { X } from "lucide-react";
import { Fragment, useState } from "react";
import { api, type TaskDetail } from "@/lib/api";
import { clock, reason, STATUS_LABEL, tone } from "@/lib/format";
import { href, useDialog, useNow, usePoll } from "@/lib/hooks";
import { Classification, HoldMeter, Pill, ServiceRoute, Trace } from "./ui";

export function TaskDrawer({ workspace, taskId, close }: { workspace: string; taskId: string; close: () => void }) {
  const { data, error } = usePoll(signal => api<TaskDetail>(workspace, `tasks/${taskId}`, { signal }), 2500, workspace + taskId);
  const ref = useDialog<HTMLElement>(close);
  const now = useNow(5000);
  const decision = data ? [...data.events].reverse().find(event => event.trace) : undefined;
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState("");
  async function cancel() {
    setCancelling(true);
    setCancelError("");
    try { await api(workspace, `tasks/${taskId}/cancel`, { body: {} }); } catch (failure) { setCancelError((failure as Error).message); } finally { setCancelling(false); }
  }
  return <>
    <div className="scrim" onClick={close} />
    <aside ref={ref} className="drawer" role="dialog" aria-modal="true" aria-label="Request details">
      <div className="drawer-head">
        <div style={{ display: "grid", gap: 6 }}>
          {data ? <>
            <h2>{data.resource.title}</h2>
            <span className="muted">{data.actor.name} → {data.provider.name} · {data.workflow.name}</span>
            {data.rerouted_from && <span className="muted" style={{ fontSize: 13 }}><ServiceRoute task={data} /></span>}
            <span style={{ display: "flex", gap: 8 }}><Pill status={data.status} /><Classification value={data.resource.classification} /></span>
            <HoldMeter hold={data.hold} now={now} />
          </> : <h2>{error ? "Couldn’t load this request" : "Loading…"}</h2>}
        </div>
        <button className="btn" onClick={close} aria-label="Close"><X size={16} /></button>
      </div>
      {data && <div style={{ display: "grid", gap: 30 }}>
        {data.reason && <p style={{ fontSize: 15 }}>{reason(data.reason)}.{data.status === "WAITING_POLICY" &&
          " It is kept safely and will continue on its own once the terms meet the rule again, or when a reviewer approves them."}</p>}
        {data.fallback === "REDACTED" && <p className="message" style={{ fontSize: 13 }} data-testid="redacted-fallback">
          Sent as a redacted copy after waiting past its hold limit.</p>}
        {(data.status === "WAITING_POLICY" || data.status === "QUEUED") && <section style={{ display: "grid", gap: 8, justifyItems: "start" }}>
          <button className="btn stop" onClick={() => void cancel()} disabled={cancelling}>{cancelling ? "Cancelling…" : "Cancel this request"}</button>
          <span className="faint" style={{ fontSize: 12 }}>The document is never sent. The agent sees the request as cancelled.</span>
          {cancelError && <p className="message error" role="alert">{cancelError}</p>}
        </section>}
        {decision?.trace && <section><h3 style={{ marginBottom: 10 }}>Why Privora decided this</h3><Trace steps={decision.trace} /></section>}
        {data.receipt?.result && <section className="result"><h3>What {data.provider.name} returned</h3><ResultView result={data.receipt.result} />
          <span className="faint" style={{ fontSize: 12 }}>Receipt recorded by {data.receipt.receiver} · {data.receipt.byte_count} bytes · {clock(data.receipt.received_at)}</span></section>}
        <section><h3 style={{ marginBottom: 10 }}>History</h3>
          <div className="timeline">{data.events.map(event => <div className="tl" key={event.id}>
            <span className="faint num">{clock(event.at)}</span><i className={tone(event.status)} />
            <span>{STATUS_LABEL[event.status] ?? event.status}{event.reason && event.status !== "QUEUED" ? <span className="faint"> · {reason(event.reason)}</span> : null}
              {event.policy_change_id && <> · <a href={href(workspace, "changes", event.policy_change_id)} onClick={close}>policy change</a></>}</span>
          </div>)}</div>
        </section>
      </div>}
    </aside>
  </>;
}

function ResultView({ result }: { result: Record<string, unknown> }) {
  const kind = result.kind as string;
  if (kind === "code_review") {
    const findings = (result.findings as { line: number; severity: string; title: string; snippet: string }[]) ?? [];
    const summary = result.summary as Record<string, number>;
    return <div>
      <p style={{ marginBottom: 8 }}><strong style={{ textTransform: "capitalize" }}>{String(result.verdict)}</strong>
        <span className="muted"> · {summary.high} high, {summary.medium} medium, {summary.low} low</span></p>
      {findings.slice(0, 8).map((item, i) => <div className="finding" key={i}>
        <span className={"pill " + (item.severity === "high" ? "block" : item.severity === "medium" ? "hold" : "neutral")}>line {item.line}</span>
        <span>{item.title}<div className="mono faint" style={{ marginTop: 4 }}>{item.snippet}</div></span>
      </div>)}
    </div>;
  }
  if (kind === "invoice") {
    const fields = result.fields as Record<string, string | null>;
    const totals = result.totals as Record<string, string>;
    const checks = (result.checks as { check: string; ok: boolean; expected: string; observed: string }[]) ?? [];
    return <div style={{ display: "grid", gap: 10 }}>
      <p><strong style={{ textTransform: "capitalize" }}>{String(result.status)}</strong></p>
      <dl className="result-grid">
        <dt>Invoice</dt><dd>{fields.invoice_number ?? "—"}</dd><dt>Vendor</dt><dd>{fields.vendor ?? "—"}</dd>
        <dt>Due</dt><dd>{fields.due_date ?? "—"}</dd><dt>Total</dt><dd className="num">{String(result.currency)} {totals.total ?? "—"}</dd>
        <dt>Line items</dt><dd>{(result.line_items as unknown[]).length}</dd>
      </dl>
      {checks.map(check => <div key={check.check} className="muted" style={{ fontSize: 13 }}>
        <span className={"pill " + (check.ok ? "allow" : "block")}>{check.ok ? "ok" : "mismatch"}</span> {check.check}
        {!check.ok && <span className="faint"> · expected {check.expected}, found {check.observed}</span>}</div>)}
    </div>;
  }
  if (kind === "ticket") {
    return <dl className="result-grid">
      <dt>Category</dt><dd style={{ textTransform: "capitalize" }}>{String(result.category).replace("_", " ")}</dd>
      <dt>Priority</dt><dd>{String(result.priority)}</dd><dt>Route to</dt><dd>{String(result.route_to)}</dd>
      <dt>Sentiment</dt><dd>{String(result.sentiment)}</dd><dt>Summary</dt><dd className="muted">{String(result.summary)}</dd>
    </dl>;
  }
  if (kind === "contract") {
    const clauses = result.clauses as Record<string, string>;
    const risks = result.risks as string[];
    return <div style={{ display: "grid", gap: 10 }}>
      <p><strong style={{ textTransform: "capitalize" }}>{String(result.recommendation)}</strong>
        {risks.length > 0 && <span className="muted"> · risks: {risks.join(", ")}</span>}</p>
      <dl className="result-grid">{Object.entries(clauses).slice(0, 6).map(([key, value]) =>
        <Fragment key={key}><dt style={{ textTransform: "capitalize" }}>{key.replaceAll("_", " ")}</dt><dd className="muted">{value}</dd></Fragment>)}</dl>
    </div>;
  }
  if (kind === "provider_response") {
    const usage = result.usage as { input_tokens?: number; output_tokens?: number } | undefined;
    return <div style={{ display: "grid", gap: 8 }}>
      <span className="faint" style={{ fontSize: 12 }}>{String(result.provider ?? "Provider")} · {String(result.model ?? "")}
        {usage?.input_tokens != null && ` · ${usage.input_tokens} in / ${usage.output_tokens ?? 0} out tokens`}</span>
      <div className="panel panel-pad muted" style={{ whiteSpace: "pre-wrap", maxHeight: 420, overflowY: "auto", fontSize: 13, lineHeight: 1.65 }}>{String(result.text ?? "")}</div>
    </div>;
  }
  if (kind === "summary") {
    const actions = result.action_items as string[];
    return <div style={{ display: "grid", gap: 8 }}>
      <p className="muted">{String(result.summary)}</p>
      {actions.length > 0 && <ul style={{ margin: 0, paddingLeft: 18 }} className="muted">{actions.slice(0, 5).map(item => <li key={item}>{item}</li>)}</ul>}
    </div>;
  }
  return <pre className="mono muted">{JSON.stringify(result, null, 2)}</pre>;
}

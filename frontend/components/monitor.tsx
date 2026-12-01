"use client";

// Monitor health: is Privora still reading every watched terms page? Driven by GET /api/monitor,
// which reports the server's own view of each source; the countdown only interpolates between polls.

import { ArrowRight, RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { api, ApiError, type MonitorHealth, type MonitorService } from "@/lib/api";
import { ago, duration } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { fetchProblem } from "./add-provider";
import { Empty, Pill } from "./ui";
import { TypeText } from "./type-text";

const PROBLEM = new Set(["FAILING", "EXPIRED", "UNREADABLE", "LATE"]);

/** Poll the monitor at about half the check interval (2–15 s), remembering when each answer arrived. */
export function useMonitor(workspace: string, checkSeconds: number) {
  const interval = Math.min(15000, Math.max(2000, checkSeconds * 500));
  return usePoll(async signal => ({ health: await api<MonitorHealth>(workspace, "monitor", { signal }), at: Date.now() }), interval, workspace);
}

/** Seconds of grace left now, counted down from the server's figure since it arrived. */
function graceLeft(item: MonitorService, receivedAt: number, now: number) {
  if (item.grace_remaining_seconds === null) return null;
  return Math.max(0, item.grace_remaining_seconds - Math.floor((now - receivedAt) / 1000));
}

/** What the state means, in plain words. */
export function explain(item: MonitorService) {
  const problem = fetchProblem(item.fetch_status);
  switch (item.state) {
    case "OK": return "Read normally";
    case "PENDING": return "Not read yet";
    case "FAILING": return `The latest read failed: ${problem}`;
    case "EXPIRED": return item.fetch_status === "OK" || item.fetch_status === "PENDING"
      ? "No successful read within the grace period" : `Can’t be read (${problem}) and the grace period is over`;
    case "UNREADABLE": return `Never read successfully: ${problem}`;
    case "LATE": return `No read attempt for ${duration(item.seconds_since_attempt ?? 0)}; the monitor may have stopped`;
  }
}

function tone(state: MonitorService["state"]) {
  return state === "OK" ? "APPROVED" : state === "PENDING" ? "NEUTRAL" : state === "FAILING" || state === "LATE" ? "WAITING_POLICY" : "BLOCKED";
}

const LABEL: Record<MonitorService["state"], string> = {
  OK: "Healthy", PENDING: "Waiting", FAILING: "Read failing", EXPIRED: "Grace over", UNREADABLE: "Can’t read", LATE: "Monitor late",
};

/** One line about what the grace period means for this source right now. */
function consequence(item: MonitorService, left: number | null) {
  if (item.state === "EXPIRED" || item.state === "UNREADABLE") return `Confidential work to ${item.name} waits until its terms are read again. Public work continues.`;
  if (left === null) return "";
  return `The last version read keeps deciding for ${duration(left)}; after that, confidential work to ${item.name} waits.`;
}

/** The banner on the overview: shown while any watched source is failing, late or past its grace period. */
export function MonitorBanner({ workspace, checkSeconds }: { workspace: string; checkSeconds: number }) {
  const { data } = useMonitor(workspace, checkSeconds);
  const now = useNow(1000);
  const problems = data?.health.services.filter(item => PROBLEM.has(item.state)) ?? [];
  // Rendered (empty) even when healthy, so screen readers announce the banner when it appears.
  return <div aria-live="polite" aria-atomic="true" className="monitor-banner-host">
    {problems.length > 0 && data && (() => {
      const first = problems[0];
      const severe = problems.some(item => item.state === "EXPIRED" || item.state === "UNREADABLE");
      const left = graceLeft(first, data.at, now);
      const names = problems.map(item => item.name);
      const who = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
      return <div className={"monitor-banner " + (severe ? "severe" : "warn")} data-testid="monitor-banner">
        <TriangleAlert size={20} className="ico" aria-hidden="true" />
        <div style={{ display: "grid", gap: 2, minWidth: 0 }}>
          <strong>{problems.length === 1 ? `Privora can’t keep ${who}’s terms current` : `Privora can’t keep the terms of ${who} current`}</strong>
          <span>{explain(first)}. {problems.length === 1 ? consequence(first, left) : severe
            ? "Confidential work to the services past their grace period waits until their terms are read again. Public work continues."
            : left === null ? "" : `The last versions read keep deciding for ${duration(left)}; after that, confidential work to these services waits.`}</span>
        </div>
        <a className="btn" href={href(workspace, "monitor")}>Monitor health<ArrowRight size={14} aria-hidden="true" /></a>
      </div>;
    })()}
  </div>;
}

export function MonitorView({ workspace, checkSeconds }: { workspace: string; checkSeconds: number }) {
  const { data, error, refresh } = useMonitor(workspace, checkSeconds);
  const now = useNow(1000);
  const [busy, setBusy] = useState<string>();
  const [message, setMessage] = useState<{ text: string; error?: boolean }>();

  async function readNow(item: MonitorService) {
    setBusy(item.id);
    setMessage(undefined);
    try {
      const result = await api<{ status: string; changed: boolean }>(workspace, `services/${encodeURIComponent(item.id)}/refresh`, { body: {} });
      setMessage(result.status === "OK"
        ? { text: `${item.name}’s terms were read${result.changed ? " and have changed" : "; nothing changed"}.` }
        : { text: `${item.name}’s terms couldn’t be read: ${fetchProblem(result.status)}.`, error: true });
      await refresh();
    } catch (failure) {
      setMessage({ text: (failure as Error).message, error: true });
    } finally { setBusy(undefined); }
  }

  const missing = error instanceof ApiError && error.status === 404;
  const health = data?.health;
  const problems = health?.services.filter(item => PROBLEM.has(item.state)).length ?? 0;
  return <div className="view">
    <header className="page-head"><div><h1><TypeText text="Monitor health" speed={70} delay={120} /></h1>
      <p>Privora reads every watched terms page every {duration(checkSeconds)}. When a read fails, the last version read keeps deciding
        for the grace period{health ? ` (${duration(health.stale_seconds)})` : ""}; after that, confidential work waits until the page can be read again.</p></div></header>
    {missing && <div className="panel"><Empty title="Monitor health isn’t available on this server">Update this workspace’s Privora instance to see when each page was last read.</Empty></div>}
    {error && !missing && !data && <p className="message error" role="alert">{error.message}</p>}
    {message && <p className={"message" + (message.error ? " error" : " success")} role="status" style={{ marginBottom: 16 }}>{message.text}</p>}
    {health && <>
      <section className="kpis monitor-kpis" aria-label="Monitor summary">
        <div className="kpi panel allow"><span className="label">Watched pages</span><span className="value num">{health.services.length}</span>
          <span className="sub">{health.services.length - problems} reading normally</span></div>
        <div className={"kpi panel " + (problems ? "hold alert" : "neutral")}><span className="label">Need attention</span>
          <span className="value num">{problems}</span><span className="sub">{problems ? "Failing, late or past the grace period" : "Every page is current"}</span></div>
        <div className="kpi panel neutral"><span className="label">Grace period</span><span className="value num">{duration(health.stale_seconds)}</span>
          <span className="sub">Checked every {duration(health.check_seconds)}</span></div>
      </section>
      {health.services.length === 0
        ? <div className="panel"><Empty title="No terms pages are watched yet">Add a service and Privora starts reading its terms.</Empty></div>
        : <div className="panel table-wrap">
          <table className="table monitor-table">
            <caption className="sr-only">Every watched terms page, problems first</caption>
            <thead><tr><th scope="col">Service</th><th scope="col">Status</th><th scope="col">Last successful read</th>
              <th scope="col">Last attempt</th><th scope="col">Grace left</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>{health.services.map(item => {
              const left = graceLeft(item, data.at, now);
              return <tr key={item.id} className="static" data-state={item.state}>
                <th scope="row"><span style={{ display: "grid", gap: 2 }}><a href={href(workspace, "services", item.id)}>{item.name}</a>
                  <span className="faint" style={{ fontSize: 12 }}>{item.kind === "SOURCE" ? "Document source" : "Service"}</span></span></th>
                <td data-label="Status"><span style={{ display: "grid", gap: 4, justifyItems: "start" }}><Pill status={tone(item.state)} label={LABEL[item.state]} />
                  <span className="muted" style={{ fontSize: 13 }}>{explain(item)}</span></span></td>
                <td className="num" data-label="Last successful read">{item.last_success ? <time dateTime={item.last_success} title={new Date(item.last_success).toLocaleString()}>{ago(item.last_success, now)}</time> : "never"}</td>
                <td className="num" data-label="Last attempt">{item.last_attempt ? <time dateTime={item.last_attempt} title={new Date(item.last_attempt).toLocaleString()}>{ago(item.last_attempt, now)}</time> : "never"}</td>
                <td className="num" data-label="Grace left">{left === null ? "—" : item.state === "OK" || item.state === "PENDING" ? <span className="faint">{duration(left)}</span>
                  : <strong className={left === 0 ? "block-ink" : "hold-ink"}>{left === 0 ? "over" : duration(left)}</strong>}</td>
                <td className="actions"><button className="btn small" onClick={() => void readNow(item)} disabled={busy !== undefined} aria-label={`Read ${item.name}’s terms now`}>
                  <RefreshCw size={14} aria-hidden="true" className={busy === item.id ? "spin" : undefined} />Read now</button></td>
              </tr>;
            })}</tbody>
          </table>
        </div>}
    </>}
  </div>;
}

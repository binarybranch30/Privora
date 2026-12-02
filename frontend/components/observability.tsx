"use client";

// Observability: what this workspace's Privora instance is serving right now. Every figure comes from
// GET /api/observability, which the server measures itself for each HTTP request (dashboard, MCP agents,
// health checks). Nothing here is counted or estimated in the browser.

import { useState } from "react";
import { api, ApiError, type MinuteStats, type Observability, type RequestLogEntry } from "@/lib/api";
import { clock } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { Empty, Terminal } from "./ui";
import { TypeText } from "./type-text";

const WINDOWS = [5, 15, 60] as const;
const KIND_LABEL: Record<string, [string, string]> = {
  browser: ["browser session", "browser sessions"], agent: ["agent", "agents"],
  token: ["automation token", "automation tokens"], anonymous: ["signed-out device", "signed-out devices"],
};

function ms(value: number | null | undefined) {
  if (value === null || value === undefined) return "—";
  return value < 10 ? value.toFixed(1) : Math.round(value).toLocaleString();
}

function percent(rate: number) {
  return rate === 0 ? "0%" : rate < 0.001 ? "<0.1%" : `${(rate * 100).toFixed(rate < 0.1 ? 1 : 0)}%`;
}

function plural(count: number, one: string, many: string) {
  return `${count.toLocaleString()} ${count === 1 ? one : many}`;
}

function statusKind(status: number) {
  return status >= 500 ? "block" : status >= 400 ? "hold" : "allow";
}

export function ObservabilityView({ workspace }: { workspace: string }) {
  const [minutes, setMinutes] = useState<number>(5);
  const { data, error } = usePoll(signal => api<Observability>(workspace, `observability?minutes=${minutes}`, { signal }), 2000, `${workspace}:${minutes}`);
  const missing = error instanceof ApiError && error.status === 404;

  return <div className="view">
    <header className="page-head"><div><h1><TypeText text="Observability" speed={70} delay={120} /></h1>
      <p>Every HTTP request this workspace&apos;s Privora instance serves (the dashboard, AI agents over MCP and health checks), timed by the server
        itself. Figures start when the instance starts and refresh every 2 seconds. This page&apos;s own polling is left out of the figures.</p></div>
      <div role="tablist" aria-label="Time window for failures, latency and routes" className="segmented">
        {WINDOWS.map(item => <button key={item} role="tab" aria-selected={minutes === item} onClick={() => setMinutes(item)}>Last {item} min</button>)}
      </div>
    </header>
    {missing && <div className="panel"><Empty title="Observability isn’t available on this server">Update this workspace’s Privora instance to see its request metrics.</Empty></div>}
    {error && !missing && !data && <p className="message error" role="alert">{error.message}</p>}
    {data && <Dashboard data={data} workspace={workspace} />}
  </div>;
}

const LOG_ROWS = 25;

function Dashboard({ data, workspace }: { data: Observability; workspace: string }) {
  const [allRows, setAllRows] = useState(false);
  const { window: win, active } = data;
  const rows = allRows ? data.recent : data.recent.slice(0, LOG_ROWS);
  const span = `last ${data.window_minutes} min`;
  const failTone = win.server_errors > 0 ? "block" : win.failed > 0 ? "hold" : "allow";
  const kinds = Object.entries(active.by_kind).sort((a, b) => b[1] - a[1])
    .map(([kind, count]) => plural(count, ...(KIND_LABEL[kind] ?? [kind, kind])));
  return <>
    <p className="obs-status faint" role="status" aria-live="off">
      <span className="live-dot" aria-hidden="true" />Measured by the {workspace} instance · updated {clock(data.generated_at)} ·
      {" "}{data.lifetime.requests.toLocaleString()} requests since {clock(data.since)}</p>
    <section className="kpis obs-kpis" aria-label="Request metrics">
      <div className="kpi panel neutral">
        <span className="label">Requests per minute</span>
        <span className="value num" data-testid="obs-rpm">{data.requests_last_minute.toLocaleString()}</span>
        <span className="sub">In the last 60 seconds · {win.requests.toLocaleString()} in the {span}</span>
      </div>
      <div className={`kpi panel ${failTone}${win.failed ? " alert" : ""}`}>
        <span className="label">Failed requests</span>
        <span className="value num" data-testid="obs-failed">{win.failed.toLocaleString()}</span>
        <span className="sub">{percent(win.failure_rate)} of requests, {span} · {plural(win.server_errors, "server error", "server errors")} (5xx),
          {" "}{win.client_errors.toLocaleString()} refused (4xx) · error rate {percent(win.error_rate)}</span>
      </div>
      <div className="kpi panel neutral">
        <span className="label">Average response time</span>
        <span className="value num" data-testid="obs-latency">{ms(win.avg_ms)}<small className="unit"> ms</small></span>
        <span className="sub">P95 {ms(win.p95_ms)} ms · {span}</span>
      </div>
      <div className="kpi panel allow">
        <span className="label">Active users and devices</span>
        <span className="value num" data-testid="obs-active">{active.clients.toLocaleString()}</span>
        <span className="sub">{kinds.length ? kinds.join(", ") : "None"} · seen in the last {Math.round(active.window_seconds / 60)} min</span>
      </div>
    </section>

    <div className="obs-charts">
      <section className="panel panel-pad" aria-labelledby="obs-traffic">
        <h2 id="obs-traffic">Requests per minute</h2>
        <TrafficChart series={data.series} />
      </section>
      <section className="panel panel-pad" aria-labelledby="obs-latency-head">
        <h2 id="obs-latency-head">Response time per minute</h2>
        <LatencyChart series={data.series} />
      </section>
    </div>

    <section className="obs-section" aria-labelledby="obs-routes">
      <h2 id="obs-routes">By endpoint, {span}</h2>
      {data.routes.length === 0 ? <div className="panel"><Empty title="No requests in this window" /></div>
        : <div className="panel table-wrap"><table className="table obs-table">
          <caption className="sr-only">Requests per endpoint, busiest first. IDs in paths are shown as placeholders.</caption>
          <thead><tr><th scope="col">Endpoint</th><th scope="col" className="r">Requests</th><th scope="col" className="r">4xx</th>
            <th scope="col" className="r">5xx</th><th scope="col" className="r">Avg ms</th><th scope="col" className="r">P95 ms</th></tr></thead>
          <tbody>{data.routes.map(row => <tr key={row.route} className="static">
            <th scope="row"><code className="obs-route">{row.route}</code></th>
            <td className="num r" data-label="Requests">{row.requests.toLocaleString()}</td>
            <td className={"num r" + (row.client_errors ? " hold-ink" : " faint")} data-label="4xx">{row.client_errors}</td>
            <td className={"num r" + (row.server_errors ? " block-ink" : " faint")} data-label="5xx">{row.server_errors}</td>
            <td className="num r" data-label="Avg ms">{ms(row.avg_ms)}</td>
            <td className="num r" data-label="P95 ms">{ms(row.p95_ms)}</td>
          </tr>)}</tbody>
        </table></div>}
    </section>

    <section className="obs-section" aria-labelledby="obs-log">
      <h2 id="obs-log">Latest requests</h2>
      {data.recent.length === 0 ? <div className="panel"><Empty title="No requests yet" /></div>
        : <>
          <Terminal path={<><b>privora</b>@{workspace} ~ requests --last {rows.length}</>} prompt="new requests appear at the top">
            <table className="table obs-log">
              <caption className="sr-only">The most recent requests, newest first</caption>
              <thead><tr><th scope="col" className="hide-sm">Time</th><th scope="col">Request</th><th scope="col">Status</th><th scope="col" className="r">ms</th><th scope="col" className="hide-sm">Client</th></tr></thead>
              <tbody>{rows.map((entry, index) => <LogRow key={entry.at + entry.route + index} entry={entry} />)}</tbody>
            </table>
          </Terminal>
          {data.recent.length > LOG_ROWS && <button className="btn small obs-more" aria-expanded={allRows} onClick={() => setAllRows(value => !value)}>
            {allRows ? `Show the latest ${LOG_ROWS}` : `Show all ${data.recent.length}`}</button>}
        </>}
    </section>
  </>;
}

function LogRow({ entry }: { entry: RequestLogEntry }) {
  return <tr className="static">
    <td className="num faint hide-sm"><time dateTime={entry.at}>{clock(entry.at)}</time></td>
    <td><code className="obs-route">{entry.method} {entry.route}</code>
      <span className="obs-when num faint" aria-hidden="true">{clock(entry.at)}</span></td>
    <td><span className={"pill " + statusKind(entry.status)}>{entry.status}</span></td>
    <td className="num r">{ms(entry.ms)}</td>
    <td className="hide-sm faint">{KIND_LABEL[entry.client]?.[0] ?? entry.client} <span className="num">#{entry.client_id}</span></td>
  </tr>;
}

const W = 600, H = 140;

function Axis({ series }: { series: MinuteStats[] }) {
  return <div className="obs-axis" aria-hidden="true"><span>{series.length} min ago</span><span>{Math.round(series.length / 2)} min</span><span className="now">now</span></div>;
}

function TrafficChart({ series }: { series: MinuteStats[] }) {
  const peak = Math.max(4, ...series.map(point => point.requests));
  const slot = W / series.length;
  const total = series.reduce((sum, point) => sum + point.requests, 0);
  const failed = series.reduce((sum, point) => sum + point.client_errors + point.server_errors, 0);
  const now = series[series.length - 1];
  const y = (count: number) => (count / peak) * H;
  return <>
    <div className="legend obs-legend"><span><i style={{ background: "var(--brand)" }} />Succeeded</span>
      <span><i style={{ background: "var(--hold)" }} />Refused (4xx)</span><span><i style={{ background: "var(--block)" }} />Server error (5xx)</span>
      <span className="faint">Peak {peak.toLocaleString()}/min</span></div>
    <svg className="obs-chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
      aria-label={`${total.toLocaleString()} requests in the last ${series.length} minutes, ${failed.toLocaleString()} failed. ${now?.requests ?? 0} so far this minute.`}>
      {[0.25, 0.5, 0.75].map(line => <line key={line} x1="0" x2={W} y1={H * line} y2={H * line} className="grid" vectorEffect="non-scaling-stroke" />)}
      {series.map((point, index) => {
        const x = index * slot + slot * 0.12, width = slot * 0.76;
        const server = y(point.server_errors), client = y(point.client_errors), ok = y(point.requests - point.server_errors - point.client_errors);
        return <g key={point.minute} className={index === series.length - 1 ? "live" : undefined}>
          <title>{`${clock(point.minute)}: ${point.requests} requests, ${point.client_errors} refused, ${point.server_errors} server errors`}</title>
          <rect x={index * slot} y="0" width={slot} height={H} className="hit" />
          {point.requests === 0 ? <rect x={x} y={H - 1.5} width={width} height="1.5" className="idle" />
            : <>
              <rect x={x} y={H - server} width={width} height={server} className="bar block" />
              <rect x={x} y={H - server - client} width={width} height={client} className="bar hold" />
              <rect x={x} y={H - server - client - ok} width={width} height={ok} className="bar ok" />
            </>}
        </g>;
      })}
    </svg>
    <Axis series={series} />
  </>;
}

/** Average and P95 per minute as two lines; minutes without requests leave a gap. */
function LatencyChart({ series }: { series: MinuteStats[] }) {
  const peak = Math.max(5, ...series.map(point => point.p95_ms ?? 0));
  const slot = W / series.length;
  const x = (index: number) => index * slot + slot / 2;
  const y = (value: number) => H - (value / peak) * (H - 6);
  function segments(pick: (point: MinuteStats) => number | null) {
    const runs: [number, number][][] = [];
    let run: [number, number][] = [];
    series.forEach((point, index) => {
      const value = pick(point);
      if (value === null) { if (run.length) runs.push(run); run = []; return; }
      run.push([x(index), y(value)]);
    });
    if (run.length) runs.push(run);
    // A lone minute still shows as a short dash.
    return runs.map(points => points.length === 1 ? [[points[0][0] - slot * 0.4, points[0][1]], [points[0][0] + slot * 0.4, points[0][1]]] : points)
      .map(points => points.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" "));
  }
  const last = [...series].reverse().find(point => point.avg_ms !== null);
  return <>
    <div className="legend obs-legend"><span><i style={{ background: "var(--brand)" }} />Average</span>
      <span><i style={{ background: "var(--hold)" }} />P95</span><span className="faint">Top of chart {ms(peak)} ms</span></div>
    <svg className="obs-chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
      aria-label={last ? `Latest minute with requests: average ${ms(last.avg_ms)} ms, P95 ${ms(last.p95_ms)} ms.` : "No requests in the last hour."}>
      {[0.25, 0.5, 0.75].map(line => <line key={line} x1="0" x2={W} y1={H * line} y2={H * line} className="grid" vectorEffect="non-scaling-stroke" />)}
      {segments(point => point.p95_ms).map(points => <polyline key={"p" + points} points={points} className="line p95" vectorEffect="non-scaling-stroke" />)}
      {segments(point => point.avg_ms).map(points => <polyline key={"a" + points} points={points} className="line avg" vectorEffect="non-scaling-stroke" />)}
      {series.map((point, index) => point.requests ? <rect key={point.minute} x={index * slot} y="0" width={slot} height={H} className="hit">
        <title>{`${clock(point.minute)}: average ${ms(point.avg_ms)} ms, P95 ${ms(point.p95_ms)} ms over ${point.requests} requests`}</title></rect> : null)}
    </svg>
    <Axis series={series} />
  </>;
}

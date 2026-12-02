"use client";

// Fallbacks: where each workflow's confidential work goes right now. A workflow's own service comes first;
// its backups are approved in advance and checked against the rule at the moment work would move.
//   GET /api/fallbacks   every workflow's route, each stop decided by the engine now (polled every 3 s)

import { ArrowRight, Route } from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef } from "react";
import { api, ApiError, type FallbackStop, type FallbackWorkflow, type Fallbacks, type HoldAction } from "@/lib/api";
import { minutesText } from "@/lib/format";
import { href, usePoll } from "@/lib/hooks";
import { useCalm, useSystemReduced } from "@/lib/motion";
import { TypeText } from "./type-text";
import { Avatar, Classification, Empty, Rolling } from "./ui";

/** The workspace's routes, refreshed every three seconds so a switch shows up within seconds. */
export function useFallbacks(workspace: string) {
  return usePoll(signal => api<Fallbacks>(workspace, "fallbacks", { signal }), 3000, workspace);
}

/** Why a service is held, in a few plain words. */
export function heldWords(code: string) {
  if (code === "TRAINING_ALLOWED") return "training allowed";
  if (code.startsWith("RETENTION_")) return "keeps data too long";
  if (code.startsWith("SHARING_")) return "shares data";
  if (code.startsWith("HUMAN_REVIEW_")) return "humans read it";
  if (code === "POLICY_UNAVAILABLE") return "terms unreadable";
  if (code === "AWAITING_REVIEW") return "waiting for a reviewer";
  return code.replaceAll("_", " ").toLowerCase();
}

function stopTag(stop: Pick<FallbackStop, "decision" | "reason">) {
  if (stop.decision === "ALLOW") return { kind: "allow", text: "meets your rule" };
  if (stop.decision === "BLOCK") return { kind: "block", text: "blocked" };
  return { kind: "hold", text: `held · ${heldWords(stop.reason)}` };
}

/** What happens once held work has waited its limit, as a sentence. */
function afterLimit(max: number | null, action: HoldAction) {
  if (!max) return "It waits with no time limit until a person acts.";
  const after = minutesText(max);
  if (action === "cancel") return `It’s cancelled after ${after}.`;
  if (action === "redact") return `A redacted copy is sent after ${after}.`;
  return `A person is pinged after ${after}.`;
}

function either(names: string[]) {
  return names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`;
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

export function FallbacksView({ workspace }: { workspace: string }) {
  const { data, error } = useFallbacks(workspace);
  const missing = error instanceof ApiError && error.status === 404;
  const calm = useCalm();
  const reduced = useSystemReduced();
  const still = calm || reduced;
  const routed = data?.workflows.filter(item => item.route.length > 1) ?? [];
  const alone = data?.workflows.filter(item => item.route.length <= 1) ?? [];

  return <div className="view fallbacks">
    <header className="page-head"><div>
      <h1><TypeText text="Fallbacks" speed={70} delay={120} /></h1>
      <p>When a service’s terms stop meeting your rule, work moves to a backup you approved in advance — checked against the rule at
        that moment. If no backup qualifies, work waits safely.</p>
      {data && <p className="fb-counts">
        {data.with_backup === 0 ? "No workflow has a backup yet" : `${plural(data.with_backup, "workflow has", "workflows have")} a backup`}
        {data.without_backup > 0 && <> · {data.with_backup === 0 ? "" : `${data.without_backup} don’t yet — `}add <code>alternatives</code> in the workspace file</>}
        {data.without_backup === 0 && data.with_backup > 0 && " · every workflow is covered"}
      </p>}
      {data && !data.reroute && <p className="fb-off" role="note">Rerouting is off in this workspace, so held work waits instead of moving to a backup.</p>}
    </div></header>

    {missing && <div className="panel"><Empty title="Fallbacks aren’t available on this server">
      Update this workspace’s Privora instance to see where work goes when a service stops meeting your rule.</Empty></div>}
    {error && !missing && !data && <p className="message error" role="alert">{error.message}</p>}
    {!data && !error && <p className="faint" style={{ display: "flex", gap: 10, alignItems: "center" }}><span className="pulse-dot" />Loading…</p>}

    {data && <section className="fb-section" aria-labelledby="fb-with">
      <h2 id="fb-with">With a backup</h2>
      {routed.length === 0
        ? <div className="panel"><Empty title="No workflow has a backup yet">
          List a pre-approved service under a workflow’s <code>alternatives</code> in the workspace file and its route appears here.</Empty></div>
        : <div className="fb-cards">{routed.map(item => <FlowCard key={item.id} workflow={item} reroute={data.reroute} still={still} />)}</div>}
    </section>}

    {data && alone.length > 0 && <section className="fb-section" aria-labelledby="fb-without">
      <h2 id="fb-without">No backup yet</h2>
      <div className="panel panel-pad">
        <ul className="fb-list">{alone.map(item => {
          const stop = item.route[0];
          const tag = stop ? stopTag(stop) : null;
          return <li key={item.id}>
            <span className="fb-list-name"><strong>{item.name}</strong><span className="muted">{item.actor.name}</span></span>
            <span className="muted">{stop?.name ?? "—"}</span>
            {tag && <span className={"fb-tag " + tag.kind}>{tag.text}</span>}
          </li>;
        })}</ul>
      </div>
    </section>}
  </div>;
}

/**
 * One workflow's route as a small branching flow: the person's agent on the left, its usual service on the
 * main line and the backups on branches. The path to wherever work goes now is lit, with dots moving along it.
 */
function FlowCard({ workflow, reroute, still }: { workflow: FallbackWorkflow; reroute: boolean; still: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const agent = useRef<HTMLDivElement>(null);
  const stops = useRef<(HTMLLIElement | null)[]>([]);
  const lines = useRef<(SVGPathElement | null)[]>([]);
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const count = workflow.route.length;

  // Draw each connector from the agent to its stop. Paths are set on the elements directly, so measuring never re-renders.
  const draw = useCallback(() => {
    const root = box.current, from = agent.current;
    if (!root || !from) return;
    const base = root.getBoundingClientRect();
    const a = from.getBoundingClientRect();
    const r = (value: number) => Math.round(value * 10) / 10;
    stops.current.forEach((node, index) => {
      const line = lines.current[index];
      if (!node || !line) return;
      const s = node.getBoundingClientRect();
      const ex = s.left - base.left, ey = s.top + s.height / 2 - base.top;
      let d: string;
      if (s.left < a.right) {
        // Stacked (narrow): a trunk runs down from under the agent and turns right into each stop.
        const sx = a.left - base.left + 22, sy = a.bottom - base.top;
        const bend = Math.max(0, Math.min(10, ey - sy, ex - sx));
        d = `M${r(sx)} ${r(sy)} V${r(ey - bend)} Q${r(sx)} ${r(ey)} ${r(sx + bend)} ${r(ey)} H${r(ex)}`;
      } else {
        const sx = a.right - base.left, sy = a.top + a.height / 2 - base.top;
        const c = (ex - sx) / 2;
        d = `M${r(sx)} ${r(sy)} C${r(sx + c)} ${r(sy)} ${r(ex - c)} ${r(ey)} ${r(ex)} ${r(ey)}`;
      }
      if (line.getAttribute("d") !== d) line.setAttribute("d", d);
    });
  }, []);

  useLayoutEffect(() => { draw(); });
  useEffect(() => {
    const observer = new ResizeObserver(() => draw());
    [box.current, agent.current, ...stops.current].forEach(node => { if (node) observer.observe(node); });
    return () => observer.disconnect();
  }, [draw, count]);

  const primary = workflow.route[0];
  const backups = workflow.route.slice(1);
  const active = workflow.route.find(stop => stop.active) ?? null;
  const moved = Object.values(workflow.moved_24h ?? {}).reduce((total, value) => total + value, 0);
  const waiting = workflow.state === "WAITING" || !active;

  return <article className={"panel fb-card" + (waiting ? " waiting" : "")} aria-label={`${workflow.name}, ${workflow.actor.name}`}>
    <div className="fb-flow" ref={box}>
      <svg className="fb-lines" aria-hidden="true" focusable="false">
        {workflow.route.map((stop, index) => <path key={stop.id} id={`${uid}-p${index}`} ref={node => { lines.current[index] = node; }}
          className={"fb-path" + (stop.active ? " lit" : "")} />)}
        {/* The lit path again on top, so dashed paths sharing its trunk (narrow layout) never cross over it. */}
        {workflow.route.map((stop, index) => stop.active ? <use key="lit" href={`#${uid}-p${index}`} /> : null)}
        {!still && workflow.route.map((stop, index) => stop.active
          ? <g key={stop.id + ":dots"} className="fb-dots">{[0, 1, 2].map(dot => <circle key={dot} r="3.5" className="fb-dot">
            <animateMotion dur="1.8s" begin={`${-dot * 0.6}s`} repeatCount="indefinite" calcMode="linear"><mpath href={`#${uid}-p${index}`} /></animateMotion>
          </circle>)}</g>
          : null)}
      </svg>
      <div className="fb-node fb-agent" ref={agent}>
        <span className="fb-role">Agent</span>
        <span className="fb-who"><Avatar name={workflow.actor.name} />
          <span className="fb-who-text"><strong>{workflow.actor.name}</strong><span className="muted">{workflow.name}</span></span></span>
        {workflow.classification === "CONFIDENTIAL" && <span><Classification value={workflow.classification} /></span>}
      </div>
      <ol className="fb-stops" aria-label="Where the work can go, in order">
        {workflow.route.map((stop, index) => {
          const tag = stopTag(stop);
          return <li key={stop.id} ref={node => { stops.current[index] = node; }}
            className={`fb-node fb-stop ${tag.kind}${stop.active ? " active" : ""}`}>
            <span className="fb-role">{stop.role === "primary" ? "Primary" : backups.length > 1 ? `Backup ${index}` : "Backup"}
              {stop.active && <span className="fb-now"> · receiving work</span>}</span>
            <strong className="fb-name">{stop.name}</strong>
            <span><span className={"fb-tag " + tag.kind}>{tag.text}</span></span>
          </li>;
        })}
      </ol>
    </div>

    <p className="fb-sentence" aria-live="polite">{waiting
      ? <>{reroute ? "No backup qualifies right now — work waits safely." : "Rerouting is off — work waits safely."}{" "}
        {afterLimit(workflow.max_hold_minutes, workflow.when_held_too_long)}</>
      : workflow.state === "BACKUP"
        ? <>{primary.name} is {primary.decision === "BLOCK" ? "blocked" : `held (${heldWords(primary.reason)})`}{" "}
          <span aria-hidden="true">→</span><span className="sr-only">so</span> work goes to <strong>{active.name}</strong>.</>
        : <>Work goes to <strong>{primary.name}</strong>. If its terms stop meeting your rule, {reroute
          ? <>it moves to {either(backups.map(stop => stop.name))}.</> : "it waits — rerouting is off."}</>}</p>
    <p className="fb-figures">
      <span>Moved to backup today: <b className="num"><Rolling value={moved} /></b></span>
      <span className={workflow.held_now > 0 ? "hold-ink" : undefined}>Held now: <b className="num"><Rolling value={workflow.held_now} /></b></span>
    </p>
  </article>;
}

/** Overview: a quiet line for each workflow whose work is on a backup right now. Shows nothing otherwise. */
export function FallbackNotice({ workspace }: { workspace: string }) {
  const { data } = useFallbacks(workspace);
  const moved = data?.workflows.filter(item => item.state === "BACKUP") ?? [];
  if (!moved.length) return null;
  const shown = moved.slice(0, 3);
  return <a className="panel fb-notice" href={href(workspace, "fallbacks")}>
    <Route size={17} aria-hidden="true" className="fb-notice-icon" />
    <span className="fb-notice-text">{shown.map(item => {
      const to = item.route.find(stop => stop.active)?.name ?? item.active ?? "a backup";
      const first = item.actor.name.split(/\s+/)[0];
      return <span key={item.id}><strong>Fallback active</strong> · {item.route[0]?.name}{" "}
        <span aria-hidden="true">→</span><span className="sr-only">moved to</span> {to} for {first}’s {item.name}</span>;
    })}
    {moved.length > shown.length && <span className="faint">and {moved.length - shown.length} more</span>}</span>
    <ArrowRight size={17} aria-hidden="true" className="faint" />
  </a>;
}

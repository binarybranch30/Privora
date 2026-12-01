"use client";

import { Check, ExternalLink, Play, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { api, type ChangeBrief, type ChangeDetail } from "@/lib/api";
import { changeHeadline, plural } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { isOpen, pastTense, sandboxSite, verdict } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { Badge, ErrorText, When } from "./ui";

const KEY = "privora-guide-start";

const IDEAS = [
  { service: "CodePilot", edit: "Change “We do not use Customer Content to train…” to “We may use Customer Content to train…”", expect: "Breaks the rule (AI training): Riya's confidential code is held; Dev's public SDK review keeps going." },
  { service: "FinanceParse", edit: "Change the retention period to 90 days.", expect: "Breaks the rule (retention over 30 days): invoices are held." },
  { service: "SupportFlow", edit: "Add “We may share Customer Content with our marketing partners.”", expect: "Breaks the rule (third-party sharing): tickets are held." },
  { service: "DocMind", edit: "Replace the retention sentence with “We may keep some information for an extended period.”", expect: "Unclear wording: Privora won't guess, so confidential work waits for a person." },
  { service: "Any service", edit: "Reword a sentence without changing what it means.", expect: "No effect: Privora sees the new version, nothing is held." },
];

function readStart() {
  try { return window.localStorage.getItem(KEY); } catch { return null; }
}
function writeStart(value: string) {
  try { window.localStorage.setItem(KEY, value); } catch { /* private mode: the test still works from the team's start time */ }
}

/** A live, step-by-step test of Privora for the Sandbox. Every tick comes from backend state. */
export function GuidedTest() {
  const { workspace, base, overview, refresh } = useWorkspace();
  // Rendered only in the browser (the shell waits for workspace data), so localStorage is available here.
  const [stored, setStored] = useState<string | null>(() => (typeof window === "undefined" ? null : readStart()));
  const start = useAction();
  const changes = usePoll(signal => api<ChangeBrief[]>(workspace, "changes?limit=30", { signal }), 3000, workspace);
  const anchor = stored ?? overview?.workload.started_at ?? null;
  // The newest change since the test started; otherwise a change that is still open (e.g. the page was opened mid-test).
  const list = changes.data ?? [];
  // Prefer the change that did something (a later "restored" version is how the test ends, not what it tested).
  const since = anchor ? list.filter(c => c.previous_version !== null && new Date(c.observed_at) >= new Date(anchor)) : [];
  const found = since.find(c => c.enforcement !== "APPROVED") ?? since[0] ?? list.find(c => c.previous_version !== null && isOpen(c));
  const detail = usePoll(signal => api<ChangeDetail>(workspace, `changes/${found!.id}`, { signal }), 3000, `${workspace}:${found?.id}`, Boolean(found));
  if (!overview) return null;

  const site = sandboxSite(overview.providers.find(p => p.policy_url)?.policy_url ?? null);
  const running = overview.workload.active;
  const service = found ? overview.providers.find(p => p.id === found.service_id) : undefined;
  const resolved = Boolean(found && service && service.status === "APPROVED" && (detail.data?.held ?? found.held) === 0);
  const outcome = found ? verdict(found) : undefined;
  const sameService = detail.data?.after_observation.DELIVERED ?? 0;

  async function begin() {
    const now = new Date().toISOString();
    writeStart(now); setStored(now);
    if (!running) await start.run(() => api(workspace, "workload/session", { body: { rate_per_min: 30 } }));
    refresh();
  }
  function reset() {
    const now = new Date().toISOString();
    writeStart(now); setStored(now);
  }

  const progress = [running, Boolean(found), Boolean(found), resolved].filter(Boolean).length;
  return <section className="card mb-5 overflow-hidden" aria-labelledby="guide-title">
    <div className="h-1 bg-subtle" role="progressbar" aria-valuemin={0} aria-valuemax={4} aria-valuenow={progress} aria-label="Test progress">
      <div className="h-full bg-gradient-to-r from-[var(--brand-from)] to-[var(--brand-to)] transition-[width] duration-700" style={{ width: `${(progress / 4) * 100}%` }} />
    </div>
    <div className="border-b border-line px-4 py-3">
      <h2 id="guide-title" className="text-[15px]">Test Privora yourself</h2>
      <p className="mt-0.5 text-[13px] text-muted">Northstar is a fictional company. Its employees&apos; AI agents send real documents through Privora to four fictional AI services, whose privacy terms are published on a separate website you can edit. Nothing here is scripted.</p>
    </div>
    <ol className="divide-y divide-line">
      <Step n={1} done={running} title="Start the company's work">
        {running ? <p>Eight employees are sending documents. <Link className="link" href={`${base}/requests`}>Watch the requests</Link>.</p>
          : <><p className="mb-2">Their agents start sending documents (code, invoices, tickets, contracts) to the services.</p>
            <button type="button" className="btn btn-primary" onClick={() => void begin()} disabled={start.busy}><Play size={14} />Start the team</button>
            <ErrorText message={start.error} /></>}
      </Step>
      <Step n={2} done={Boolean(found)} title="Change a service's privacy terms">
        {found ? <p>Privora read <strong>{found.service}</strong> version {found.version} <When at={found.observed_at} />: {changeHeadline(found)}.</p>
          : <>
            <p className="mb-2">Open the Policy Sandbox site, pick a service, choose <strong>Edit</strong>, change a sentence and <strong>Publish</strong>. The site&apos;s passcode comes from the presenter.</p>
            {site && <a className="btn mb-3" href={site.site} target="_blank" rel="noreferrer"><ExternalLink size={14} />Open the Policy Sandbox site</a>}
            <details className="text-[13px]"><summary className="cursor-pointer text-muted">Ideas to try</summary>
              <ul className="mt-2 space-y-2">{IDEAS.map(idea => <li key={idea.service}><strong>{idea.service}:</strong> {idea.edit}<br /><span className="text-muted">Expect: {idea.expect}</span></li>)}</ul>
            </details>
            <p className="mt-2 text-xs text-faint">Privora finds the change by fetching the page over HTTPS every {overview.workspace.check_seconds}s, the same way it watches real providers.</p>
          </>}
      </Step>
      <Step n={3} done={Boolean(found)} title="See what Privora did">
        {found && outcome ? <>
          <p className="mb-1"><Badge tone={outcome.tone}>{outcome.label}</Badge> <span className="ml-1">{resolved ? pastTense(outcome.sentence) : outcome.sentence}</span></p>
          {found.relevance !== "UNRELATED" && found.enforcement !== "APPROVED" && <ul className="mb-2 list-disc pl-5 text-[13px] text-muted">
            <li><strong className="text-warn">{plural(detail.data?.held ?? found.held, "confidential request")}</strong> to {found.service} held, not sent</li>
            <li>{plural(sameService, "request")} to {found.service} still delivered since (public content)</li>
            <li>{plural(detail.data?.delivered_elsewhere ?? 0, "request")} to other services delivered since</li>
          </ul>}
          <Link className="btn" href={`${base}/changes/${found.id}`}>Open the evidence →</Link>
        </> : <p className="text-muted">Appears here as soon as Privora reads your change.</p>}
      </Step>
      <Step n={4} done={resolved} title="Resolve it">
        {!found ? <p className="text-muted">After step 3.</p>
          : resolved ? <p>{found.service} meets the rule again and its held work was released. <button type="button" className="link" onClick={reset}><RotateCcw size={12} className="inline" /> Run another test</button></p>
          : found.enforcement === "APPROVED" || found.relevance === "UNRELATED"
            ? <p>Nothing to resolve: nothing was held. <button type="button" className="link" onClick={reset}>Run another test</button></p>
            : <p>Either restore the original terms on the Policy Sandbox site (held work resumes on its own), or open the evidence and <strong>approve version {found.version}</strong> with written evidence, as a company with a signed agreement would.</p>}
      </Step>
    </ol>
  </section>;
}

function Step({ n, done, title, children }: { n: number; done: boolean; title: string; children: ReactNode }) {
  return <li className="flex gap-3 px-4 py-3">
    <span className={`mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${done ? "bg-ok text-white" : "border border-line-strong text-muted"}`}>
      {done ? <Check size={13} aria-label="done" /> : n}
    </span>
    <div className="min-w-0 flex-1"><h3 className="mb-1 text-sm">{title}</h3><div className="text-[13px]">{children}</div></div>
  </li>;
}

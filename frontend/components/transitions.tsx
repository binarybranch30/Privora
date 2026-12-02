"use client";

// Upcoming changes: when a provider's terms are about to change (or just did), what will happen to the work sent
// there and what to do before the date. Driven by:
//   GET  /api/transitions             every provider with a change ahead, held work, or an open deletion request
//   GET  /api/transitions/{id}        the plan for one provider
//   POST /api/transitions/{id}/deletion-requests   drafts a deletion request (a person sends it)
//   POST /api/deletion-requests/{id}  {status?, recipient?, body?, note?}
//   GET  /api/calendar, /api/calendar.ics, /api/continuity
//   GET  /api/notices?limit=20        vendor emails received (404 when the inbox is off)
// Privora never sends the deletion request itself.

import { Check, Circle, CircleCheck, CircleDashed, Copy, Download, ExternalLink, Info, TriangleAlert } from "lucide-react";
import { useState } from "react";
import {
  api, ApiError, type CalendarFeed, type Continuity, type DeletionRequest, type HoldAction, type TransitionAction,
  type TransitionOutcome, type TransitionPlan, type TransitionSummary, type VendorNotice,
} from "@/lib/api";
import { bytes, calendarDate, inDays, minutesText, reason, shortDate } from "@/lib/format";
import { href, useNow, usePoll } from "@/lib/hooks";
import { Empty, Pill } from "./ui";
import { TypeText } from "./type-text";

const OUTCOME: Record<TransitionOutcome, { label: string; status: string }> = {
  WOULD_HOLD: { label: "Your work would wait", status: "WAITING_POLICY" },
  WOULD_MEET_RULE: { label: "Still meets your rule", status: "APPROVED" },
  UNKNOWN: { label: "New terms not read", status: "NEUTRAL" },
  HOLDING_NOW: { label: "Holding work now", status: "WAITING_POLICY" },
  NO_CHANGE_ANNOUNCED: { label: "No change announced", status: "NEUTRAL" },
};

const DELETION: Record<DeletionRequest["status"], { label: string; status: string }> = {
  DRAFT: { label: "Draft", status: "NEUTRAL" },
  SENT: { label: "Sent, awaiting an answer", status: "WAITING_POLICY" },
  CONFIRMED: { label: "Confirmed", status: "APPROVED" },
  REFUSED: { label: "Refused", status: "BLOCKED" },
  WITHDRAWN: { label: "Withdrawn", status: "NEUTRAL" },
};

/** "in 12 days · 30 Nov", "took effect 3 days ago · 27 Nov", "no date announced". */
function countdown(days: number | null, date: string | null, now: number) {
  if (days === null || !date) return "no date announced";
  const when = shortDate(date, now);
  if (days > 0) return `in ${days === 1 ? "1 day" : `${days} days`} · ${when}`;
  if (days === 0) return `takes effect today · ${when}`;
  return `took effect ${days === -1 ? "yesterday" : `${-days} days ago`} · ${when}`;
}

/** Whole days from today to a calendar date (negative when it has passed). */
function daysFrom(date: string, now: number) {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  return Math.round((calendarDate(date).getTime() - today.getTime()) / 86_400_000);
}

/** What a workflow does with held work, in words. */
export function holdLimit(max: number | null, action: HoldAction) {
  if (!max) return "No limit: waits until it expires";
  const then = action === "cancel" ? "then stops" : action === "redact" ? "then sends a redacted copy" : "then escalates";
  return `Waits ${minutesText(max)}, ${then}`;
}

/** Text with `code` spans, as the backend writes config keys. */
function withCode(text: string) {
  return text.split("`").map((part, index) => index % 2 ? <code key={index}>{part}</code> : part);
}

/** A link from the backend: dashboard links stay in this tab, anything else opens a new one. */
function PlanLink({ url, children }: { url: string; children?: React.ReactNode }) {
  const hash = url.indexOf("/#/");
  if (hash >= 0) return <a href={url.slice(hash + 1)}>{children ?? "Open in Privora"}</a>;
  if (!/^https?:\/\//i.test(url)) return null;
  let host = url;
  try { host = new URL(url).host; } catch { /* keep the raw address */ }
  return <a href={url} target="_blank" rel="noreferrer" className="tr-ext">{children ?? `Open ${host}`}<ExternalLink size={12} aria-hidden="true" /></a>;
}

export function TransitionsView({ workspace, selected }: { workspace: string; selected?: string }) {
  const list = usePoll(signal => api<{ transitions: TransitionSummary[] }>(workspace, "transitions", { signal }), 10000, workspace);
  const items = list.data?.transitions ?? [];
  const current = selected ?? items[0]?.service.id;
  const now = useNow(60000);
  const missing = list.error instanceof ApiError && list.error.status === 404;
  const refreshList = list.refresh;

  return <div className="view transitions">
    <header className="page-head"><div><h1><TypeText text="Upcoming changes" speed={70} delay={120} /></h1>
      <p>When a provider’s terms are about to change, what will happen to your work and what to do before the date.</p></div></header>
    {missing && <div className="panel"><Empty title="Upcoming changes aren’t available on this server">
      Update this workspace’s Privora instance to plan for announced terms changes here.</Empty></div>}
    {list.error && !missing && !list.data && <p className="message error" role="alert">{list.error.message}</p>}
    {!list.data && !list.error && <p className="faint" style={{ display: "flex", gap: 10, alignItems: "center" }}><span className="pulse-dot" />Loading…</p>}
    {list.data && (items.length === 0 && !selected
      ? <div className="panel"><Empty title="No changes announced and nothing held.">
        When a provider’s notice of new terms reaches Privora, it shows up here with what would happen to your work.</Empty></div>
      : <div className="split">
        <nav className="list" aria-label="Providers with changes">
          {items.length === 0 && <p className="faint" style={{ padding: 16 }}>No other changes announced and nothing held.</p>}
          {items.map(item => {
            const outcome = OUTCOME[item.outcome] ?? OUTCOME.UNKNOWN;
            const when = countdown(item.days_until, item.effective_date, now);
            return <a key={item.service.id} className="list-item" href={href(workspace, "transitions", item.service.id)}
              aria-current={item.service.id === current} style={{ textDecoration: "none", color: "inherit" }}>
              <span className="row"><strong>{item.service.name}</strong><Pill status={outcome.status} label={outcome.label} /></span>
              <small>{when[0].toUpperCase() + when.slice(1)}</small>
              {(item.held_now > 0 || item.open_actions > 0 || item.retroactive || item.deletion) && <span className="tr-meta">
                {item.held_now > 0 && <span className="hold-ink">{item.held_now} held now</span>}
                {item.open_actions > 0 && <span>{item.open_actions} to do</span>}
                {item.deletion && <span>Deletion request: {DELETION[item.deletion]?.label.toLowerCase() ?? item.deletion}</span>}
                {item.retroactive && <span className="tag warn">Reaches back</span>}
              </span>}
            </a>;
          })}
        </nav>
        {current && <PlanPanel key={current} workspace={workspace} id={current} refreshList={refreshList} />}
      </div>)}
    {!missing && list.data && <div className="tr-side">
      <CalendarPanel workspace={workspace} now={now} />
      <ContinuityPanel workspace={workspace} />
      <NoticesPanel workspace={workspace} now={now} />
    </div>}
  </div>;
}

function PlanPanel({ workspace, id, refreshList }: { workspace: string; id: string; refreshList: () => Promise<void> }) {
  const { data, error, refresh } = usePoll(signal => api<TransitionPlan>(workspace, `transitions/${encodeURIComponent(id)}`, { signal }), 6000, workspace + id);
  const now = useNow(60000);
  if (!data) return <div className="panel panel-pad">{error
    ? <p className="message error" role="alert">{error instanceof ApiError && error.status === 404 ? "Privora has no registered provider with that ID." : error.message}</p>
    : <p className="faint">Loading…</p>}</div>;

  const changed = async () => { await Promise.all([refresh(), refreshList()]); };
  const outcome = OUTCOME[data.outcome] ?? OUTCOME.UNKNOWN;
  const name = data.service.name;
  const days = data.days_until;
  const reviewDays = data.review_by ? daysFrom(data.review_by, now) : null;
  const held = data.traffic.held_now;

  return <article className="panel panel-pad tr-plan" aria-labelledby="plan-title">
    <header className="tr-plan-head">
      <div style={{ display: "grid", gap: 6, minWidth: 0 }}>
        <h2 id="plan-title" style={{ fontSize: 22 }}>{name}</h2>
        {data.service.category && <span className="muted">{data.service.category}</span>}
        <p style={{ fontSize: 15 }}>
          {days === null || !data.effective_date
            ? data.outcome === "HOLDING_NOW" ? "No new terms announced. Confidential work is waiting because the current terms don’t meet your rule."
              : "No change announced."
            : days >= 0 ? <>New terms take effect <strong>{inDays(days)}</strong> ({shortDate(data.effective_date, now)}).</>
              : <>New terms took effect {inDays(days)} ({shortDate(data.effective_date, now)}).</>}
          {data.review_by && reviewDays !== null && reviewDays >= 0 && <> Decide by <strong>{shortDate(data.review_by, now)}</strong> ({inDays(reviewDays)}).</>}
          {data.review_by && reviewDays !== null && reviewDays < 0 && days !== null && days >= 0 && <> The review deadline ({shortDate(data.review_by, now)}) has passed.</>}
        </p>
        {held > 0 && <p className="hold-ink">{held} {held === 1 ? "request is" : "requests are"} held now. <a href={href(workspace, "review")}>Open the review queue</a></p>}
      </div>
      <Pill status={outcome.status} label={outcome.label} />
    </header>

    {data.notice && <div className="faint tr-small">From the notice “{data.notice.subject}”
      {data.notice.received_at && <> received {shortDate(data.notice.received_at, now)}</>}
      {data.notice.sender_domain && <> from {data.notice.sender_domain}</>}.
      {data.notice.effective_quote && <blockquote>“{data.notice.effective_quote}”</blockquote>}</div>}

    {data.retroactive && <div className="tr-warn" role="note">
      <TriangleAlert size={18} aria-hidden="true" />
      <div><strong>These terms reach back.</strong> They say they also cover content sent before the date, so what was already
        sent to {name} is affected too.
        <blockquote>“{data.retroactive}”</blockquote></div>
    </div>}

    <Checklist actions={data.actions} />
    <WhatChanges plan={data} />
    <Workflows plan={data} />
    <AlreadySent plan={data} now={now} />
    <Deletion workspace={workspace} plan={data} now={now} changed={changed} />
  </article>;
}

const ACTION_ORDER: Record<TransitionAction["status"], number> = { TODO: 0, IN_PROGRESS: 1, INFO: 2, DONE: 3 };
const ACTION_ICON = { TODO: Circle, IN_PROGRESS: CircleDashed, INFO: Info, DONE: CircleCheck };
const ACTION_WORD: Record<TransitionAction["status"], string> = { TODO: "To do", IN_PROGRESS: "In progress", INFO: "Note", DONE: "Done" };

function Checklist({ actions }: { actions: TransitionAction[] }) {
  if (!actions.length) return null;
  const sorted = [...actions].sort((a, b) => (ACTION_ORDER[a.status] ?? 9) - (ACTION_ORDER[b.status] ?? 9));
  const open = actions.filter(item => item.status === "TODO" || item.status === "IN_PROGRESS").length;
  return <section aria-labelledby="todo-title">
    <h3 id="todo-title">What to do{open ? ` · ${open} open` : " · all done"}</h3>
    <ul className="tr-checklist">{sorted.map(item => {
      const Icon = ACTION_ICON[item.status] ?? Info;
      return <li key={item.id} className={item.status.toLowerCase()}>
        <Icon size={18} aria-hidden="true" />
        <div style={{ minWidth: 0 }}>
          <strong><span className="sr-only">{ACTION_WORD[item.status] ?? item.status}: </span>{item.title}</strong>
          <p className="muted">{withCode(item.detail)}</p>
          {item.link && <p><PlanLink url={item.link} /></p>}
        </div>
      </li>;
    })}</ul>
  </section>;
}

function WhatChanges({ plan }: { plan: TransitionPlan }) {
  const preview = plan.preview;
  if (!plan.notice) return null;
  return <section aria-labelledby="changes-title">
    <h3 id="changes-title">What changes</h3>
    {!preview ? <p className="muted">The notice didn’t link the new terms on {plan.service.name}’s own site, so Privora hasn’t read them.</p>
      : preview.status !== "OK" ? <p className="muted">Privora couldn’t read the linked page ({preview.status ?? "unknown problem"}). Read the new terms yourself
        {preview.url && <>: <PlanLink url={preview.url} /></>}.</p>
      : <>
        {preview.changed.length === 0 ? <p className="muted">Nothing Privora checks changes.</p>
          : <ul className="tr-rows">{preview.changed.map(item => <li key={item.dimension} className="tr-row">
            <strong>{item.topic}</strong>
            <span className="muted">Now: {item.now} <span aria-hidden="true">→</span><span className="sr-only">; new terms:</span> <span style={{ color: "var(--ink)" }}>{item.new}</span></span>
          </li>)}</ul>}
        {preview.problems.length > 0 && <>
          <h4 className="tr-sub">Where the new terms wouldn’t meet your rule</h4>
          <ul className="tr-rows">{preview.problems.map(item => <li key={item.dimension} className="tr-row problem">
            <strong>{item.topic}</strong>
            <span className="muted">The new terms: {item.says}. Your rule: {item.requires}.</span>
            {item.quotes.map(quote => <blockquote key={quote}>“{quote}”</blockquote>)}
          </li>)}</ul>
        </>}
        <p className="faint tr-small">Read from {preview.url ? <PlanLink url={preview.url}>{preview.url.replace(/^https?:\/\//, "")}</PlanLink> : "the linked page"}.
          {!preview.sender_verified && " The notice’s sender wasn’t verified, so treat this preview as unverified until the terms are published."}
          {" "}This is a preview: nothing is approved or held until the terms take effect.</p>
      </>}
  </section>;
}

function Workflows({ plan }: { plan: TransitionPlan }) {
  const { traffic, workflows, continuity } = plan;
  const name = plan.service.name;
  const affected = plan.outcome === "WOULD_HOLD" || plan.outcome === "HOLDING_NOW" || plan.outcome === "UNKNOWN";
  return <section aria-labelledby="work-title">
    <h3 id="work-title">{affected ? "Work that would wait" : `Confidential work sent to ${name}`}</h3>
    <p className="muted tr-small">In the last {traffic.days} days: {traffic.confidential} confidential request{traffic.confidential === 1 ? "" : "s"} to {name}
      {" "}(about {traffic.confidential_per_day} a day) and {traffic.public} public.</p>
    {workflows.length === 0 ? <p className="faint">No workflow sends confidential documents to {name}.</p>
      : <ul className="tr-rows">{workflows.map(item => {
        const ready = item.alternatives.some(alt => alt.ready);
        return <li key={item.id} className="tr-row">
          <span className="row"><strong>{item.name}</strong><span className="faint">{item.actor_name}</span></span>
          <span className="muted">{item.document_count} confidential document{item.document_count === 1 ? "" : "s"} · {holdLimit(item.max_hold_minutes, item.when_held_too_long)}</span>
          {item.alternatives.length === 0 ? <span className="faint">No alternative provider listed.</span>
            : <span className="tr-alts">Alternatives:{item.alternatives.map(alt => <span key={alt.id} className={alt.ready ? "allow-ink" : "faint"}>
              {alt.ready ? <Check size={13} aria-hidden="true" /> : null}{alt.name}: {alt.ready ? "ready" : `not ready${alt.reason ? ` (${reason(alt.reason).toLowerCase()})` : ""}`}</span>)}</span>}
          {ready && !continuity.reroute && <span className="faint">Rerouting is off in this workspace, so held work only waits.</span>}
        </li>;
      })}</ul>}
  </section>;
}

function AlreadySent({ plan, now }: { plan: TransitionPlan; now: number }) {
  const sent = plan.already_sent;
  const name = plan.service.name;
  return <section aria-labelledby="sent-title">
    <h3 id="sent-title">Already sent to {name}</h3>
    {sent.tasks === 0 ? <p className="faint">Nothing has been delivered to {name}.</p> : <>
      <dl className="tr-figures">
        <div><dt>Requests delivered</dt><dd>{sent.tasks}</dd></div>
        <div><dt>Confidential</dt><dd>{sent.confidential}</dd></div>
        {sent.redacted > 0 && <div><dt>Redacted copies</dt><dd>{sent.redacted}</dd></div>}
        <div><dt>Total size</dt><dd>{bytes(sent.bytes)}</dd></div>
        <div><dt>Documents</dt><dd>{sent.document_count}</dd></div>
      </dl>
      {sent.first && sent.last && <p className="muted tr-small">Between {shortDate(sent.first, now)} and {shortDate(sent.last, now)}.</p>}
      {sent.documents.length > 0 && <details className="tr-more"><summary>Which documents</summary>
        <ul className="tr-docs">{sent.documents.map(doc => <li key={doc}>{doc}</li>)}</ul>
        {sent.document_count > sent.documents.length && <p className="faint tr-small">and {sent.document_count - sent.documents.length} more</p>}
      </details>}
    </>}
  </section>;
}

type Note = { text: string; error?: boolean };

function Deletion({ workspace, plan, now, changed }: { workspace: string; plan: TransitionPlan; now: number; changed: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>();
  const requests = plan.deletion_requests;
  const open = requests.find(item => item.status === "DRAFT" || item.status === "SENT");
  const closed = requests.filter(item => item.status !== "DRAFT" && item.status !== "SENT");
  const name = plan.service.name;

  async function draft() {
    setBusy(true);
    setNote(undefined);
    try {
      await api(workspace, `transitions/${encodeURIComponent(plan.service.id)}/deletion-requests`, { method: "POST" });
      setNote({ text: "Draft written. Check it, then send it from your own mailbox." });
      await changed();
    } catch (failure) { setNote({ text: (failure as Error).message, error: true }); } finally { setBusy(false); }
  }

  async function update(request: DeletionRequest, body: Record<string, string>, success: string) {
    setNote(undefined);
    try {
      await api(workspace, `deletion-requests/${encodeURIComponent(request.id)}`, { body });
      setNote({ text: success });
      await changed();
      return true;
    } catch (failure) { setNote({ text: (failure as Error).message, error: true }); return false; }
  }

  return <section aria-labelledby="deletion-title" className="tr-deletion">
    <h3 id="deletion-title">Ask {name} to delete what was sent</h3>
    <p className="muted tr-small">Privora writes the request from its delivery receipts: request IDs, times and fingerprints, never the content.
      It never sends it. Send it from your own mailbox, then mark it sent.</p>
    {open ? open.status === "DRAFT"
      ? <DraftEditor key={open.id} request={open} name={name} now={now} update={update} />
      : <SentRequest key={open.id} request={open} now={now} update={update} />
      : plan.already_sent.tasks === 0 ? <p className="faint">Nothing has been delivered to {name}, so there’s nothing to ask it to delete.</p>
        : <div><button className="btn" onClick={() => void draft()} disabled={busy}>{busy ? "Drafting…" : "Draft a deletion request"}</button></div>}
    <p role="status" aria-live="polite" className={"tr-small " + (note ? note.error ? "block-ink" : "allow-ink" : "")}>{note?.text ?? ""}</p>
    {closed.length > 0 && <ul className="tr-closed" aria-label="Earlier deletion requests">{closed.map(item => {
      const label = DELETION[item.status];
      return <li key={item.id}>
        <Pill status={label.status} label={label.label} />
        <span className="muted">{shortDate(item.closed_at ?? item.created_at, now)} · {item.task_count} request{item.task_count === 1 ? "" : "s"}
          {item.note && <> · “{item.note}”</>}</span>
      </li>;
    })}</ul>}
  </section>;
}

type Update = (request: DeletionRequest, body: Record<string, string>, success: string) => Promise<boolean>;

function DraftEditor({ request, name, now, update }: { request: DeletionRequest; name: string; now: number; update: Update }) {
  const [recipient, setRecipient] = useState(request.recipient ?? "");
  const [body, setBody] = useState(request.body);
  const [busy, setBusy] = useState<"save" | "sent" | "withdraw">();
  const [withdrawing, setWithdrawing] = useState(false);
  const [copied, setCopied] = useState<"yes" | "no">();
  const normalized = recipient.split(/\s+/).filter(Boolean).join(" ");
  const dirty = normalized !== (request.recipient ?? "") || body !== request.body;
  const edits: Record<string, string> = dirty ? { recipient: normalized, body } : {};

  async function run(kind: "save" | "sent" | "withdraw", payload: Record<string, string>, success: string) {
    setBusy(kind);
    await update(request, payload, success);
    setBusy(undefined);
  }
  async function copy() {
    try { await navigator.clipboard.writeText(body); setCopied("yes"); } catch { setCopied("no"); }
  }

  return <div className="tr-draft">
    <p className="tr-small"><Pill status="NEUTRAL" label="Draft" /> <span className="faint">written {shortDate(request.created_at, now)} · covers {request.task_count} request{request.task_count === 1 ? "" : "s"} ({bytes(request.byte_count)})</span></p>
    <label className="field"><span>Subject</span>
      <input className="input" readOnly value={request.subject} onFocus={event => event.currentTarget.select()} /></label>
    <label className="field"><span>Send to</span>
      <input className="input" value={recipient} onChange={event => setRecipient(event.target.value)} maxLength={200} autoComplete="off"
        placeholder="For example: privacy@provider.example" aria-describedby={recipient ? undefined : "recipient-hint"} /></label>
    {!recipient && <span id="recipient-hint" className="faint tr-small">No privacy contact is recorded for {name}. Look for one in its privacy policy.</span>}
    <label className="field"><span>Message</span>
      <textarea className="textarea tr-body" value={body} onChange={event => setBody(event.target.value)} maxLength={50000} spellCheck /></label>
    <div className="tr-actions">
      <button className="btn" disabled={!dirty || !body.trim() || busy !== undefined} onClick={() => void run("save", edits, "Draft saved.")}>
        {busy === "save" ? "Saving…" : "Save changes"}</button>
      <button className="btn" onClick={() => void copy()}>{copied === "yes" ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
        {copied === "yes" ? "Copied" : "Copy text"}</button>
      <button className="btn primary" disabled={!body.trim() || busy !== undefined}
        onClick={() => void run("sent", { ...edits, status: "SENT" }, "Marked as sent. The follow-up date is in the calendar.")}>
        {busy === "sent" ? "Saving…" : "Mark as sent"}</button>
      {withdrawing ? <>
        <button className="btn" onClick={() => setWithdrawing(false)} disabled={busy !== undefined}>Keep the draft</button>
        <button className="btn stop" disabled={busy !== undefined} onClick={() => void run("withdraw", { status: "WITHDRAWN" }, "Draft withdrawn.")}>
          {busy === "withdraw" ? "Withdrawing…" : "Withdraw it"}</button>
      </> : <button className="btn stop" onClick={() => setWithdrawing(true)} disabled={busy !== undefined}>Withdraw</button>}
    </div>
    <span role="status" className="faint tr-small">{copied === "yes" ? "The message is on the clipboard." : copied === "no" ? "Couldn’t reach the clipboard: select the message and copy it by hand." : ""}</span>
    {dirty && <span className="hold-ink tr-small">Unsaved changes. “Mark as sent” saves them too.</span>}
  </div>;
}

function SentRequest({ request, now, update }: { request: DeletionRequest; now: number; update: Update }) {
  const [answer, setAnswer] = useState(request.note ?? "");
  const [busy, setBusy] = useState<"CONFIRMED" | "REFUSED">();
  const followDays = request.follow_up_on ? daysFrom(request.follow_up_on, now) : null;

  async function close(status: "CONFIRMED" | "REFUSED") {
    setBusy(status);
    const payload: Record<string, string> = { status };
    if (answer.trim()) payload.note = answer.trim();
    await update(request, payload, status === "CONFIRMED" ? "Recorded as confirmed." : "Recorded as refused.");
    setBusy(undefined);
  }

  return <div className="tr-draft">
    <p className="tr-small"><Pill status="WAITING_POLICY" label="Sent, awaiting an answer" /></p>
    <p className="muted">Sent {request.sent_at ? shortDate(request.sent_at, now) : ""}{request.recipient ? ` to ${request.recipient}` : ""}.
      {request.follow_up_on && followDays !== null && <> Follow up on <strong>{shortDate(request.follow_up_on, now)}</strong>
        {" "}({followDays < 0 ? `${-followDays} days overdue` : inDays(followDays)}) if there’s no answer; it’s in the calendar.</>}</p>
    <label className="field"><span>Their answer (optional)</span>
      <input className="input" value={answer} onChange={event => setAnswer(event.target.value)} maxLength={500}
        placeholder="For example: confirmed by email, ticket 4821" /></label>
    <div className="tr-actions">
      <button className="btn" disabled={busy !== undefined} onClick={() => void close("CONFIRMED")}>
        <Check size={14} aria-hidden="true" />{busy === "CONFIRMED" ? "Saving…" : "Confirmed"}</button>
      <button className="btn stop" disabled={busy !== undefined} onClick={() => void close("REFUSED")}>{busy === "REFUSED" ? "Saving…" : "Refused"}</button>
    </div>
    <details className="tr-more"><summary>Show what was sent</summary>
      <p className="faint tr-small" style={{ marginTop: 8 }}>{request.subject}</p>
      <pre className="tr-pre">{request.body}</pre></details>
  </div>;
}

const KIND: Record<string, string> = { EFFECTIVE: "Terms take effect", REVIEW_DEADLINE: "Decision deadline", DELETION_FOLLOW_UP: "Deletion follow-up" };

function CalendarPanel({ workspace, now }: { workspace: string; now: number }) {
  const { data, error } = usePoll(signal => api<CalendarFeed>(workspace, "calendar", { signal }), 30000, workspace);
  const upcoming = (data?.events ?? []).filter(item => item.days_until >= 0).slice(0, 8);
  return <section className="panel panel-pad tr-card" aria-labelledby="calendar-title">
    <header className="tr-card-head">
      <h2 id="calendar-title">Calendar</h2>
      <a className="btn small" href={`/api/ws/${workspace}/calendar.ics`} download={`privora-${workspace}.ics`}>
        <Download size={14} aria-hidden="true" />Download .ics</a>
    </header>
    {error && !data ? <p className="message error" role="alert">{error.message}</p>
      : !data ? <p className="faint">Loading…</p>
      : upcoming.length === 0 ? <p className="faint">No dates coming up.</p>
      : <ul className="tr-events">{upcoming.map(item => <li key={item.uid}>
        <span className="tr-date"><time dateTime={item.date}>{shortDate(item.date, now)}</time><span className="faint">{inDays(item.days_until)}</span></span>
        <span style={{ display: "grid", gap: 2, minWidth: 0 }}>
          <a href={href(workspace, "transitions", item.service.id)}>{item.summary}</a>
          <span className="faint">{KIND[item.kind] ?? item.kind}</span></span>
      </li>)}</ul>}
    {data && <p className="faint tr-small">{data.subscribe
      ? <>Calendar apps can subscribe so these dates stay current: use <code>/api/calendar/feed.ics?key=</code> on the public gateway’s address (see <code>docs/INTEGRATIONS_SETUP.md</code>), followed by the <code>LIVE_CALENDAR_TOKEN</code> from this workspace’s env file.</>
      : <>To let calendar apps subscribe and stay current, set <code>LIVE_CALENDAR_TOKEN</code> in this workspace’s env file and restart it. Until then, download the file.</>}</p>}
  </section>;
}

function ContinuityPanel({ workspace }: { workspace: string }) {
  const { data, error } = usePoll(signal => api<Continuity>(workspace, "continuity", { signal }), 15000, workspace);
  const hours = data?.business_hours;
  return <section className="panel panel-pad tr-card" aria-labelledby="continuity-title">
    <h2 id="continuity-title">Keeping work moving</h2>
    {error && !data ? <p className="message error" role="alert">{error.message}</p> : !data ? <p className="faint">Loading…</p> : <>
      {hours ? <p className="muted">Business hours {hours.hours.replace("-", "–")}, {hours.days} ({hours.timezone}).
        {" "}{data.open_now ? "Open now." : data.next_opening ? `Closed now; opens ${new Date(data.next_opening).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}.` : "Closed now."}
        {" "}Held work doesn’t expire outside these hours; it gets {minutesText(hours.morning_grace_minutes)} after opening.</p>
        : <p className="muted"><strong className="hold-ink">Not set: held work can expire overnight.</strong> Set <code>business_hours</code> and <code>timezone</code> in the workspace file.</p>}
      <div style={{ display: "grid", gap: 8 }}>
        <h3>In the last 24 hours</h3>
        <dl className="tr-figures">
          <div><dt>Kept overnight</dt><dd>{data.last_24h.kept_overnight}</dd></div>
          <div><dt>Passed hold limit</dt><dd>{data.last_24h.overdue}</dd></div>
          <div><dt>Stopped</dt><dd>{data.last_24h.stopped}</dd></div>
          <div><dt>Redacted copies sent</dt><dd>{data.last_24h.redacted_sent}</dd></div>
          <div><dt>Redacted copies refused</dt><dd>{data.last_24h.redaction_refused}</dd></div>
          <div><dt>Expired</dt><dd>{data.last_24h.expired}</dd></div>
        </dl>
      </div>
      <div style={{ display: "grid", gap: 8 }}>
        <h3>Hold limits</h3>
        {data.workflows.length === 0 ? <p className="faint">No workflows registered.</p>
          : <ul className="tr-limits">{data.workflows.map(item => <li key={item.id}>
            <span>{item.name}</span><span className={item.max_hold_minutes ? "muted" : "faint"}>{holdLimit(item.max_hold_minutes, item.when_held_too_long)}</span>
          </li>)}</ul>}
      </div>
      <p className="faint tr-small">Rerouting to alternatives is {data.reroute ? "on" : "off"}. Redacted copies are {data.redacted_fallback ? "allowed" : "off"}.
        {" "}Work with no decision expires after {minutesText(data.task_ttl_minutes)}. Review deadlines are {data.review_lead_days} days before new terms take effect.</p>
    </>}
  </section>;
}

/** Vendor emails announcing new terms, newest first: who sent it, which watched service it matched and the date found. */
function NoticesPanel({ workspace, now }: { workspace: string; now: number }) {
  const { data, error } = usePoll(signal => api<VendorNotice[]>(workspace, "notices?limit=20", { signal }), 30000, workspace);
  // The inbox is off on this workspace: nothing to show.
  if (error instanceof ApiError && error.status === 404) return null;
  const items = [...(data ?? [])].sort((a, b) => (b.received_at ?? "").localeCompare(a.received_at ?? ""));
  return <section className="panel panel-pad tr-card tr-notices" aria-labelledby="notices-title">
    <h2 id="notices-title">Vendor emails received</h2>
    {error && !data ? <p className="message error" role="alert">{error.message}</p>
      : !data ? <p className="faint">Loading…</p>
      : items.length === 0 ? <p className="faint">No vendor emails have reached Privora yet.</p>
      : <ul className="tr-events">{items.map(item => <li key={item.id}>
        <span className="tr-date">{item.received_at ? <time dateTime={item.received_at}>{shortDate(item.received_at, now)}</time> : <span className="faint">Date unknown</span>}
          <span className="faint">{item.sender_domain ?? item.sender ?? "unknown sender"}</span></span>
        <span style={{ display: "grid", gap: 3, minWidth: 0 }}>
          <strong style={{ fontWeight: 500, overflowWrap: "anywhere" }}>{item.subject || "(no subject)"}</strong>
          <span className="tr-meta">
            {item.service ? <a href={href(workspace, "transitions", item.service.id)}>{item.service.name}</a> : <span>No watched service matched</span>}
            <span>{item.effective_date ? `Takes effect ${shortDate(item.effective_date, now)}${item.days_until !== null ? ` (${inDays(item.days_until)})` : ""}` : "No date found"}</span>
          </span>
          {item.summary && <span className="muted">{item.summary}</span>}
        </span>
      </li>)}</ul>}
  </section>;
}

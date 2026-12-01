"use client";

// Integrations (backlog I12): outgoing webhooks with their last delivery, email and voice status, the
// delivery log, and automation tokens. Built against the contract the Integrations lane implements:
//   GET    /api/integrations          → Integrations
//   POST   /api/integrations/test     {"target"} → TestResult
//   POST   /api/tokens                {"name","scopes"} → {"id","token"} (the secret is shown once)
//   DELETE /api/tokens/{id}
// An automation can only trigger things; approvals and rule changes stay with a signed-in person.

import { Check, Copy, KeyRound, Mail, Mic, Plus, Send, Trash2, Webhook } from "lucide-react";
import { useCallback, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ago, clock } from "@/lib/format";
import { useDialog, useNow, usePoll } from "@/lib/hooks";
import { Empty, Pill } from "./ui";
import { TypeText } from "./type-text";

export type Delivery = { at: string; status: number | string | null; error: string | null };
export type Integrations = {
  webhooks: { name: string; host: string; events: string[]; last: Delivery | null }[];
  tokens: { id: string; name: string; scopes: string[]; created_at: string; last_used_at: string | null }[];
  email: { configured: boolean };
  voice: { configured: boolean };
  deliveries: { id: string | number; at: string; event: string; target: string; status: number | string | null; attempts: number; error: string | null }[];
};
type TestResult = { delivered: boolean; status: number | null; error: string | null };

/** Scopes an automation token may carry. None of them can approve terms or change the rule. */
export const SCOPES = [
  { id: "read", label: "Read status", hint: "Overview, held work, changes and the audit" },
  { id: "refresh", label: "Trigger a re-read", hint: "Ask Privora to read a service’s terms now" },
  { id: "review:request", label: "Request a review", hint: "Flag a change for a person to review" },
  { id: "tasks:cancel", label: "Cancel held work", hint: "Cancel a task that is waiting" },
] as const;

/** Whether a delivery worked: no error and a 2xx status (or a word that says it was delivered). */
export function succeeded(delivery: { status: number | string | null; error: string | null } | null) {
  if (!delivery || delivery.error) return false;
  if (typeof delivery.status === "number") return delivery.status >= 200 && delivery.status < 300;
  return typeof delivery.status === "string" && /^(ok|delivered|success|sent|2\d\d)$/i.test(delivery.status);
}

function statusText(status: number | string | null) {
  return status === null || status === undefined || status === "" ? "no response" : typeof status === "number" ? `HTTP ${status}` : status.toLowerCase();
}

export function IntegrationsView({ workspace }: { workspace: string }) {
  const { data, error, refresh } = usePoll(signal => api<Integrations>(workspace, "integrations", { signal }), 5000, workspace);
  const now = useNow(5000);
  const unavailable = error instanceof ApiError && error.status === 404;

  return <div className="view integrations">
    <header className="page-head"><div><h1><TypeText text="Integrations" speed={70} delay={120} /></h1>
      <p>Where Privora tells other tools what happened, and the tokens automations use to ask it things. An automation can read status,
        trigger a re-read or cancel held work; approving terms and changing the rule always need a signed-in person.</p></div></header>
    {unavailable && <div className="panel" data-testid="integrations-unavailable"><Empty title="Integrations aren’t available on this server">
      This workspace’s Privora instance doesn’t serve the integrations API yet. Update it to manage webhooks and automation tokens here.</Empty></div>}
    {error && !unavailable && !data && <p className="message error" role="alert">{error.message}</p>}
    {!data && !error && <p className="faint" style={{ display: "flex", gap: 10, alignItems: "center" }}><span className="pulse-dot" />Loading integrations…</p>}
    {data && <>
      <Channels workspace={workspace} data={data} now={now} refresh={refresh} />
      <DeliveryLog data={data} now={now} />
      <Tokens workspace={workspace} data={data} now={now} refresh={refresh} />
    </>}
  </div>;
}

function Channels({ workspace, data, now, refresh }: { workspace: string; data: Integrations; now: number; refresh: () => Promise<void> }) {
  const [testing, setTesting] = useState<string>();
  const [results, setResults] = useState<Record<string, { ok: boolean; text: string }>>({});

  async function test(target: string) {
    setTesting(target);
    try {
      const result = await api<TestResult>(workspace, "integrations/test", { body: { target } });
      setResults(map => ({ ...map, [target]: result.delivered
        ? { ok: true, text: `Signed test event delivered${result.status ? ` (HTTP ${result.status})` : ""}.` }
        : { ok: false, text: `Not delivered: ${result.error ?? statusText(result.status)}.` } }));
      await refresh();
    } catch (failure) {
      setResults(map => ({ ...map, [target]: { ok: false, text: (failure as Error).message } }));
    } finally { setTesting(undefined); }
  }

  return <section className="section" style={{ marginTop: 0 }} aria-labelledby="channels-title">
    <header><h2 id="channels-title">Outgoing</h2><p>Each webhook receives signed events (X-Privora-Signature) with ids, counts and quotes, never document contents.</p></header>
    <div className="int-grid">
      {data.webhooks.length === 0 && <div className="panel int-card"><Empty title="No webhooks are configured">
        Add subscribers to <code>LIVE_WEBHOOKS</code> in this workspace’s env file (for example an n8n webhook node) and restart it.</Empty></div>}
      {data.webhooks.map(hook => {
        const ok = succeeded(hook.last);
        const state = !hook.last ? "neutral" : ok ? "allow" : "block";
        const result = results[hook.name];
        return <article key={hook.name} className={"panel int-card " + state} data-testid={`webhook-${hook.name}`}>
          <div className="int-head">
            <span className="int-ico" aria-hidden="true"><Webhook size={18} /></span>
            <span style={{ display: "grid", gap: 2, minWidth: 0 }}><strong>{hook.name}</strong><span className="faint mono">{hook.host}</span></span>
            <Pill status={state === "allow" ? "APPROVED" : state === "block" ? "FAIL" : "NEUTRAL"}
              label={!hook.last ? "No deliveries yet" : ok ? "Healthy" : "Failing"} />
          </div>
          <p className="muted int-last">{!hook.last ? "Nothing has been sent to this webhook yet."
            : ok ? <>Last delivery {ago(hook.last.at, now)} · {statusText(hook.last.status)}</>
              : <>Last delivery failed {ago(hook.last.at, now)} · <span className="block-ink">{hook.last.error ?? statusText(hook.last.status)}</span></>}</p>
          <div className="int-events" aria-label="Events">{hook.events.map(event => <span key={event} className="tag mono">{event}</span>)}</div>
          <div className="int-actions">
            <button className="btn small" onClick={() => void test(hook.name)} disabled={testing !== undefined}>
              <Send size={14} aria-hidden="true" />{testing === hook.name ? "Sending…" : "Send test event"}</button>
            <span role="status" className={"int-result " + (result ? (result.ok ? "allow-ink" : "block-ink") : "")}>{result?.text ?? ""}</span>
          </div>
        </article>;
      })}
      <article className={"panel int-card " + (data.email.configured ? "allow" : "neutral")}>
        <div className="int-head"><span className="int-ico" aria-hidden="true"><Mail size={18} /></span>
          <span style={{ display: "grid", gap: 2 }}><strong>Email</strong><span className="faint">Review requests, digests, affected-owner notices</span></span>
          <Pill status={data.email.configured ? "APPROVED" : "NEUTRAL"} label={data.email.configured ? "Configured" : "Not set up"} /></div>
        <p className="muted int-last">{data.email.configured ? "Emails link to the dashboard; approving still needs sign-in."
          : "Set the SMTP or provider settings in this workspace’s env file to send email."}</p>
      </article>
      <article className={"panel int-card " + (data.voice.configured ? "allow" : "neutral")}>
        <div className="int-head"><span className="int-ico" aria-hidden="true"><Mic size={18} /></span>
          <span style={{ display: "grid", gap: 2 }}><strong>Voice alerts</strong><span className="faint">Spoken summaries of important events</span></span>
          <Pill status={data.voice.configured ? "APPROVED" : "NEUTRAL"} label={data.voice.configured ? "Configured" : "Not set up"} /></div>
        <p className="muted int-last">{data.voice.configured ? "Sentences are built from event fields only, so nothing is invented."
          : "Needs an ElevenLabs API key in this workspace’s env file."}</p>
      </article>
    </div>
  </section>;
}

function DeliveryLog({ data, now }: { data: Integrations; now: number }) {
  return <section className="section" aria-labelledby="log-title">
    <header><h2 id="log-title">Delivery log</h2><p>Every attempt to send an event, newest first.</p></header>
    {data.deliveries.length === 0 ? <div className="panel"><Empty title="Nothing has been sent yet">Events appear here as Privora delivers them.</Empty></div>
      : <div className="panel table-wrap"><table className="table">
        <caption className="sr-only">Event deliveries, newest first</caption>
        <thead><tr><th scope="col">When</th><th scope="col">Event</th><th scope="col">Target</th><th scope="col">Result</th>
          <th scope="col" className="hide-sm">Attempts</th></tr></thead>
        <tbody>{data.deliveries.map(item => {
          const ok = succeeded(item);
          return <tr key={item.id} className="static">
            <td className="num"><time dateTime={item.at} title={new Date(item.at).toLocaleString()}>{ago(item.at, now)}</time>
              <span className="faint hide-sm"> · {clock(item.at)}</span></td>
            <td><span className="mono">{item.event}</span></td>
            <td>{item.target}</td>
            <td><span style={{ display: "grid", gap: 3, justifyItems: "start" }}><Pill status={ok ? "APPROVED" : "FAIL"} label={ok ? "Delivered" : "Failed"} />
              <span className={"faint"} style={{ fontSize: 12 }}>{item.error ?? statusText(item.status)}</span></span></td>
            <td className="num hide-sm">{item.attempts}</td>
          </tr>;
        })}</tbody>
      </table></div>}
  </section>;
}

function Tokens({ workspace, data, now, refresh }: { workspace: string; data: Integrations; now: number; refresh: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<{ name: string; token: string }>();
  const [revoking, setRevoking] = useState<{ id: string; name: string }>();
  const closeRevoke = useCallback(() => setRevoking(undefined), []);
  const trimmed = name.trim();
  const valid = trimmed.length >= 2 && trimmed.length <= 60 && scopes.length > 0;

  async function create(event: React.FormEvent) {
    event.preventDefault();
    if (!valid) { setError(scopes.length ? "Give the token a name of 2 to 60 characters." : "Choose at least one scope."); return; }
    setBusy(true);
    setError("");
    try {
      const result = await api<{ id: string; token: string }>(workspace, "tokens", { body: { name: trimmed, scopes } });
      setCreated({ name: trimmed, token: result.token });
      setName("");
      setScopes(["read"]);
      await refresh();
    } catch (failure) { setError((failure as Error).message); } finally { setBusy(false); }
  }

  return <section className="section" aria-labelledby="tokens-title">
    <header><h2 id="tokens-title">Automation tokens</h2><p>For n8n and other tools calling Privora. Stored hashed; each use is recorded in the audit.</p></header>
    <div className="int-tokens">
      <form className="panel panel-pad int-new" onSubmit={event => void create(event)} aria-labelledby="new-token-title">
        <h3 id="new-token-title">Create a token</h3>
        <label className="field"><span>Name</span>
          <input className="input" value={name} onChange={event => setName(event.target.value)} maxLength={60} placeholder="For example: n8n daily digest" required
            aria-describedby="token-name-hint" /></label>
        <span id="token-name-hint" className="faint" style={{ fontSize: 12 }}>Name it after the automation that will use it.</span>
        <fieldset className="scopes"><legend>Scopes</legend>
          {SCOPES.map(scope => <label key={scope.id} className="scope">
            <input type="checkbox" checked={scopes.includes(scope.id)}
              onChange={event => setScopes(list => event.target.checked ? [...list, scope.id] : list.filter(item => item !== scope.id))} />
            <span><strong>{scope.label}</strong><span className="faint">{scope.hint}</span></span>
          </label>)}
        </fieldset>
        {error && <p className="message error" role="alert">{error}</p>}
        <div><button className="btn primary" disabled={busy}><Plus size={15} aria-hidden="true" />{busy ? "Creating…" : "Create token"}</button></div>
      </form>
      <div className="panel int-list">
        {data.tokens.length === 0 ? <Empty title="No tokens yet">Create one for each automation, so you can revoke it on its own.</Empty>
          : <ul aria-label="Tokens">{data.tokens.map(token => <li key={token.id}>
            <span className="int-ico" aria-hidden="true"><KeyRound size={16} /></span>
            <span style={{ display: "grid", gap: 3, minWidth: 0 }}><strong>{token.name}</strong>
              <span className="faint" style={{ fontSize: 12 }}>Created {ago(token.created_at, now)} · {token.last_used_at ? `last used ${ago(token.last_used_at, now)}` : "never used"}</span>
              <span className="int-events">{token.scopes.map(scope => <span key={scope} className="tag mono">{scope}</span>)}</span></span>
            <button className="btn small stop" onClick={() => setRevoking({ id: token.id, name: token.name })} aria-label={`Revoke ${token.name}`}>
              <Trash2 size={14} aria-hidden="true" />Revoke</button>
          </li>)}</ul>}
      </div>
    </div>
    {created && <SecretOnce name={created.name} token={created.token} close={() => setCreated(undefined)} />}
    {revoking && <ConfirmRevoke workspace={workspace} token={revoking} close={closeRevoke} done={() => void refresh()} />}
  </section>;
}

/** The new token, shown once. It lives only in this component's state and is dropped when closed. */
function SecretOnce({ name, token, close }: { name: string; token: string; close: () => void }) {
  const ref = useDialog<HTMLDivElement>(close);
  const [copied, setCopied] = useState<"yes" | "no">();
  async function copy() {
    try { await navigator.clipboard.writeText(token); setCopied("yes"); } catch { setCopied("no"); }
  }
  return <>
    <div className="palette-scrim" />
    <div ref={ref} className="palette int-dialog" role="dialog" aria-modal="true" aria-labelledby="secret-title" aria-describedby="secret-body">
      <h2 id="secret-title">Copy the token for {name}</h2>
      <p id="secret-body" className="muted">This is the only time Privora shows it. Store it in the automation’s credentials; if it’s lost, revoke it and create another.</p>
      <div className="int-secret">
        <input className="input mono" readOnly value={token} aria-label="New token" onFocus={event => event.currentTarget.select()} data-testid="new-token" />
        <button className="btn" onClick={() => void copy()}>{copied === "yes" ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}{copied === "yes" ? "Copied" : "Copy"}</button>
      </div>
      <span role="status" className="faint" style={{ fontSize: 12 }}>{copied === "yes" ? "Copied to the clipboard." : copied === "no" ? "Couldn’t reach the clipboard: select the token and copy it by hand." : ""}</span>
      <div><button className="btn primary" onClick={close}>I’ve stored it</button></div>
    </div>
  </>;
}

function ConfirmRevoke({ workspace, token, close, done }: { workspace: string; token: { id: string; name: string }; close: () => void; done: () => void }) {
  const ref = useDialog<HTMLDivElement>(close);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function revoke() {
    setBusy(true);
    setError("");
    try {
      await api(workspace, `tokens/${encodeURIComponent(token.id)}`, { method: "DELETE" });
      done();
      close();
    } catch (failure) { setError((failure as Error).message); setBusy(false); }
  }
  return <>
    <div className="palette-scrim" onClick={close} />
    <div ref={ref} className="palette int-dialog" role="alertdialog" aria-modal="true" aria-labelledby="revoke-title" aria-describedby="revoke-body">
      <h2 id="revoke-title">Revoke {token.name}?</h2>
      <p id="revoke-body" className="muted">Anything using this token is refused from now on. This can’t be undone; you can create a new token later.</p>
      {error && <p className="message error" role="alert">{error}</p>}
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button className="btn" onClick={close}>Keep it</button>
        <button className="btn stop" onClick={() => void revoke()} disabled={busy}><Trash2 size={14} aria-hidden="true" />{busy ? "Revoking…" : "Revoke token"}</button>
      </div>
    </div>
  </>;
}

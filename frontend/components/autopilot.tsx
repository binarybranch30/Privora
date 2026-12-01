"use client";

// Privacy Autopilot (Phase 1, preview). The text a person pastes goes to this workspace's own Privora
// instance, which runs the same deterministic engine the delivery path will use (privora/sanitize.py)
// and keeps nothing but counts and categories. Nothing here changes a decision about real traffic.

import { ClipboardCopy, Download, Eraser, FileText, RotateCcw, ScanSearch, ShieldCheck, ShieldX, Sparkles } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { Empty, Kpi } from "./ui";

type Category = "credential" | "financial" | "personal" | "confidential" | "infrastructure";
type Action = "allow" | "redact" | "tokenise" | "mask" | "review" | "block";
type Decision = "ALLOW" | "SANITISE" | "REVIEW" | "BLOCK";
type Finding = { id: string; start: number; end: number; category: Category; subcategory: string; severity: "critical" | "high" | "medium" | "info";
  confidence: "high" | "medium" | "low"; why: string; action: Action; needs_review: boolean; reviewed: "confirm" | "dismiss" | null;
  label: string; replacement: string | null; preview: string };
type Transformation = { finding: string; start: number; end: number; new_start: number; new_end: number; replacement: string };
type Session = { id: string; at: string; agent: string | null; destination: string | null; characters: number; findings: number;
  transformations: number; high_risk: number; by_category: Record<Category, number>; by_severity: Record<string, number>;
  actions: Action[]; decision: Decision; rules: Record<Category, Action>; enforcement: string };
type Result = { session: Session; findings: Finding[]; sanitised: string; transformations: Transformation[]; decision: Decision;
  reasons: string[]; rules: Record<Category, Action>; summary: { findings: number; transformations: number; high_risk: number;
    by_severity: Record<string, number>; by_category: Record<Category, number> } };
type Config = { categories: Category[]; actions: Action[]; defaults: Record<Category, Action>;
  destinations: { id: string; name: string; overrides: Partial<Record<Category, Action>> }[];
  agents: { id: string; name: string; department: string }[]; enforcement: string };

const SAMPLES = [
  { id: "support", label: "Customer support", text: "Customer John Smith contacted support regarding account 482917. His email is john.smith@gmail.com and phone number is +91 9876543210. He reported that his payment failed." },
  { id: "internal", label: "Internal document", text: "Project Aurora is scheduled for launch on 18 December. The internal API key is sk_test_PRIVORA123456789. The project is owned by Sarah Johnson and has a confidential development budget." },
  { id: "developer", label: "Developer request", text: "Please analyse this repository. The administrator password is Admin@12345 and the production API token is ghp_PRIVORAEXAMPLE123456789." },
];
const CATEGORY_NAME: Record<Category, string> = { credential: "Credentials and secrets", financial: "Financial", personal: "Personal information",
  confidential: "Business-confidential", infrastructure: "Network and infrastructure" };
const ACTION_NAME: Record<Action, string> = { allow: "Allow", redact: "Redact", tokenise: "Tokenise", mask: "Mask", review: "Require review", block: "Block request" };
const DECISION_TEXT: Record<Decision, { title: string; kind: string }> = {
  ALLOW: { title: "Allow", kind: "allow" }, SANITISE: { title: "Sanitise and send", kind: "allow" },
  REVIEW: { title: "Hold for review", kind: "hold" }, BLOCK: { title: "Block", kind: "block" } };
const SEVERITIES = ["critical", "high", "medium", "info"] as const;

/** The text with each finding (or replacement) wrapped in a coloured, focusable span. */
function Marked({ text, spans, selected, onSelect, sanitised }: {
  text: string; spans: { start: number; end: number; finding: Finding }[]; selected?: string; onSelect?: (id: string) => void; sanitised?: boolean;
}) {
  const parts: React.ReactNode[] = [];
  let cursor = 0;
  for (const { start, end, finding } of [...spans].sort((a, b) => a.start - b.start)) {
    if (start < cursor) continue;
    parts.push(text.slice(cursor, start));
    const tip = sanitised ? `${finding.label} · ${ACTION_NAME[finding.action]}` : `${CATEGORY_NAME[finding.category]} · ${finding.subcategory.replaceAll("_", " ")} · ${ACTION_NAME[finding.action]}${finding.needs_review ? " · needs review" : ""}`;
    parts.push(<mark key={finding.id + (sanitised ? "s" : "o")} className={`ap-mark ${finding.category}${selected === finding.id ? " on" : ""}${sanitised ? " placed" : ""}`}
      data-tip={tip} tabIndex={0} onClick={() => onSelect?.(finding.id)}
      onKeyDown={event => { if (event.key === "Enter") onSelect?.(finding.id); }}>{text.slice(start, end)}</mark>);
    cursor = end;
  }
  parts.push(text.slice(cursor));
  return <div className="ap-text">{parts}</div>;
}

/** Agent → Privora → service. It plays the recorded decision: through, sanitised, held or stopped. */
function Pipeline({ result, agent, destination, busy }: { result?: Result; agent: string; destination: string; busy: boolean }) {
  const decision = result?.decision;
  const sensitive = result?.findings.filter(f => f.action !== "allow").length ?? 0;
  const blocks = Array.from({ length: Math.min(8, Math.max(3, (result?.findings.length ?? 0) + 3)) }, (_, i) => i);
  const findings = result?.findings ?? [];
  return <figure className={`ap-pipe ${busy ? "scanning" : decision ? "d-" + decision.toLowerCase() : "idle"}`} key={result?.session.id ?? (busy ? "busy" : "idle")}
    aria-label={decision ? `Pipeline: ${DECISION_TEXT[decision].title}` : "Pipeline: waiting for a payload"}>
    <svg viewBox="0 0 900 210" role="img">
      <defs>
        <linearGradient id="apBeam" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="var(--brand)" stopOpacity="0" /><stop offset=".5" stopColor="var(--brand)" stopOpacity=".55" /><stop offset="1" stopColor="var(--brand)" stopOpacity="0" /></linearGradient>
      </defs>
      <path className="ap-wire" d="M 150 105 L 750 105" />
      <g className="ap-node agent"><rect x="40" y="70" width="140" height="70" rx="16" /><text x="110" y="100" textAnchor="middle" className="ap-node-title">AI agent</text>
        <text x="110" y="120" textAnchor="middle" className="ap-node-sub">{agent || "choose an agent"}</text></g>
      <g className="ap-gate"><rect x="400" y="30" width="100" height="150" rx="20" className="ap-gate-body" />
        <rect x="400" y="30" width="100" height="40" className="ap-scan" fill="url(#apBeam)" />
        <text x="450" y="22" textAnchor="middle" className="ap-node-title">Privora</text>
        <text x="450" y="200" textAnchor="middle" className="ap-node-sub">sanitisation gateway</text></g>
      <g className="ap-node service"><rect x="720" y="70" width="140" height="70" rx="16" /><text x="790" y="100" textAnchor="middle" className="ap-node-title">Destination</text>
        <text x="790" y="120" textAnchor="middle" className="ap-node-sub">{destination || "choose a service"}</text></g>
      <g className="ap-packet">
        {blocks.map(i => {
          const finding = findings[i];
          const hot = finding && finding.action !== "allow";
          return <rect key={i} x={i * 11} y={-9} width="9" height="18" rx="2" className={`ap-bit ${hot ? "hot " + finding.category : ""}`} style={{ animationDelay: `${i * 40}ms` }} />;
        })}
      </g>
      <g className="ap-verdict">
        {decision === "BLOCK" && <g className="ap-x"><circle cx="450" cy="105" r="22" /><path d="M 440 95 L 460 115 M 460 95 L 440 115" /></g>}
        {decision === "REVIEW" && <g className="ap-hold"><rect x="425" y="140" width="50" height="22" rx="6" /><text x="450" y="155" textAnchor="middle">review</text></g>}
        {(decision === "SANITISE" || decision === "ALLOW") && <g className="ap-ok"><circle cx="790" cy="52" r="14" /><path d="M 783 52 L 788 57 L 798 47" /></g>}
      </g>
    </svg>
    <figcaption className="ap-pipe-caption">{busy ? "Inspecting the payload…"
      : !decision ? "Paste a payload and scan it. The animation plays the decision Privora returns."
      : decision === "BLOCK" ? "Stopped at the gate: this payload must not leave."
      : decision === "REVIEW" ? `Held at the gate until a person reviews ${sensitive === 1 ? "the finding" : "the findings"}.`
      : decision === "SANITISE" ? `${result!.summary.transformations} sensitive ${result!.summary.transformations === 1 ? "value was" : "values were"} replaced inside the gate; the rest travels on unchanged.`
      : "Nothing restricted was found by the supported patterns; the payload passes as written."}</figcaption>
  </figure>;
}

export function AutopilotView({ workspace }: { workspace: string }) {
  const config = usePoll(signal => api<Config>(workspace, "sanitize/config", { signal }), 60000, workspace);
  const sessions = usePoll(signal => api<Session[]>(workspace, "sanitize/sessions?limit=50", { signal }), 10000, workspace);
  const now = useNow(15000);
  const [text, setText] = useState("");
  const [agent, setAgent] = useState("");
  const [destination, setDestination] = useState("external-ai");
  const [rules, setRules] = useState<Partial<Record<Category, Action>>>({});
  const [keywords, setKeywords] = useState("");
  const [reviewed, setReviewed] = useState<Record<string, "confirm" | "dismiss">>({});
  const [result, setResult] = useState<Result>();
  const [scannedText, setScannedText] = useState("");
  const [stage, setStage] = useState<"inspect" | "compare">("inspect");
  const [selected, setSelected] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [openSession, setOpenSession] = useState<string>();

  const cfg = config.data;
  const agentName = cfg?.agents.find(item => item.id === agent)?.name ?? "";
  const destinationName = cfg?.destinations.find(item => item.id === destination)?.name ?? "";
  const effective = useMemo(() => {
    if (!cfg) return undefined;
    return { ...cfg.defaults, ...rules, ...(cfg.destinations.find(item => item.id === destination)?.overrides ?? {}) } as Record<Category, Action>;
  }, [cfg, rules, destination]);
  const list = sessions.data ?? [];
  const totals = list.reduce((sum, item) => ({ found: sum.found + item.findings, cleaned: sum.cleaned + item.transformations, risk: sum.risk + item.high_risk }),
    { found: 0, cleaned: 0, risk: 0 });
  const stale = Boolean(result) && text !== scannedText;

  async function scan(nextReviewed = reviewed) {
    if (!text.trim()) { setError("Paste or load a payload first."); return; }
    setBusy(true); setError(""); setNote("");
    try {
      const body = { text, agent: agent || undefined, destination: destination || undefined, rules,
        keywords: keywords.split(",").map(item => item.trim()).filter(Boolean).slice(0, 40), reviewed: nextReviewed };
      const next = await api<Result>(workspace, "sanitize/preview", { body });
      setResult(next); setScannedText(text); setSelected(undefined); setStage("inspect");
      void sessions.refresh();
    } catch (failure) { setError((failure as Error).message); } finally { setBusy(false); }
  }

  function review(finding: Finding, verdict: "confirm" | "dismiss") {
    const next = { ...reviewed, [`${finding.start}:${finding.end}`]: verdict };
    setReviewed(next);
    void scan(next);
  }

  function load(sample: string) {
    setText(sample); setResult(undefined); setReviewed({}); setScannedText(""); setStage("inspect"); setNote(""); setError("");
  }

  async function copy() {
    if (!result) return;
    try { await navigator.clipboard.writeText(result.sanitised); setNote("Sanitised payload copied."); }
    catch { setNote("Copying isn't allowed in this browser; select the text and copy it instead."); }
  }

  function report() {
    if (!result) return;
    // The report never contains the original payload or any detected value: labels, positions and the sanitised text only.
    const body = { report: "Privacy Autopilot sanitisation report", enforcement: "preview — not applied to live traffic",
      session: result.session, decision: result.decision, reasons: result.reasons, rules_applied: result.rules,
      transformations: result.findings.map(f => ({ id: f.id, category: f.category, kind: f.subcategory, severity: f.severity,
        confidence: f.confidence, action: f.action, replacement: f.replacement, reviewed: f.reviewed })),
      sanitised_payload: result.decision === "BLOCK" ? null : result.sanitised };
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
    link.download = `privora-autopilot-${result.session.id}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const originalSpans = result ? result.findings.map(f => ({ start: f.start, end: f.end, finding: f })) : [];
  const placedSpans = result ? result.transformations.map(t => ({ start: t.new_start, end: t.new_end, finding: result.findings.find(f => f.id === t.finding)! })) : [];
  const counts = result ? Object.entries(result.findings.filter(f => f.replacement).reduce<Record<string, number>>((acc, f) => {
    const key = f.subcategory.replaceAll("_", " "); acc[key] = (acc[key] ?? 0) + 1; return acc; }, {})) : [];
  const decision = result ? DECISION_TEXT[result.decision] : undefined;

  return <div className="view autopilot">
    <header className="hero">
      <div>
        <span className="eyebrow"><span className="live-dot" />Privacy Autopilot · preview</span>
        <h1>Your data, <span className="grad-text">protected before it leaves.</span></h1>
        <p>Paste what an AI agent is about to send. Privora finds sensitive information, applies your rules and shows exactly what would leave: redacted, tokenised, masked, held for review or blocked.</p>
      </div>
      <div className="hero-cta" style={{ alignItems: "flex-end" }}>
        <span className="pill hold" title="This page runs the engine on text you paste. It does not change what happens to real agent traffic yet.">Preview: not enforcing live traffic</span>
        <span className="faint" style={{ fontSize: 12 }}>{list[0] ? `Last scan ${ago(list[0].at, now)}` : "No scans yet"} · engine: patterns and rules, no AI</span>
      </div>
    </header>

    <section className="ap-kpis" aria-label="Totals from previews">
      <Kpi kind="hold" label="Sensitive data detected" value={totals.found} sub="entities, across previews" />
      <Kpi kind="allow" label="Data sanitised" value={totals.cleaned} sub="redacted, tokenised or masked" />
      <Kpi kind="neutral" label="Payloads checked" value={list.length} sub="since this workspace started" />
      <Kpi kind="block" label="High-risk findings" value={totals.risk} alert={totals.risk > 0} sub="critical or high severity" />
    </section>

    <Pipeline result={stale ? undefined : result} agent={agentName} destination={destinationName} busy={busy} />

    <div className="ap-steps" aria-label="Steps">
      {(["Inspect", "Sanitise", "Protect"] as const).map((label, index) => {
        const done = index === 0 ? Boolean(result) : index === 1 ? stage === "compare" : stage === "compare" && result?.decision !== "BLOCK" && result?.decision !== "REVIEW";
        return <span key={label} className={"ap-step" + (done ? " done" : "")}><b>{index + 1}</b>{label}</span>;
      })}
    </div>

    {error && <p className="message error" role="alert" style={{ marginBottom: 14 }}>{error}</p>}
    {note && <p className="message success" role="status" style={{ marginBottom: 14 }}>{note}</p>}

    {stage === "inspect" ? <div className="ap-work">
      <section className="panel panel-pad ap-editor">
        <header className="ap-head"><div><h2>Outgoing AI-agent payload</h2>
          <p className="faint">Paste or simulate an outgoing request to find sensitive information before it reaches an external service. It is checked by this workspace&apos;s Privora and never stored.</p></div></header>
        <div className="ap-samples">{SAMPLES.map(item => <button key={item.id} className="btn" onClick={() => load(item.text)}><FileText size={14} />{item.label}</button>)}</div>
        <div className="ap-pickers">
          <label>Agent<select className="input" value={agent} onChange={event => setAgent(event.target.value)}>
            <option value="">Any agent</option>{cfg?.agents.map(item => <option key={item.id} value={item.id}>{item.name} · {item.department}</option>)}</select></label>
          <label>Destination<select className="input" value={destination} onChange={event => setDestination(event.target.value)}>
            {cfg?.destinations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        </div>
        {result && !stale
          ? <div className="ap-preview" aria-label="Payload with findings highlighted"><Marked text={scannedText} spans={originalSpans} selected={selected} onSelect={setSelected} /></div>
          : <textarea className="textarea ap-input" value={text} maxLength={20000} onChange={event => { setText(event.target.value); setReviewed({}); }}
              placeholder="e.g. Customer Priya Rao (priya@example.com) says invoice 7781 failed…" aria-label="Outgoing payload" />}
        <div className="ap-editor-foot">
          <span className="faint">{text.length.toLocaleString()} / 20,000 characters{stale ? " · edited since the last scan" : ""}</span>
          <div className="ap-actions">
            {result && !stale && <button className="btn" onClick={() => { setResult(undefined); setScannedText(""); }}>Edit text</button>}
            <button className="btn" onClick={() => load("")} disabled={!text}><Eraser size={14} />Clear</button>
            <button className={"btn primary" + (busy ? " ap-busy" : "")} onClick={() => void scan()} disabled={busy || !text.trim()}>
              <ScanSearch size={15} />{busy ? "Scanning…" : result && !stale ? "Scan again" : "Scan for sensitive information"}</button>
          </div>
        </div>
      </section>

      <section className="panel panel-pad ap-results" aria-live="polite">
        {!result || stale ? <Empty title={stale ? "The text changed" : "No scan yet"}>{stale ? "Scan again to update the findings." : "Load a sample or paste a payload, then scan it. Findings appear here with their category, severity, confidence and the action your rules choose."}</Empty> : <>
          <header className="ap-head"><div><span className="faint ap-kicker">Scan complete · {result.session.id}</span>
            <h2>{result.summary.findings ? `${result.summary.findings} ${result.summary.findings === 1 ? "finding" : "findings"}` : "No findings"}</h2></div>
            <div className="ap-sev">{SEVERITIES.map(level => result.summary.by_severity[level] ? <span key={level} className={`ap-sev-chip ${level}`}>{result.summary.by_severity[level]} {level}</span> : null)}</div></header>

          <div className={`ap-decision ${decision!.kind}`}>
            {result.decision === "BLOCK" ? <ShieldX size={22} /> : <ShieldCheck size={22} />}
            <div><strong>Decision: {decision!.title}</strong><ul>{result.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
              <span className="faint">Simulated decision. Rules applied: {Object.entries(result.rules).map(([cat, action]) => `${cat} → ${action}`).join(" · ")}</span></div>
          </div>

          {result.findings.length > 0 && <ol className="ap-findings">{result.findings.map(f => <li key={f.id} className={`ap-finding ${f.category}${selected === f.id ? " on" : ""}`}>
            <button className="ap-finding-main" onClick={() => setSelected(selected === f.id ? undefined : f.id)} aria-expanded={selected === f.id}>
              <span className={`ap-badge ${f.severity}`}>{f.severity}</span>
              <span className="ap-finding-what"><b>{f.subcategory.replaceAll("_", " ")}</b><span className="faint">{CATEGORY_NAME[f.category]}</span></span>
              <code className="ap-masked" title="Shown masked">{f.preview}</code>
              <span className="ap-conf" title="How sure the pattern is about the shape of this value, not proof it is sensitive">{f.confidence} confidence</span>
              <span className="ap-act">{f.needs_review ? "needs review" : ACTION_NAME[f.action]}</span>
            </button>
            {selected === f.id && <div className="ap-finding-more">
              <span>Why: {f.why}. Characters {f.start}–{f.end}.</span>
              {f.replacement && <span>Becomes <code>{f.replacement}</code></span>}
              {f.confidence === "low" && <span className="ap-review">This is a guess from context.
                <button className="btn" onClick={() => review(f, "confirm")}>It is sensitive</button>
                <button className="btn" onClick={() => review(f, "dismiss")}>Not sensitive</button></span>}
            </div>}
          </li>)}</ol>}

          <div className="ap-actions" style={{ marginTop: 16 }}>
            {result.decision === "BLOCK"
              ? <span className="message error" style={{ flex: 1 }}>Blocked by policy. There is no “continue anyway”: an override would be a separate administrator action with its own audit record, and it isn&apos;t part of this preview.</span>
              : <button className="btn primary big" onClick={() => setStage("compare")}><Sparkles size={16} />{result.decision === "ALLOW" ? "View the payload" : "Sanitise payload"}</button>}
          </div>
        </>}
      </section>
    </div>

    : result && <section className="panel panel-pad ap-compare">
      <header className="ap-head"><div><span className="faint ap-kicker">{result.session.id} · {destinationName || "no destination"}</span>
        <h2>{result.decision === "REVIEW" ? "Sanitised, waiting for review" : "Protected payload"}</h2></div>
        <span className={`pill ${decision!.kind}`}>{decision!.title}</span></header>
      <div className="ap-cols">
        <div><h3 className="ap-col-title">Original payload</h3><div className="ap-preview"><Marked text={scannedText} spans={originalSpans} selected={selected} onSelect={setSelected} /></div></div>
        <div><h3 className="ap-col-title">Sanitised payload</h3><div className="ap-preview after"><Marked text={result.sanitised} spans={placedSpans} selected={selected} onSelect={setSelected} sanitised /></div></div>
      </div>
      <div className="ap-diff">
        {counts.length ? counts.map(([kind, count]) => <span key={kind}>{count} {kind}{count === 1 ? "" : "s"} protected</span>) : <span>No values needed changing.</span>}
        <span className="faint">{result.summary.transformations} transformations applied</span>
      </div>
      <div className="ap-actions">
        <button className="btn" onClick={() => setStage("inspect")}><RotateCcw size={14} />Back to editing</button>
        <button className="btn" onClick={() => void scan()}><ScanSearch size={14} />Re-run</button>
        <button className="btn" onClick={() => void copy()} disabled={result.decision === "REVIEW"} title={result.decision === "REVIEW" ? "Review the open findings first" : undefined}><ClipboardCopy size={14} />Copy sanitised</button>
        <button className="btn primary" onClick={report}><Download size={14} />Download report</button>
      </div>
    </section>}

    <details className="panel panel-pad ap-rules">
      <summary><b>Rules</b> <span className="faint">What happens to each kind of data. The destination can tighten or relax them.</span></summary>
      {cfg && effective && <div className="ap-rule-grid">{cfg.categories.map(category => {
        const forced = cfg.destinations.find(item => item.id === destination)?.overrides[category];
        return <label key={category} className="ap-rule"><span><b>{CATEGORY_NAME[category]}</b>{forced && <span className="faint"> · {destinationName} sets {ACTION_NAME[forced].toLowerCase()}</span>}</span>
          <select className="input" value={rules[category] ?? cfg.defaults[category]} onChange={event => setRules(prev => ({ ...prev, [category]: event.target.value as Action }))}>
            {cfg.actions.filter(action => !(action === "mask" && (category === "credential" || category === "infrastructure"))).map(action => <option key={action} value={action}>{ACTION_NAME[action]}</option>)}
          </select></label>;
      })}
        <label className="ap-rule"><span><b>Custom sensitive keywords</b><span className="faint"> · comma separated</span></span>
          <input className="input" value={keywords} onChange={event => setKeywords(event.target.value)} placeholder="Bluebird, Q3 forecast" /></label>
      </div>}
      <p className="faint" style={{ marginTop: 10, fontSize: 12.5 }}>Secrets and infrastructure details are never partially masked: masking would leave part of them readable. Changes apply on the next scan.</p>
    </details>

    <section className="section">
      <header><h2>History</h2><p>Metadata only: the text and the values found are never kept. Cleared when this workspace restarts.</p></header>
      {list.length === 0 ? <div className="panel"><Empty title="No previews yet">Each scan adds a row here.</Empty></div>
        : <div className="panel ap-history"><table className="table">
          <thead><tr><th>Session</th><th>When</th><th>Agent</th><th>Destination</th><th>Findings</th><th>Changed</th><th>Decision</th></tr></thead>
          <tbody>{list.map(item => <Fragment key={item.id}>
            <tr onClick={() => setOpenSession(openSession === item.id ? undefined : item.id)} style={{ cursor: "pointer" }}>
              <td className="mono">{item.id}</td><td className="faint">{ago(item.at, now)}</td>
              <td>{cfg?.agents.find(a => a.id === item.agent)?.name ?? "Any"}</td>
              <td>{cfg?.destinations.find(d => d.id === item.destination)?.name ?? "—"}</td>
              <td className="num">{item.findings}</td><td className="num">{item.transformations}</td>
              <td><span className={`pill ${DECISION_TEXT[item.decision].kind}`}>{DECISION_TEXT[item.decision].title}</span></td>
            </tr>
            {openSession === item.id && <tr className="ap-history-more"><td colSpan={7}>
              {item.characters.toLocaleString()} characters · {Object.entries(item.by_category).filter(([, n]) => n).map(([cat, n]) => `${n} ${cat}`).join(", ") || "no findings"}
              {" · actions: "}{item.actions.join(", ") || "none"}{" · rules: "}{Object.entries(item.rules).map(([cat, action]) => `${cat} → ${action}`).join(", ")}
            </td></tr>}
          </Fragment>)}</tbody>
        </table></div>}
    </section>
  </div>;
}

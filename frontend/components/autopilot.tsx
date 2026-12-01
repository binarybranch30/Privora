"use client";

// Privacy Autopilot (Phase 1, preview). The text a person pastes goes to this workspace's own Privora
// instance, which runs the same deterministic engine the delivery path will use (privora/sanitize.py)
// and keeps nothing but counts and categories. Nothing here changes a decision about real traffic.

import { ClipboardCopy, Download, Eraser, FileText, FileUp, RotateCcw, ScanSearch, ShieldCheck, ShieldX, Sparkles, X } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { ago } from "@/lib/format";
import { useNow, usePoll } from "@/lib/hooks";
import { useCalm } from "@/lib/motion";
import { Empty, Kpi } from "./ui";

type Category = "credential" | "financial" | "personal" | "confidential" | "infrastructure";
type Action = "allow" | "redact" | "tokenise" | "mask" | "review" | "block";
type Decision = "ALLOW" | "SANITISE" | "REVIEW" | "BLOCK";
type Finding = { id: string; start: number; end: number; category: Category; subcategory: string; severity: "critical" | "high" | "medium" | "info";
  confidence: "high" | "medium" | "low"; why: string; action: Action; needs_review: boolean; reviewed: "confirm" | "dismiss" | null;
  label: string; replacement: string | null; preview: string };
type Transformation = { finding: string; start: number; end: number; new_start: number; new_end: number; replacement: string };
type Session = { id: string; at: string; agent: string | null; destination: string | null; characters: number; findings: number;
  source?: "text" | "file"; file_type?: string | null;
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
// Text formats only: the browser reads the file and sends its text. PDF and Word would need new libraries.
const ACCEPT = ".txt,.md,.csv,.tsv,.json,.log,.eml,.xml,.html,.yaml,.yml,.toml,.ini,.cfg,.conf,.env,.sql,.py,.js,.ts,.tsx,.jsx,.java,.go,.rb,.php,.cs,.c,.cpp,.sh";
const MAX_CHARS = 200000;
type LoadedFile = { name: string; size: number; ext: string; lines: number };

function bytes(value: number) {
  return value < 1024 ? `${value} B` : value < 1048576 ? `${(value / 1024).toFixed(1)} KB` : `${(value / 1048576).toFixed(1)} MB`;
}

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

type Phase = "start" | "travel" | "check" | "allow" | "onward" | "arrived" | "hold" | "tray" | "block";
const FLOW_W = 1000, FLOW_H = 270, GATE = 500, ROW_Y = 132;
const SPOT: Record<Phase, [number, number]> = {
  start: [262, ROW_Y], travel: [418, ROW_Y], check: [418, ROW_Y], allow: [GATE, ROW_Y], onward: [700, ROW_Y], arrived: [700, ROW_Y],
  hold: [418, ROW_Y], tray: [GATE, 222], block: [404, ROW_Y],
};
const TOKEN_PHASE: Record<Phase, string> = { start: "travel", travel: "travel", check: "check", allow: "allow", onward: "onward", arrived: "arrived",
  hold: "hold", tray: "hold", block: "block" };

function finalPhase(decision?: Decision): Phase {
  return decision === "BLOCK" ? "block" : decision === "REVIEW" ? "tray" : decision ? "arrived" : "start";
}

/**
 * The flow graph, drawn with the same pieces as the Overview's gate scene: the agent, the Privora gate with
 * its door, the document card and the holding tray. The card plays the decision Privora returned: through
 * (sensitive spots turning green when sanitised), into the tray for review, or stopped at the door. Remounted
 * (by key) for every scan, so each scan plays from the start.
 */
function FlowGraph({ result, busy, title, agent, destination }: { result?: Result; busy: boolean; title: string; agent: string; destination: string }) {
  const calm = useCalm();
  const decision = result?.decision;
  const [phase, setPhase] = useState<Phase>(() => (calm && !busy ? finalPhase(decision) : "start"));
  useEffect(() => {
    if (calm && !busy) return;
    if (!busy && !decision) return;
    const steps: [number, Phase][] = [[60, "travel"], [1350, "check"]];
    if (!busy) {
      if (decision === "BLOCK") steps.push([2500, "block"]);
      else if (decision === "REVIEW") steps.push([2500, "hold"], [3400, "tray"]);
      else steps.push([2500, "allow"], [3300, "onward"], [4700, "arrived"]);
    }
    const timers = steps.map(([at, next]) => window.setTimeout(() => setPhase(next), at));
    return () => timers.forEach(window.clearTimeout);
  }, [busy, decision, calm]);

  const findings = (result?.findings ?? []).slice(0, 10);
  const label = title.length > 26 ? title.slice(0, 25) + "…" : title;
  const width = Math.max(150, Math.min(240, label.length * 7.2 + 64));
  const half = width / 2;
  const [x, y] = SPOT[phase];
  const cleaned = phase === "allow" || phase === "onward" || phase === "arrived";
  const doorOpen = decision !== "BLOCK" && decision !== "REVIEW";
  const flash = phase === "allow" ? "open" : phase === "hold" ? "hold" : phase === "block" ? "block" : undefined;
  const caption = phase === "check" ? (busy ? "Inspecting…" : `${result?.summary.findings ?? 0} found`)
    : phase === "allow" ? (decision === "ALLOW" ? "Nothing to hide" : `${result?.summary.transformations} replaced`)
    : phase === "arrived" ? (decision === "ALLOW" ? "Delivered as written" : "Delivered sanitised")
    : phase === "hold" || phase === "tray" ? "Held for review" : phase === "block" ? "Blocked" : "";
  const agentInitials = (agent || "AI agent").split(/\s+/).map(part => part[0]).join("").slice(0, 2).toUpperCase();

  return <section className="stage ap-flow" aria-label={decision ? `Flow: ${DECISION_TEXT[decision].title}` : "Flow: waiting for a payload"}>
    <div className="stage-scroll"><svg viewBox={`0 0 ${FLOW_W} ${FLOW_H}`} role="img">
      <rect className="scene-zone" x={14} y={14} width={270} height={FLOW_H - 28} rx={18} />
      <rect className="scene-zone gate" x={GATE - 75} y={14} width={150} height={FLOW_H - 28} rx={18} />
      <rect className="scene-zone" x={716} y={14} width={FLOW_W - 730} height={FLOW_H - 28} rx={18} />
      <text className="zone-title" x={34} y={42}>AI AGENT</text>
      <text className="zone-sub" x={34} y={60}>sends a document</text>
      <text className="gate-title" x={GATE} y={42} textAnchor="middle">PRIVORA</text>
      <text className="zone-sub" x={GATE} y={60} textAnchor="middle">finds and hides</text>
      <text className="zone-title" x={736} y={42}>DESTINATION</text>
      <text className="zone-sub" x={736} y={60}>receives only what&apos;s allowed</text>

      <path className="route" d={`M 200 ${ROW_Y} C 300 ${ROW_Y}, 360 ${ROW_Y}, ${GATE - 12} ${ROW_Y}`} />
      <path className="route lane" d={`M ${GATE + 12} ${ROW_Y} L 740 ${ROW_Y}`} />

      <g className="person" data-sending={phase === "travel" ? "" : undefined}>
        <circle className="person-pulse" cx={160} cy={ROW_Y} r={26} />
        <circle className="person-ring" cx={160} cy={ROW_Y} r={22} />
        <text className="person-initials" x={160} y={ROW_Y + 4} textAnchor="middle">{agentInitials}</text>
        <text className="person-name" x={160} y={ROW_Y + 44} textAnchor="middle">{agent || "Any agent"}</text>
      </g>

      <rect className="gate-wall-soft" x={GATE - 10} y={78} width={20} height={130} rx={10} />
      <rect className="gate-wall" x={GATE - 1.5} y={78} width={3} height={130} rx={1.5} />
      <g className={`door ${doorOpen ? "open" : "locked"}`} data-flash={flash}>
        <circle className="door-ring" cx={GATE} cy={ROW_Y} r={20} />
        <rect className="frame" x={GATE - 10} y={ROW_Y - 22} width={20} height={44} rx={6} />
        <rect className="leaf top" x={GATE - 6} y={ROW_Y - 18} width={12} height={17} rx={3} />
        <rect className="leaf bottom" x={GATE - 6} y={ROW_Y + 1} width={12} height={17} rx={3} />
      </g>
      <g className="tray-group" opacity={phase === "tray" ? 1 : .4}>
        <rect className="tray" x={GATE - 70} y={205} width={140} height={34} rx={9} />
        <text className="tray-label" x={GATE - 60} y={226}>{phase === "tray" ? "awaiting review" : "review tray"}</text>
      </g>

      <g className={`svc ${decision && decision !== "BLOCK" && decision !== "REVIEW" ? "approved" : "review"}`} data-flash={phase === "arrived" ? "receive" : undefined}>
        <rect className="svc-card" x={756} y={ROW_Y - 32} width={214} height={64} rx={14} />
        <circle className="svc-dot" cx={776} cy={ROW_Y - 10} r={5} />
        <text className="svc-name" x={790} y={ROW_Y - 5}>{destination || "Destination"}</text>
        <text className="svc-sub" x={776} y={ROW_Y + 18}>{phase === "arrived" ? (decision === "ALLOW" ? "received the payload" : "received the sanitised payload") : decision === "BLOCK" ? "receives nothing" : decision === "REVIEW" ? "waiting" : "external service"}</text>
      </g>

      <g className="token" data-phase={TOKEN_PHASE[phase]}
        style={{ transform: `translate(${x}px, ${y}px)`, transition: phase === "start" ? "none" : "transform 1.25s cubic-bezier(.22, 1, .36, 1)" }}>
        <rect className="scan" x={-half - 6} y={-20} width={width + 12} height={40} rx={20} />
        <rect className="card" x={-half} y={-14} width={width} height={28} rx={14} />
        <path className="icon" d={`M ${-half + 11} -7 h 7 l 4 4 v 10 h -11 z M ${-half + 18} -7 v 4 h 4`} />
        <text className="title" x={-half + 29} y={4}>{label}</text>
        <path className="crack" d={`M ${-half * .2} -14 l 5 9 l -6 6 l 7 13`} />
        <g className="stamp allow" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--allow)" />
          <path d="M -4 0 l 3 3 l 5 -6" fill="none" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" /></g>
        <g className="stamp hold" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--hold)" />
          <path d="M -2.5 -4 v 8 M 2.5 -4 v 8" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" /></g>
        <g className="stamp block" transform={`translate(${half - 2} -14)`}><circle r={9} fill="var(--block)" />
          <path d="M -3.5 -3.5 l 7 7 M 3.5 -3.5 l -7 7" stroke="var(--on-state)" strokeWidth={2} strokeLinecap="round" /></g>
        {/* One spot per finding: red (or its category colour) until the gate replaces it. */}
        <g transform={`translate(${-((findings.length - 1) * 11) / 2} 22)`}>
          {findings.map((finding, index) => <circle key={finding.id} cx={index * 11} cy={0} r={3.6}
            className={`ap-spot ${finding.category}${cleaned && finding.replacement ? " clean" : ""}${finding.action === "allow" ? " kept" : ""}`} style={{ transitionDelay: `${index * 70}ms` }} />)}
        </g>
        <g transform="translate(0 -34)">
          <rect className="caption-bg" x={-64} y={-11} width={128} height={22} rx={11} />
          <text className="caption" x={0} y={4} textAnchor="middle">{caption}</text>
        </g>
      </g>
    </svg></div>
    <p className="ap-pipe-caption">{busy ? "Inspecting the payload…"
      : !decision ? "Load a file or paste text and scan it. The card plays the decision Privora returns."
      : decision === "BLOCK" ? "Stopped at the gate: this payload must not leave."
      : decision === "REVIEW" ? "Held in the review tray until a person confirms the open findings."
      : decision === "SANITISE" ? `${result!.summary.transformations} sensitive ${result!.summary.transformations === 1 ? "value was" : "values were"} replaced at the gate; the rest travelled on unchanged.`
      : "Nothing restricted was found by the supported patterns; the payload passed as written."}</p>
  </section>;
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
  const [file, setFile] = useState<LoadedFile | null>(null);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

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
        keywords: keywords.split(",").map(item => item.trim()).filter(Boolean).slice(0, 40), reviewed: nextReviewed,
        source: file ? "file" : "text", file_type: file && /^[a-z0-9]{1,10}$/.test(file.ext) ? file.ext : undefined };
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
    setText(sample); setFile(null); setResult(undefined); setReviewed({}); setScannedText(""); setStage("inspect"); setNote(""); setError("");
  }

  /** Read a text file in the browser. Nothing is sent until Scan; the file name never leaves the browser. */
  async function open(chosen: File | undefined) {
    if (!chosen) return;
    setError(""); setNote("");
    const ext = (chosen.name.split(".").pop() ?? "").toLowerCase();
    if (chosen.size > 2 * 1024 * 1024) { setError(`${chosen.name} is ${bytes(chosen.size)}; files up to 2 MB of text are supported.`); return; }
    if (!ACCEPT.split(",").includes("." + ext)) { setError(`.${ext || "?"} files aren't supported yet. Use a text format such as .txt, .csv, .json, .md, .eml or source code.`); return; }
    const content = await chosen.text();
    if (content.includes("\u0000")) { setError(`${chosen.name} looks like a binary file. Only text files can be scanned.`); return; }
    if (content.length > MAX_CHARS) { setError(`${chosen.name} has ${content.length.toLocaleString()} characters; the limit is ${MAX_CHARS.toLocaleString()}.`); return; }
    if (!content.trim()) { setError(`${chosen.name} is empty.`); return; }
    setText(content); setFile({ name: chosen.name, size: chosen.size, ext, lines: content.split("\n").length });
    setResult(undefined); setReviewed({}); setScannedText(""); setStage("inspect");
  }

  function downloadSanitised() {
    if (!result || result.decision === "BLOCK" || result.decision === "REVIEW") return;
    const base = file ? file.name.replace(/\.[^.]+$/, "") : "payload";
    const ext = file?.ext || "txt";
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([result.sanitised], { type: "text/plain;charset=utf-8" }));
    link.download = `${base}.sanitised.${ext}`;
    link.click();
    URL.revokeObjectURL(link.href);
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

    <FlowGraph key={busy ? "busy" : stale || !result ? "idle" : result.session.id} result={stale ? undefined : result} busy={busy}
      title={file?.name ?? (text.trim() ? "Pasted text" : "No payload yet")} agent={agentName} destination={destinationName} />

    <div className="ap-steps" aria-label="Steps">
      {(["Inspect", "Sanitise", "Protect"] as const).map((label, index) => {
        const done = index === 0 ? Boolean(result) : index === 1 ? stage === "compare" : stage === "compare" && result?.decision !== "BLOCK" && result?.decision !== "REVIEW";
        return <span key={label} className={"ap-step" + (done ? " done" : "")}><b>{index + 1}</b>{label}</span>;
      })}
    </div>

    {error && <p className="message error" role="alert" style={{ marginBottom: 14 }}>{error}</p>}
    {note && <p className="message success" role="status" style={{ marginBottom: 14 }}>{note}</p>}

    {stage === "inspect" ? <div className="ap-work">
      <section className={"panel panel-pad ap-editor" + (dragging ? " dragging" : "")}
        onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
        onDrop={event => { event.preventDefault(); setDragging(false); void open(event.dataTransfer.files[0]); }}>
        <header className="ap-head"><div><h2>Outgoing AI-agent payload</h2>
          <p className="faint">Drop in a file an agent is about to send, or paste text. It is checked by this workspace&apos;s Privora and never stored; the file name stays in your browser.</p></div></header>
        <div className="ap-drop">
          <FileUp size={20} aria-hidden="true" />
          {file ? <span className="ap-file"><b>{file.name}</b><span className="faint">{bytes(file.size)} · {file.lines.toLocaleString()} lines</span>
            <button className="icon-btn" aria-label="Remove the file" onClick={() => load("")}><X size={14} /></button></span>
            : <span><b>Drop a text file here</b> <span className="faint">or</span></span>}
          <button className="btn" onClick={() => picker.current?.click()}>{file ? "Choose another file" : "Choose file"}</button>
          <input ref={picker} type="file" accept={ACCEPT} hidden onChange={event => { void open(event.target.files?.[0]); event.target.value = ""; }} />
          <span className="faint ap-drop-note">.txt .csv .json .md .eml .log, source code · up to {MAX_CHARS.toLocaleString()} characters</span>
        </div>
        <div className="ap-samples">{SAMPLES.map(item => <button key={item.id} className="btn" onClick={() => load(item.text)}><FileText size={14} />{item.label}</button>)}</div>
        <div className="ap-pickers">
          <label>Agent<select className="input" value={agent} onChange={event => setAgent(event.target.value)}>
            <option value="">Any agent</option>{cfg?.agents.map(item => <option key={item.id} value={item.id}>{item.name} · {item.department}</option>)}</select></label>
          <label>Destination<select className="input" value={destination} onChange={event => setDestination(event.target.value)}>
            {cfg?.destinations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        </div>
        {result && !stale
          ? <div className="ap-preview" aria-label="Payload with findings highlighted"><Marked text={scannedText} spans={originalSpans} selected={selected} onSelect={setSelected} /></div>
          : <textarea className="textarea ap-input" value={text} maxLength={MAX_CHARS} onChange={event => { setText(event.target.value); setReviewed({}); }}
              placeholder="e.g. Customer Priya Rao (priya@example.com) says invoice 7781 failed…" aria-label="Outgoing payload" />}
        <div className="ap-editor-foot">
          <span className="faint">{text.length.toLocaleString()} / {MAX_CHARS.toLocaleString()} characters{stale ? " · edited since the last scan" : ""}</span>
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
        <div><h3 className="ap-col-title">Original{file ? ` · ${file.name}` : " payload"}</h3><div className="ap-preview"><Marked text={scannedText} spans={originalSpans} selected={selected} onSelect={setSelected} /></div></div>
        <div><h3 className="ap-col-title">Sanitised{file ? ` · ${file.name.replace(/\.[^.]+$/, "")}.sanitised.${file.ext}` : " payload"}</h3><div className="ap-preview after"><Marked text={result.sanitised} spans={placedSpans} selected={selected} onSelect={setSelected} sanitised /></div></div>
      </div>
      <div className="ap-diff">
        {counts.length ? counts.map(([kind, count]) => <span key={kind}>{count} {kind}{count === 1 ? "" : "s"} protected</span>) : <span>No values needed changing.</span>}
        <span className="faint">{result.summary.transformations} transformations applied</span>
      </div>
      <div className="ap-actions">
        <button className="btn" onClick={() => setStage("inspect")}><RotateCcw size={14} />Back to editing</button>
        <button className="btn" onClick={() => void scan()}><ScanSearch size={14} />Re-run</button>
        <button className="btn" onClick={() => void copy()} disabled={result.decision === "REVIEW"} title={result.decision === "REVIEW" ? "Review the open findings first" : undefined}><ClipboardCopy size={14} />Copy sanitised</button>
        <button className="btn" onClick={report}><Download size={14} />Download report</button>
        <button className="btn primary" onClick={downloadSanitised} disabled={result.decision === "REVIEW"}
          title={result.decision === "REVIEW" ? "Review the open findings first" : undefined}><Download size={14} />Download sanitised {file ? "file" : "text"}</button>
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
              {item.source === "file" ? `File (.${item.file_type ?? "?"})` : "Pasted text"} · {item.characters.toLocaleString()} characters · {Object.entries(item.by_category).filter(([, n]) => n).map(([cat, n]) => `${n} ${cat}`).join(", ") || "no findings"}
              {" · actions: "}{item.actions.join(", ") || "none"}{" · rules: "}{Object.entries(item.rules).map(([cat, action]) => `${cat} → ${action}`).join(", ")}
            </td></tr>}
          </Fragment>)}</tbody>
        </table></div>}
    </section>
  </div>;
}

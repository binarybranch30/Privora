"use client";

import { Check, Plus, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Provider } from "@/lib/api";

/** Published pages whose readings were checked by hand against their text. */
export const SUGGESTIONS = [
  { name: "Anthropic API", url: "https://www.anthropic.com/legal/commercial-terms", kind: "Commercial terms" },
  { name: "OpenAI API", url: "https://developers.openai.com/api/docs/guides/your-data", kind: "API data controls" },
  { name: "Google Vertex AI", url: "https://docs.cloud.google.com/vertex-ai/generative-ai/docs/data-governance", kind: "Data governance" },
  { name: "Azure OpenAI", url: "https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy", kind: "Data, privacy and security" },
  { name: "Perplexity Enterprise", url: "https://www.perplexity.ai/hub/legal/enterprise-terms-of-service", kind: "Enterprise terms" },
  { name: "Notion AI", url: "https://www.notion.com/help/notion-ai-security-practices", kind: "AI security practices" },
  { name: "Slack", url: "https://slack.com/trust/data-management/privacy-principles", kind: "AI privacy principles" },
  { name: "Atlassian Intelligence", url: "https://www.atlassian.com/trust/atlassian-intelligence", kind: "AI trust page" },
  { name: "Figma AI", url: "https://www.figma.com/legal/ai-terms/", kind: "AI terms" },
  { name: "Dropbox AI", url: "https://www.dropbox.com/ai-principles", kind: "AI principles" },
  { name: "DeepL Pro", url: "https://www.deepl.com/en/pro-data-security", kind: "Data security" },
  { name: "Cursor", url: "https://cursor.com/privacy", kind: "Privacy policy" },
  { name: "Linear", url: "https://linear.app/dpa", kind: "Data processing addendum" },
];

const FETCH_PROBLEM: Record<string, string> = {
  ROBOTS_DENIED: "the site's robots.txt doesn't allow automated reading of this page",
  ROBOTS_UNAVAILABLE: "the site's robots.txt couldn't be read, so Privora won't fetch the page",
  URL_NOT_ALLOWLISTED: "the page redirects to a different website, which Privora doesn't follow",
  NONPUBLIC_ADDRESS: "the address doesn't resolve to a public server",
  POLICY_UNAVAILABLE: "the page wasn't found",
  MALFORMED_POLICY: "the page has no readable text (it may need JavaScript to render)",
  RESPONSE_TOO_LARGE: "the page is larger than 4 MB",
  UNSUPPORTED_POLICY_TYPE: "the address isn't a web page",
  UNSUPPORTED_CONTENT_ENCODING: "the site sent the page in an encoding Privora doesn't accept",
  FETCH_FAILED: "the site didn't answer",
};

export function fetchProblem(status: string) {
  return FETCH_PROBLEM[status] ?? status.replaceAll("_", " ").toLowerCase();
}

type Candidate = { url: string; text: string; kind: string; score: number; status: string;
  dimensions: Record<string, "RESOLVED" | "AMBIGUOUS">; reasons: string[] };
type Discovery = { entered: string; site: string; name: string; pages_read: number; confident: boolean;
  chosen: Candidate | null; candidates: Candidate[] };
type AddResult = { id?: string; status: string; name: string; policy_url?: string; discovery: Discovery | null };

const TOPIC: Record<string, string> = { training: "training", retention: "retention", sharing: "sharing", human_review: "human access" };

function says(candidate: Candidate) {
  const entries = Object.entries(candidate.dimensions);
  if (!entries.length) return "Says nothing about training, retention, sharing or human access";
  const stated = entries.filter(([, status]) => status === "RESOLVED").map(([name]) => TOPIC[name]);
  const unclear = entries.filter(([, status]) => status === "AMBIGUOUS").map(([name]) => TOPIC[name]);
  return [stated.length ? `States ${stated.join(", ")}` : "", unclear.length ? `unclear on ${unclear.join(", ")}` : ""].filter(Boolean).join("; ");
}

function shortUrl(url: string) {
  const parsed = new URL(url);
  return parsed.hostname.replace(/^www\./, "") + (parsed.pathname === "/" ? "" : parsed.pathname.replace(/\/$/, ""));
}

export function AddProvider({ workspace, providers, close, added }: {
  workspace: string; providers: Provider[]; close: () => void; added: (id: string) => void;
}) {
  const [address, setAddress] = useState("");
  const [name, setName] = useState("");
  const [exact, setExact] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<AddResult>();
  const first = useRef<HTMLInputElement>(null);
  const watched = new Set(providers.map(item => item.policy_url));

  useEffect(() => {
    first.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  async function add(body: { address: string; name?: string; exact?: boolean }, working: string) {
    setBusy(working);
    setError("");
    try {
      const response = await api<AddResult>(workspace, "providers", { body });
      setResult(response);
      if (response.id) {
        added(response.id);
        if (response.status === "OK") { setAddress(""); setName(""); setExact(""); }
      }
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setBusy(""); }
  }

  function look(event: React.FormEvent) {
    event.preventDefault();
    const host = address.trim().replace(/^https?:\/\//, "").split("/")[0];
    setResult(undefined);
    void add({ address: address.trim(), name: name.trim() }, `Looking through ${host} for its data terms…`);
  }

  const choosing = result?.status === "NEEDS_CHOICE" ? result : undefined;
  const chosen = result?.discovery?.chosen;

  return <>
    <div className="scrim" onClick={close} />
    <aside className="drawer glass" role="dialog" aria-modal="true" aria-labelledby="add-provider-title">
      <div className="drawer-head">
        <div style={{ display: "grid", gap: 6 }}>
          <h2 id="add-provider-title" style={{ fontSize: 22 }}>Watch a provider’s terms</h2>
          <p className="muted" style={{ fontSize: 14 }}>Enter the provider’s website. Privora looks through it for the document that
            governs your content, such as its data processing, API or AI terms, and tracks it if it’s sure. Otherwise it asks you.</p>
        </div>
        <button className="btn" onClick={close} aria-label="Close"><X size={16} /></button>
      </div>

      <form onSubmit={look} style={{ display: "grid", gap: 14 }}>
        <label className="field">
          <span>Website</span>
          <input ref={first} className="input" value={address} onChange={event => setAddress(event.target.value)}
            placeholder="openai.com" autoCapitalize="none" autoCorrect="off" spellCheck={false} required />
        </label>
        <label className="field">
          <span>Name <span className="faint">(optional)</span></span>
          <input className="input" value={name} onChange={event => setName(event.target.value)} placeholder="Taken from the website" maxLength={60} />
        </label>
        <button className="btn primary" disabled={!!busy} style={{ justifySelf: "start" }}>
          <Search size={15} aria-hidden="true" />{busy ? "Looking…" : "Find and track its terms"}
        </button>
      </form>

      {busy && <p className="message working" role="status" style={{ marginTop: 16 }}><span className="pulse-dot" aria-hidden="true" />{busy} This reads up to about 25 pages and can take a minute.</p>}
      {error && <p className="message error" role="alert" style={{ marginTop: 16 }}>{error}</p>}

      {result && !choosing && result.id && <div className={"message" + (result.status === "OK" ? " success" : " error")} role="status" style={{ marginTop: 16, display: "grid", gap: 8 }}>
        {result.status === "OK"
          ? <span><strong>{result.name}</strong> is now tracked. Its terms are on the board.</span>
          : <span><strong>{result.name}</strong> was added, but Privora couldn’t read it: {fetchProblem(result.status)}. It will keep trying, and you can remove it from Services.</span>}
        {chosen && result.discovery && <span className="muted" style={{ fontSize: 13 }}>
          Chose <strong>{chosen.text || shortUrl(chosen.url)}</strong> ({shortUrl(chosen.url)}) out of {result.discovery.candidates.length} pages
          found on {result.discovery.site}: it looks like {chosen.kind} and {says(chosen).toLowerCase()}.
        </span>}
      </div>}

      {choosing && <section className="panel panel-pad" style={{ marginTop: 18, display: "grid", gap: 14 }} aria-live="polite">
        <div style={{ display: "grid", gap: 4 }}>
          <strong>Privora isn’t sure which page is {choosing.name}’s policy</strong>
          <span className="muted" style={{ fontSize: 13 }}>It read {choosing.discovery?.pages_read ?? 0} pages on {choosing.discovery?.site} but none is clearly
            a data processing, business, API or AI-data document that states what happens to your content. Pick the right one, or paste its address.</span>
        </div>
        <div className="suggestions">{(choosing.discovery?.candidates ?? []).filter(item => item.status === "OK").slice(0, 6).map(item =>
          <button key={item.url} type="button" className="suggestion" disabled={!!busy}
            onClick={() => void add({ address: item.url, name: name.trim() || choosing.name, exact: true }, `Reading ${shortUrl(item.url)}…`)}>
            <span style={{ display: "grid", gap: 2, textAlign: "left", minWidth: 0 }}>
              <strong style={{ overflowWrap: "anywhere" }}>{item.text || shortUrl(item.url)}</strong>
              <span className="faint" style={{ overflowWrap: "anywhere" }}>{shortUrl(item.url)} · {says(item)}</span>
            </span>
            <Plus size={16} className="faint" aria-hidden="true" />
          </button>)}
        </div>
        <form style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
          onSubmit={event => { event.preventDefault(); void add({ address: exact.trim(), name: name.trim() || choosing.name, exact: true }, `Reading ${exact.trim()}…`); }}>
          <input className="input mono" style={{ flex: "1 1 240px" }} type="url" value={exact} onChange={event => setExact(event.target.value)}
            placeholder={`https://${choosing.discovery?.site ?? "example.com"}/legal/data-processing`} pattern="https://.*" required aria-label="Exact address of the terms" />
          <button className="btn" disabled={!!busy}>Track this address</button>
        </form>
      </section>}

      <section style={{ marginTop: 34 }}>
        <h3 style={{ marginBottom: 4 }}>Or add a checked page</h3>
        <p className="faint" style={{ fontSize: 13, marginBottom: 12 }}>Business, API and AI-data terms whose readings were compared with their text on 30 November 2026.</p>
        <div className="suggestions">{SUGGESTIONS.map(item => {
          const done = watched.has(item.url);
          return <button key={item.url} type="button" className="suggestion" disabled={!!busy || done}
            onClick={() => void add({ address: item.url, name: item.name, exact: true }, `Reading ${item.name}’s terms…`)}
            aria-label={done ? `${item.name} is already watched` : `Add ${item.name}`}>
            <span style={{ display: "grid", gap: 2, textAlign: "left" }}>
              <strong>{item.name}</strong>
              <span className="faint">{item.kind} · {new URL(item.url).hostname.replace(/^www\./, "")}</span>
            </span>
            {done ? <Check size={16} className="allow-ink" aria-hidden="true" /> : <Plus size={16} className="faint" aria-hidden="true" />}
          </button>;
        })}</div>
      </section>
    </aside>
  </>;
}

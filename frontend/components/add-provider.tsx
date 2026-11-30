"use client";

import { Check, Plus, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Provider } from "@/lib/api";

/** Published pages whose readings were checked by hand against their text. Anyone can add any other address. */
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
  ROBOTS_DISALLOWED: "the site's robots.txt doesn't allow automated reading of this page",
  ROBOTS_UNAVAILABLE: "the site's robots.txt couldn't be read, so Privora won't fetch the page",
  URL_NOT_ALLOWLISTED: "the page redirects to a different website, which Privora doesn't follow",
  NONPUBLIC_ADDRESS: "the address doesn't resolve to a public server",
  POLICY_UNAVAILABLE: "the page wasn't found",
  MALFORMED_POLICY: "the page has no readable text (it may need JavaScript to render)",
  RESPONSE_TOO_LARGE: "the page is larger than 4 MB",
  UNSUPPORTED_CONTENT_ENCODING: "the site sent the page in an encoding Privora doesn't accept",
  FETCH_FAILED: "the site didn't answer",
};

export function fetchProblem(status: string) {
  return FETCH_PROBLEM[status] ?? status.replaceAll("_", " ").toLowerCase();
}

export function AddProvider({ workspace, providers, close, added }: {
  workspace: string; providers: Provider[]; close: () => void; added: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ id: string; status: string; name: string }>();
  const first = useRef<HTMLInputElement>(null);
  const watched = new Set(providers.map(item => item.policy_url));

  useEffect(() => {
    first.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  async function submit(event?: React.FormEvent, pick?: { name: string; url: string }) {
    event?.preventDefault();
    const body = { name: (pick?.name ?? name).trim(), policy_url: (pick?.url ?? url).trim() };
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      const response = await api<{ id: string; status: string }>(workspace, "providers", { body });
      setResult({ ...response, name: body.name });
      added(response.id);
      if (response.status === "OK") { setName(""); setUrl(""); }
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setBusy(false); }
  }

  return <>
    <div className="scrim" onClick={close} />
    <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby="add-provider-title">
      <div className="drawer-head">
        <div style={{ display: "grid", gap: 6 }}>
          <h2 id="add-provider-title" style={{ fontSize: 22 }}>Watch a provider’s terms</h2>
          <p className="muted" style={{ fontSize: 14 }}>Give the address of the page where a service publishes what it does with your data.
            Privora reads it from that website only, checks it every 15 minutes, and holds confidential work if it stops meeting your rule.</p>
        </div>
        <button className="btn" onClick={close} aria-label="Close"><X size={16} /></button>
      </div>

      <form onSubmit={event => void submit(event)} style={{ display: "grid", gap: 14 }}>
        <label className="field">
          <span>Provider name</span>
          <input ref={first} className="input" value={name} onChange={event => setName(event.target.value)} placeholder="Acme AI" minLength={2} maxLength={60} required />
        </label>
        <label className="field">
          <span>Address of its published terms</span>
          <input className="input mono" type="url" inputMode="url" value={url} onChange={event => setUrl(event.target.value)}
            placeholder="https://acme.ai/legal/data-processing" pattern="https://.*" required />
        </label>
        <button className="btn primary" disabled={busy} style={{ justifySelf: "start" }}>
          <Plus size={15} aria-hidden="true" />{busy ? "Reading the page…" : "Add and read now"}
        </button>
      </form>

      {error && <p className="message error" role="alert" style={{ marginTop: 16 }}>{error}</p>}
      {result && <p className={"message" + (result.status === "OK" ? "" : " error")} role="status" style={{ marginTop: 16 }}>
        {result.status === "OK"
          ? <><strong>{result.name}</strong> is now watched. Its terms were read and are on the board.</>
          : <><strong>{result.name}</strong> was added, but Privora couldn’t read it: {fetchProblem(result.status)}. It will keep trying, and you can remove it from Services.</>}
      </p>}

      <section style={{ marginTop: 34 }}>
        <h3 style={{ marginBottom: 4 }}>Or start from a checked page</h3>
        <p className="faint" style={{ fontSize: 13, marginBottom: 12 }}>Business, API and AI-data terms whose readings were compared with their text on 30 November 2026.</p>
        <div className="suggestions">{SUGGESTIONS.map(item => {
          const done = watched.has(item.url);
          return <button key={item.url} type="button" className="suggestion" disabled={busy || done}
            onClick={() => void submit(undefined, item)} aria-label={done ? `${item.name} is already watched` : `Add ${item.name}`}>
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

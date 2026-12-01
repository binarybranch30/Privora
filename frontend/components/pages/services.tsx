"use client";

import { Plus } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { api, type Provider } from "@/lib/api";
import { DIMENSIONS, fetchProblem } from "@/lib/format";
import { useAction, usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";
import { DimCell, ServiceBadge } from "../bits";
import { Dialog, Empty, ErrorText, Loading, PageHeader, RowLink, Section, When } from "../ui";

/** Published pages whose readings were checked by hand against their text (see tests/test_claims.py). */
const SUGGESTIONS = [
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

export function ServicesPage() {
  const { workspace, base, overview } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const services = usePoll(signal => api<Provider[]>(workspace, "services", { signal }), 4000, workspace);
  const production = overview?.workspace.environment === "production";
  const adding = params.get("add") === "1";
  const setAdding = (open: boolean) => router.replace(`${base}/services${open ? "?add=1" : ""}`);
  const list = services.data ?? [];

  return <>
    <PageHeader title="Services"
      description={production
        ? "Outside services your agents use, and the published terms Privora reads for each. Add any provider by its website."
        : "The four fictional AI services Northstar's agents use. Their terms are published on the Policy Sandbox site, which anyone with the passcode can edit."}
      actions={production && <button type="button" className="btn btn-primary" onClick={() => setAdding(true)}><Plus size={14} />Add a service</button>} />
    <Section title="Watched services" description="Status says whether confidential documents may go to the service now. The four topics show what the current terms say, checked against your rule." flush>
      {!services.data ? <Loading /> : list.length === 0 ? <Empty>No services yet.{production && " Add one by its website."}</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Service</th><th>Status</th><th>Terms last read</th>{DIMENSIONS.map(name => <th key={name}>{{ training: "AI training", retention: "Retention", sharing: "Sharing", human_review: "Human access" }[name]}</th>)}<th className="text-right">Held</th></tr></thead>
          <tbody>{list.map(service => <RowLink key={service.id} href={`${base}/services/${service.id}`}>
            <td><div className="font-medium">{service.name}</div><div className="text-xs text-faint">{service.kind === "SOURCE" ? "Document source" : service.category || "Service"}</div></td>
            <td><ServiceBadge service={service} /></td>
            <td className="text-muted">{service.fetch_status === "OK" || service.fetch_status === "INTERNAL" ? <When at={service.last_checked} />
              : service.fetch_status === "PENDING" ? "not yet" : <span className="text-bad" title={fetchProblem(service.fetch_status)}>failed</span>}</td>
            {DIMENSIONS.map(name => <td key={name}><DimCell short item={service.dimensions.find(d => d.dimension === name)} /></td>)}
            <td className={`text-right tabular-nums ${service.tasks.WAITING_POLICY ? "font-medium text-warn" : "text-faint"}`}>{service.tasks.WAITING_POLICY ?? 0}</td>
          </RowLink>)}</tbody>
        </table></div>}
    </Section>
    {production && <Dialog open={adding} onClose={() => setAdding(false)} title="Add a service" wide>
      <AddService watched={list} onAdded={id => { void services.refresh(); router.push(`${base}/services/${id}`); }} />
    </Dialog>}
  </>;
}

type Candidate = { url: string; text: string; kind: string; score: number; status: string; dimensions: Record<string, "RESOLVED" | "AMBIGUOUS">; reasons: string[] };
type AddResult = { id?: string; status: string; name: string; policy_url?: string;
  discovery: { site: string; name: string; pages_read: number; confident: boolean; chosen: Candidate | null; candidates: Candidate[] } | null };

const TOPIC_SHORT: Record<string, string> = { training: "training", retention: "retention", sharing: "sharing", human_review: "human access" };

function AddService({ watched, onAdded }: { watched: Provider[]; onAdded: (id: string) => void }) {
  const { workspace } = useWorkspace();
  const [address, setAddress] = useState("");
  const [name, setName] = useState("");
  const [working, setWorking] = useState("");
  const [result, setResult] = useState<AddResult>();
  const action = useAction();
  const watchedUrls = new Set(watched.map(item => item.policy_url));

  async function add(body: { address: string; name?: string; exact?: boolean }, label: string) {
    setWorking(label); setResult(undefined);
    const added = await action.run(() => api<AddResult>(workspace, "providers", { body }));
    setWorking("");
    if (!added) return;
    if (added.status === "NEEDS_CHOICE" || !added.id) { setResult(added); return; }
    if (added.status !== "OK") { setResult(added); return; }
    onAdded(added.id);
  }

  return <div className="space-y-5 text-[13px]">
    <form onSubmit={event => { event.preventDefault(); void add({ address: address.trim(), name: name.trim() || undefined }, `Looking through ${address.trim()} for its data terms…`); }}>
      <p className="mb-3 text-muted">Enter the provider&apos;s website. Privora looks through it for the document that governs your content (data processing, API or AI terms) and tracks it only if it&apos;s sure. Otherwise it shows what it found and you choose.</p>
      <div className="grid gap-2 sm:grid-cols-[1fr_180px_auto]">
        <div><label className="label" htmlFor="address">Website or terms page</label><input id="address" className="input" value={address} onChange={e => setAddress(e.target.value)} placeholder="openai.com" required /></div>
        <div><label className="label" htmlFor="name">Name (optional)</label><input id="name" className="input" value={name} onChange={e => setName(e.target.value)} placeholder="From the website" /></div>
        <div className="flex items-end"><button className="btn btn-primary" disabled={Boolean(working) || address.trim().length < 3}>Find terms</button></div>
      </div>
    </form>
    {working && <p className="text-muted" role="status">{working}</p>}
    <ErrorText message={action.error} />
    {result && result.status !== "NEEDS_CHOICE" && result.status !== "OK" && <p className="text-bad">Added {result.name}, but its terms couldn&apos;t be read: {fetchProblem(result.status)}.</p>}
    {result?.status === "NEEDS_CHOICE" && result.discovery && <div>
      <h3 className="mb-1 text-sm">Which page governs your content?</h3>
      <p className="mb-2 text-muted">Privora read {result.discovery.pages_read} pages on {result.discovery.site} and isn&apos;t sure. Nothing is tracked until you pick.</p>
      {result.discovery.candidates.length === 0 ? <p className="text-muted">No terms page found. Paste the exact address above instead.</p>
        : <ul className="divide-y divide-line rounded-md border border-line">{result.discovery.candidates.slice(0, 8).map(item => <li key={item.url} className="flex items-start justify-between gap-3 p-2.5">
          <div className="min-w-0"><div className="font-medium">{item.text || item.kind}</div><div className="truncate text-xs text-faint">{item.url}</div>
            <div className="text-xs text-muted">{Object.keys(item.dimensions).length ? `Mentions ${Object.keys(item.dimensions).map(k => TOPIC_SHORT[k]).join(", ")}` : "Says nothing about training, retention, sharing or human access"}</div></div>
          <button type="button" className="btn btn-sm shrink-0" disabled={Boolean(working)} onClick={() => void add({ address: item.url, name: name.trim() || result.name, exact: true }, `Reading ${item.url}…`)}>Track this page</button>
        </li>)}</ul>}
    </div>}
    <div>
      <h3 className="mb-1 text-sm">Or pick a checked page</h3>
      <p className="mb-2 text-muted">Business, API and AI-data terms whose readings were checked by hand against their text.</p>
      <ul className="grid gap-1.5 sm:grid-cols-2">{SUGGESTIONS.map(item => {
        const already = watchedUrls.has(item.url);
        return <li key={item.url}><button type="button" disabled={already || Boolean(working)} className="flex w-full items-start justify-between gap-2 rounded-md border border-line p-2 text-left hover:bg-hover disabled:opacity-50"
          onClick={() => void add({ address: item.url, name: item.name, exact: true }, `Reading ${item.name}'s terms…`)}>
          <span><span className="block font-medium">{item.name}</span><span className="text-xs text-faint">{item.kind}</span></span>
          <span className="text-xs text-muted">{already ? "Watching" : "Add"}</span>
        </button></li>;
      })}</ul>
    </div>
  </div>;
}

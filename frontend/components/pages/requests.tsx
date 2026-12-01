"use client";

import { Download } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { apiPage, type Task } from "@/lib/api";
import { plural } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { useWorkspace } from "@/lib/workspace";
import { RequestTable } from "../bits";
import { Loading, PageHeader } from "../ui";

const PAGE = 50;
const STATUSES = [
  ["", "Any result"], ["DELIVERED", "Delivered"], ["WAITING_POLICY", "Held"], ["BLOCKED", "Blocked"], ["QUEUED,RUNNING", "Queued or sending"],
  ["CANCELLED", "Cancelled"], ["EXPIRED", "Expired"], ["FAILED,INTERRUPTED", "Failed or interrupted"],
] as const;

export function RequestsPage() {
  const { workspace, base, overview } = useWorkspace();
  const params = useSearchParams();
  const router = useRouter();
  const [hovering, setHovering] = useState(false);
  const filters = { status: params.get("status") ?? "", provider: params.get("service") ?? "", actor: params.get("employee") ?? "",
    classification: params.get("classification") ?? "", change: params.get("change") ?? "" };
  const page = Math.max(0, Number(params.get("page") ?? 0) || 0);
  const query = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE) });
  Object.entries(filters).forEach(([key, value]) => { if (value) query.set(key, value); });
  const key = `${workspace}?${query}`;
  // Only the first page updates live, and never while the pointer is over the table.
  const live = page === 0 && !hovering;
  const result = usePoll(signal => apiPage<Task>(workspace, `tasks?${query}`, signal), 3000, key);
  const frozen = useFrozen(result.data, key, live);

  function set(name: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value); else next.delete(name);
    if (name !== "page") next.delete("page");
    router.replace(`${base}/requests${next.size ? `?${next}` : ""}`);
  }

  const total = frozen?.total ?? 0;
  const filtered = Object.values(filters).some(Boolean);

  return <>
    <PageHeader title="Requests"
      description="Every document an agent asked Privora to send, what Privora decided, and why. Delivered means the receiving service confirmed it with its own receipt."
      actions={<>
        <a className="btn" href={`/api/ws/${workspace}/audit/export?format=csv`} download><Download size={14} />CSV</a>
        <a className="btn" href={`/api/ws/${workspace}/audit/export?format=json`} download title="Includes every event and decision trace"><Download size={14} />JSON with traces</a>
      </>} />

    <div className="mb-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
      <select className="select" aria-label="Result" value={filters.status} onChange={e => set("status", e.target.value)}>
        {STATUSES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <select className="select" aria-label="Service" value={filters.provider} onChange={e => set("service", e.target.value)}>
        <option value="">Any service</option>
        {overview?.providers.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <select className="select" aria-label="Sent by" value={filters.actor} onChange={e => set("employee", e.target.value)}>
        <option value="">Anyone</option>
        {overview?.actors.map(a => <option key={a.id} value={a.id}>{a.name} ({a.department})</option>)}
      </select>
      <select className="select" aria-label="Classification" value={filters.classification} onChange={e => set("classification", e.target.value)}>
        <option value="">Any document</option><option value="CONFIDENTIAL">Confidential</option><option value="PUBLIC">Public</option>
      </select>
    </div>
    {(filters.change || filtered) && <p className="mb-3 text-[13px] text-muted">
      {filters.change && <>Showing requests held by policy change #{filters.change}. </>}
      <button type="button" className="link" onClick={() => router.replace(`${base}/requests`)}>Clear filters</button>
    </p>}

    <section className="card overflow-hidden" onMouseEnter={() => setHovering(true)} onMouseLeave={() => setHovering(false)}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5 text-[13px] text-muted">
        <span>{frozen ? plural(total, "request") : "…"}{frozen && total > 0 && <> · showing {page * PAGE + 1}–{Math.min(total, (page + 1) * PAGE)}</>}</span>
        <span>{page > 0 ? "Paused on older pages" : hovering ? "Paused while your pointer is here" : "Updating live"}</span>
      </div>
      {!frozen ? <Loading /> : <RequestTable tasks={frozen.items} empty={filtered ? "No requests match these filters." : "No requests yet."} />}
      {frozen && total > PAGE && <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
        <button type="button" className="btn btn-sm" disabled={page === 0} onClick={() => set("page", String(page - 1))}>← Newer</button>
        <span className="text-xs text-muted">Page {page + 1} of {Math.ceil(total / PAGE)}</span>
        <button type="button" className="btn btn-sm" disabled={(page + 1) * PAGE >= total} onClick={() => set("page", String(page + 1))}>Older →</button>
      </div>}
    </section>
  </>;
}

/** Keep showing the last result for the same filters while frozen, so rows never move under the pointer.
 *  New filters or a new page always show at once. */
function useFrozen<T>(value: T | undefined, key: string, live: boolean) {
  const [shown, setShown] = useState<{ key: string; value?: T }>({ key, value });
  if (value !== undefined && value !== shown.value && (live || shown.key !== key || shown.value === undefined)) setShown({ key, value });
  return shown.key === key ? shown.value : undefined;
}

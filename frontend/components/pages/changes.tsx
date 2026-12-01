"use client";

import { useState } from "react";
import { api, type ChangeBrief } from "@/lib/api";
import { changeHeadline } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { isOpen, verdict } from "@/lib/state";
import { useWorkspace } from "@/lib/workspace";
import { Badge, Empty, Loading, PageHeader, RowLink, Section, When } from "../ui";

type Filter = "open" | "changes" | "all";

export function ChangesPage() {
  const { workspace, base } = useWorkspace();
  const changes = usePoll(signal => api<ChangeBrief[]>(workspace, "changes?limit=200", { signal }), 4000, workspace);
  const [chosen, setChosen] = useState<Filter>();
  const list = changes.data ?? [];
  const open = list.filter(isOpen);
  // Open on what needs action when there is any, so the sidebar count always leads somewhere.
  const filter: Filter = chosen ?? (open.length ? "open" : "changes");
  const setFilter = setChosen;
  const shown = filter === "open" ? open : filter === "changes" ? list.filter(c => c.previous_version !== null) : list;

  return <>
    <PageHeader title="Policy changes"
      description="Every time a service publishes different terms, Privora records a new version, works out what changed for your data, and decides whether confidential work may continue." />
    <div className="mb-3 flex flex-wrap gap-1" role="tablist" aria-label="Filter">
      {([["open", `Needs action (${open.length})`], ["changes", "All changes"], ["all", "Including first readings"]] as const).map(([id, label]) =>
        <button key={id} type="button" role="tab" aria-selected={filter === id} onClick={() => setFilter(id)}
          className={`btn btn-sm ${filter === id ? "bg-hover font-semibold" : ""}`}>{label}</button>)}
    </div>
    <Section title={filter === "open" ? "Changes that need action" : "Changes"} flush>
      {!changes.data ? <Loading /> : shown.length === 0 ? <Empty>{filter === "open" ? "Nothing needs action. Every service's current terms meet your rule or were approved." : "No changes recorded yet."}</Empty>
        : <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Observed</th><th>Service</th><th>Version</th><th>What changed</th><th>Result</th><th className="text-right">Held now</th><th>State</th></tr></thead>
          <tbody>{shown.map(change => {
            const v = verdict(change);
            return <RowLink key={change.id} href={`${base}/changes/${change.id}`}>
              <td className="text-muted"><When at={change.observed_at} /></td>
              <td className="font-medium">{change.service}</td>
              <td className="whitespace-nowrap text-muted">{change.previous_version !== null ? `v${change.previous_version} → v${change.version}` : `v${change.version}`}</td>
              <td className="max-w-[360px]">{changeHeadline(change)}</td>
              <td><Badge tone={v.tone}>{v.label}</Badge></td>
              <td className={`text-right tabular-nums ${change.held ? "font-medium text-warn" : "text-faint"}`}>{change.held}</td>
              <td>{isOpen(change) ? <Badge tone="warn">Open</Badge> : change.is_current ? <span className="text-muted">Current</span> : <span className="text-faint">Superseded</span>}</td>
            </RowLink>;
          })}</tbody>
        </table></div>}
    </Section>
  </>;
}

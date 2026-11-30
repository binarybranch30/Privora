"use client";

import { Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Overview } from "@/lib/api";
import { ago, valueText } from "@/lib/format";
import { href, useNow } from "@/lib/hooks";
import { AddProvider, fetchProblem } from "./add-provider";
import { Pill } from "./ui";

const DIMS = ["training", "retention", "sharing", "human_review"] as const;
const HEAD = { training: "AI training", retention: "Retention", sharing: "Sharing", human_review: "Human access" };

/** Production overview: what every monitored provider's published terms say, against the rule. */
export function PolicyBoard({ workspace, overview, refresh }: { workspace: string; overview: Overview; refresh: () => void }) {
  const now = useNow();
  const [adding, setAdding] = useState(false);
  const closeAdd = useCallback(() => setAdding(false), []);
  const drawer = adding && <AddProvider workspace={workspace} providers={overview.providers} close={closeAdd} added={() => refresh()} />;
  // Briefly highlight a row when Privora reads a new version of that provider's terms.
  const seen = useRef<Record<string, number | null>>({});
  const [fresh, setFresh] = useState<Record<string, number>>({});
  useEffect(() => {
    const changed: string[] = [];
    for (const provider of overview.providers) {
      const before = seen.current[provider.id];
      if (before !== undefined && before !== provider.current_version) changed.push(provider.id);
      seen.current[provider.id] = provider.current_version;
    }
    if (!changed.length) return;
    const stamp = Date.now();
    const show = window.setTimeout(() => setFresh(map => ({ ...map, ...Object.fromEntries(changed.map(id => [id, stamp])) })), 0);
    const hide = window.setTimeout(() => setFresh(map => Object.fromEntries(Object.entries(map).filter(([, value]) => value !== stamp))), 2600);
    return () => { window.clearTimeout(show); window.clearTimeout(hide); };
  }, [overview.providers]);

  const providers = overview.providers;
  const pending = providers.filter(p => p.status !== "APPROVED").length;
  if (!providers.length) {
    return <><section className="stage" aria-label="Monitored policies">
      <div className="empty" style={{ padding: "64px 24px", display: "grid", justifyItems: "center", gap: 14 }}>
        <strong style={{ fontSize: 18 }}>No provider terms are watched yet</strong>
        <span style={{ maxWidth: 520, lineHeight: 1.6 }}>Add the services your AI agents send work to. Privora reads each one’s published terms
          from its own website, shows what they say about training, retention, sharing and human access, and checks them again every 15 minutes.</span>
        <button className="btn primary big" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" />Add a website</button>
      </div>
    </section>{drawer}</>;
  }
  return <><section className="stage" aria-label="Monitored policies">
    <div className="stage-head" style={{ paddingBottom: 6 }}>
      <div className="legend">
        <span><b className="num">{providers.length}</b>published policies watched</span>
        <span><i style={{ background: "var(--hold)" }} /><b className="num">{pending}</b>waiting for review</span>
        <span><i style={{ background: "var(--allow)" }} /><b className="num">{providers.length - pending}</b>approved</span>
      </div>
      <span style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
        <span className="faint hide-sm" style={{ fontSize: 13 }}>Read every {Math.round(overview.workspace.check_seconds / 60)} minutes from each provider’s own website</span>
        <button className="btn" onClick={() => setAdding(true)}><Plus size={15} aria-hidden="true" />Add a website</button>
      </span>
    </div>
    <div style={{ overflowX: "auto", padding: "8px 10px 14px" }}>
      <table className="table board">
        <thead><tr><th>Provider</th>{DIMS.map(dim => <th key={dim}>{HEAD[dim]}</th>)}<th>Status</th><th className="hide-sm">Read</th></tr></thead>
        <tbody>{providers.map(provider => {
          const dims = Object.fromEntries(provider.dimensions.map(item => [item.dimension, item]));
          return <tr key={provider.id} className={fresh[provider.id] ? "enter" : undefined}
            onClick={() => { window.location.hash = href(workspace, "services", provider.id); }}>
            <td><span style={{ display: "grid" }}><strong style={{ fontWeight: 600 }}>{provider.name}</strong>
              <span className="faint" style={{ fontSize: 12 }}>{provider.category} · v{provider.current_version ?? "–"}</span></span></td>
            {DIMS.map(dim => {
              const item = dims[dim];
              const check = item?.check;
              return <td key={dim}><span className="cell">
                <i className={check === "PASS" ? "allow" : check === "FAIL" ? "block" : "hold"} aria-hidden="true" />
                {!item ? "—" : item.status === "MISSING" ? "not stated" : item.status === "AMBIGUOUS" || item.value === null ? "unclear" : valueText(dim, item.value)}
              </span></td>;
            })}
            <td>{provider.fetch_status !== "OK" && provider.fetch_status !== "PENDING"
              ? <span title={`Privora couldn’t read this page: ${fetchProblem(provider.fetch_status)}`}><Pill status="FAIL" label="Can’t read" /></span> : <Pill status={provider.status} label={provider.status === "APPROVED" ? "Approved" : provider.current_version ? "Needs review" : "Reading…"} />}</td>
            <td className="hide-sm faint num">{ago(provider.last_checked, now)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </section>{drawer}</>;
}

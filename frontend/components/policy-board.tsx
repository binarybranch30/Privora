"use client";

import { useEffect, useRef, useState } from "react";
import type { Overview } from "@/lib/api";
import { ago, valueText } from "@/lib/format";
import { href, useNow } from "@/lib/hooks";
import { Pill } from "./ui";

const DIMS = ["training", "retention", "sharing", "human_review"] as const;
const HEAD = { training: "AI training", retention: "Retention", sharing: "Sharing", human_review: "Human access" };

/** Production overview: what every monitored provider's published terms say, against the rule. */
export function PolicyBoard({ workspace, overview }: { workspace: string; overview: Overview }) {
  const now = useNow();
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
  return <section className="stage" aria-label="Monitored policies">
    <div className="stage-head" style={{ paddingBottom: 6 }}>
      <div className="legend">
        <span><b className="num">{providers.length}</b>published policies watched</span>
        <span><i style={{ background: "var(--hold)" }} /><b className="num">{pending}</b>waiting for review</span>
        <span><i style={{ background: "var(--allow)" }} /><b className="num">{providers.length - pending}</b>approved</span>
      </div>
      <span className="faint" style={{ fontSize: 13 }}>Read every {Math.round(overview.workspace.check_seconds / 60)} minutes from each provider’s own website</span>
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
                {!item ? "—" : item.status === "MISSING" ? "not stated" : item.value === null ? "unclear" : valueText(dim, item.value)}
              </span></td>;
            })}
            <td>{provider.fetch_status !== "OK" && provider.fetch_status !== "PENDING"
              ? <Pill status="FAIL" label="Can’t read" /> : <Pill status={provider.status} label={provider.status === "APPROVED" ? "Approved" : provider.current_version ? "Needs review" : "Reading…"} />}</td>
            <td className="hide-sm faint num">{ago(provider.last_checked, now)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </section>;
}

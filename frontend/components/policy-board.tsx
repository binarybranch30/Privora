"use client";

import { Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Overview } from "@/lib/api";
import { valueText } from "@/lib/format";
import { href } from "@/lib/hooks";
import { AddProvider, fetchProblem } from "./add-provider";
import { openable, Pill } from "./ui";

const DIMS = ["training", "retention", "sharing", "human_review"] as const;
const HEAD = { training: "AI training", retention: "Retention", sharing: "Sharing", human_review: "Human access" };

/** Production overview: what every monitored provider's published terms say, against the rule. */
export function PolicyBoard({ workspace, overview, refresh }: { workspace: string; overview: Overview; refresh: () => void }) {
  const [adding, setAdding] = useState(false);
  const closeAdd = useCallback(() => setAdding(false), []);
  const drawer = adding && <AddProvider workspace={workspace} providers={overview.providers} close={closeAdd} added={() => refresh()} />;
  // Flash a card when Privora reads a new version of that provider's terms.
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
      <div className="empty" style={{ padding: "72px 24px", display: "grid", justifyItems: "center", gap: 16 }}>
        <strong style={{ fontSize: 22, letterSpacing: "-.02em" }}>No provider terms are watched <span className="grad-text">yet</span></strong>
        <span style={{ maxWidth: 520, lineHeight: 1.6 }}>Add the services your AI agents send work to. Privora reads each one’s published terms
          from its own website, shows what they say about training, retention, sharing and human access, and checks them again every 15 minutes.</span>
        <button className="btn primary big glow" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" />Add a website</button>
      </div>
    </section>{drawer}</>;
  }
  return <><section className="stage" aria-label="Monitored policies">
    <div className="stage-head">
      <div className="legend">
        <span><b className="num">{providers.length}</b>published policies watched</span>
        <span><i style={{ background: "var(--hold)", color: "var(--hold)" }} /><b className="num">{pending}</b>waiting for review</span>
        <span><i style={{ background: "var(--allow)", color: "var(--allow)" }} /><b className="num">{providers.length - pending}</b>approved</span>
      </div>
      <span className="faint hide-sm" style={{ fontSize: 13 }}>Read every {Math.round(overview.workspace.check_seconds / 60)} minutes from each provider’s own website</span>
    </div>
    <div className="pboard">
      {providers.map((provider, index) => {
        const dims = Object.fromEntries(provider.dimensions.map(item => [item.dimension, item]));
        const unreadable = provider.fetch_status !== "OK" && provider.fetch_status !== "PENDING";
        return <div key={provider.id} style={{ animationDelay: `${Math.min(index, 12) * 50}ms` }}
          className={"pcard spot " + (provider.status === "APPROVED" ? "approved" : "waiting") + (fresh[provider.id] ? " fresh" : "")}
          {...openable(() => { window.location.hash = href(workspace, "services", provider.id); })} aria-label={`${provider.name}: open its terms`}>
          <div className="pcard-head">
            <span style={{ display: "grid", gap: 2, minWidth: 0 }}><strong>{provider.name}</strong>
              <span className="faint" style={{ fontSize: 12 }}>{provider.category} · terms v{provider.current_version ?? "–"}</span></span>
            {unreadable
              ? <span title={`Privora couldn’t read this page: ${fetchProblem(provider.fetch_status)}`}><Pill status="FAIL" label="Can’t read" /></span>
              : <Pill status={provider.status} label={provider.status === "APPROVED" ? "Approved" : provider.current_version ? "Needs review" : "Reading…"} />}
          </div>
          <div className="topics">{DIMS.map(dim => {
            const item = dims[dim];
            const check = item?.check;
            return <div className="topic" key={dim}><span>{HEAD[dim]}</span>
              <span className="meter"><i className={check === "PASS" ? "allow" : check === "FAIL" ? "block" : "hold"} aria-hidden="true" />
                <em>{!item ? "—" : item.status === "MISSING" ? "not stated" : item.status === "AMBIGUOUS" || item.value === null ? "unclear" : valueText(dim, item.value)}</em></span>
            </div>;
          })}</div>
        </div>;
      })}
      <button className="pcard pcard-add" onClick={() => setAdding(true)} style={{ animationDelay: `${Math.min(providers.length, 12) * 50}ms` }}>
        <Plus size={26} aria-hidden="true" /><strong>Add a website</strong>
        <span className="faint" style={{ fontSize: 12 }}>Privora finds its data terms</span>
      </button>
    </div>
  </section>{drawer}</>;
}

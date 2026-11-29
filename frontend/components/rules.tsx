"use client";

import { api, type RuleVersion } from "@/lib/api";
import { valueText } from "@/lib/format";
import { usePoll } from "@/lib/hooks";
import { Empty } from "./ui";

export function RulesView({ workspace }: { workspace: string }) {
  const { data, error } = usePoll(signal => api<RuleVersion[]>(workspace, "rules", { signal }), 30000, workspace);
  const current = data?.find(rule => rule.current);
  return <div className="view">
    <header className="page-head"><div><h1>Rules</h1>
      <p>What your organization requires before confidential material may go to a service. Rules are versioned, so every past decision stays explainable.</p></div></header>
    {error && !data && <p className="message error">{error.message}</p>}
    {data && !current && <div className="panel"><Empty title="No rule configured" /></div>}
    {current && <div className="panel panel-pad" style={{ display: "grid", gap: 22, maxWidth: 820 }}>
      <div style={{ display: "grid", gap: 6 }}>
        <span className="faint" style={{ fontSize: 13 }}>{current.rule_id} · version {current.version}</span>
        <p style={{ fontSize: 17, lineHeight: 1.55 }}>{current.summary}</p>
      </div>
      <dl className="facts" style={{ fontSize: 15 }}>
        <dt>AI training</dt><dd>{current.requirements.CONFIDENTIAL.training.map(value => valueText("training", value)).join(" or ")}</dd>
        <dt>Retention</dt><dd>at most {current.requirements.CONFIDENTIAL.retention_max_days} days</dd>
        <dt>Sharing</dt><dd>{current.requirements.CONFIDENTIAL.sharing.map(value => valueText("sharing", value)).join(" or ")}</dd>
        <dt>Human access</dt><dd>{current.requirements.CONFIDENTIAL.human_review.map(value => valueText("human_review", value)).join(" or ")}</dd>
        <dt>Public content</dt><dd>{current.requirements.PUBLIC.allow ? "may go to any registered service" : "may not be sent"}</dd>
      </dl>
      <p className="faint" style={{ fontSize: 13 }}>Unclear or missing wording never counts as meeting the rule. A reviewer can approve a specific version after verifying an agreement the public terms don’t show.</p>
    </div>}
    {data && data.length > 1 && <section className="section"><header><h2>Earlier versions</h2></header>
      {data.filter(rule => !rule.current).map(rule => <p key={rule.version} className="muted">Version {rule.version} · {new Date(rule.created_at).toLocaleDateString()}</p>)}
    </section>}
  </div>;
}

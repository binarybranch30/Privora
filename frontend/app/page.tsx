"use client";

import { Building2, GitCompareArrows, Inbox, ListChecks, Scale, Waypoints } from "lucide-react";
import { useCallback, useState } from "react";
import { ActivityView } from "@/components/activity";
import { ChangesView } from "@/components/changes";
import { OverviewView } from "@/components/overview";
import { ReviewView } from "@/components/review";
import { RulesView } from "@/components/rules";
import { ServicesView } from "@/components/services";
import { TaskDrawer } from "@/components/task-drawer";
import { api, ApiError, LOCAL_SESSION, openLocalSession, WORKSPACES, type Overview } from "@/lib/api";
import { href, usePoll, useRoute } from "@/lib/hooks";

const NAV = [
  { id: "overview", label: "Overview", icon: Waypoints },
  { id: "services", label: "Services", icon: Building2 },
  { id: "changes", label: "Policy changes", icon: GitCompareArrows },
  { id: "review", label: "Review queue", icon: Inbox },
  { id: "activity", label: "Activity", icon: ListChecks },
  { id: "rules", label: "Rules", icon: Scale },
];

function Mark() {
  // The gate: two posts and a request passing between them.
  return <svg className="brand-mark" viewBox="0 0 26 26" aria-hidden="true">
    <rect x="7" y="3" width="2.4" height="20" rx="1.2" fill="var(--brand)" />
    <rect x="16.6" y="3" width="2.4" height="20" rx="1.2" fill="var(--brand)" opacity=".55" />
    <circle cx="13" cy="13" r="2.6" fill="var(--allow)" />
  </svg>;
}

export default function App() {
  const route = useRoute(WORKSPACES[0]?.id ?? "sandbox");
  const workspace = route.workspace;
  const [opened, setOpened] = useState<{ workspace: string; id: string }>();
  const overview = usePoll(async signal => {
    try {
      return await api<Overview>(workspace, "overview", { signal });
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401 && LOCAL_SESSION && await openLocalSession(workspace)) {
        return await api<Overview>(workspace, "overview", { signal });
      }
      throw failure;
    }
  }, 2000, workspace);

  const auth = overview.data ? "ok" : overview.error instanceof ApiError && overview.error.status === 401 ? "needed" : "unknown";
  const task = opened?.workspace === workspace ? opened.id : undefined;
  const openTask = useCallback((id: string) => setOpened({ workspace, id }), [workspace]);
  const closeTask = useCallback(() => setOpened(undefined), []);
  const label = WORKSPACES.find(item => item.id === workspace)?.label ?? workspace;
  const waiting = overview.data?.waiting ?? 0;

  return <div className="shell">
    <aside className="rail">
      <div className="brand"><Mark />Privora</div>
      <div className="switcher">
        <label htmlFor="workspace">Workspace</label>
        <select id="workspace" value={workspace} onChange={event => { window.location.hash = href(event.target.value, route.view); }}>
          {WORKSPACES.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </div>
      <nav className="nav" aria-label="Sections">
        {NAV.map(item => {
          const Icon = item.icon;
          return <a key={item.id} href={href(workspace, item.id)} aria-current={route.view === item.id ? "page" : undefined}>
            <Icon size={17} aria-hidden="true" /><span className="label">{item.label}</span>
            {item.id === "review" && waiting > 0 && <span className="badge num" aria-label={`${waiting} held`}>{waiting}</span>}
          </a>;
        })}
      </nav>
      <div className="rail-foot">
        <span><span className={"live-dot" + (overview.data && !overview.error ? "" : " off")} />{overview.data && !overview.error ? "Gateway connected" : "Not connected"}</span>
        <span>{overview.data?.workspace.environment === "sandbox" ? "Fictional organization and services" : label}</span>
      </div>
    </aside>

    <main className="main" id="main">
      {auth === "needed" ? <SignIn workspace={workspace} label={label} done={() => void overview.refresh()} />
        : !overview.data ? <div className="view" style={{ paddingTop: "10vh" }}>
          {overview.error ? <div className="message error" role="alert" style={{ maxWidth: 560 }}>
            <strong>{label} isn&apos;t reachable.</strong> {overview.error.message} Start this workspace&apos;s service and this page reconnects on its own.</div>
            : <p className="faint">Connecting to {label}…</p>}
        </div>
        : <View view={route.view} id={route.id} workspace={workspace} overview={overview.data} refresh={() => void overview.refresh()} openTask={openTask} />}
    </main>
    {task && <TaskDrawer workspace={workspace} taskId={task} close={closeTask} />}
  </div>;
}

function View({ view, id, workspace, overview, refresh, openTask }: {
  view: string; id?: string; workspace: string; overview: Overview; refresh: () => void; openTask: (id: string) => void;
}) {
  switch (view) {
    case "services": return <ServicesView key={workspace} workspace={workspace} selected={id} />;
    case "changes": return <ChangesView key={workspace} workspace={workspace} selected={id} openTask={openTask} />;
    case "review": return <ReviewView workspace={workspace} openTask={openTask} />;
    case "activity": return <ActivityView workspace={workspace} openTask={openTask} />;
    case "rules": return <RulesView workspace={workspace} />;
    default: return <OverviewView workspace={workspace} overview={overview} refresh={refresh} openTask={openTask} />;
  }
}

function SignIn({ workspace, label, done }: { workspace: string; label: string; done: () => void }) {
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(workspace, "session", { body: { secret } });
      setSecret("");
      done();
    } catch (failure) { setError((failure as Error).message); } finally { setBusy(false); }
  }
  return <form className="signin view" onSubmit={event => void submit(event)}>
    <h1>Sign in to {label}</h1>
    <p className="muted">Each workspace has its own administrator credential, so signing in here gives no access to any other workspace.</p>
    <input className="input" type="password" autoComplete="current-password" placeholder="Administrator secret" value={secret} onChange={event => setSecret(event.target.value)} required />
    {error && <p className="message error" role="alert">{error}</p>}
    <button className="btn primary big" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
  </form>;
}

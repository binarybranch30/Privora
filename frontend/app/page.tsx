"use client";

import { Activity, Building2, CalendarClock, ChevronRight, GitCompareArrows, HeartPulse, Inbox, ListChecks, Moon, Plug, Route, Scale, Search, ShieldCheck, Sun, Waypoints } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ActivityView } from "@/components/activity";
import { AutopilotView } from "@/components/autopilot";
import { ChangesView } from "@/components/changes";
import { CommandPalette } from "@/components/command";
import { FallbacksView } from "@/components/fallbacks";
import { IntegrationsView } from "@/components/integrations";
import { MonitorView } from "@/components/monitor";
import { ObservabilityView } from "@/components/observability";
import { OverviewView } from "@/components/overview";
import { ReviewView } from "@/components/review";
import { RulesView } from "@/components/rules";
import { ServicesView } from "@/components/services";
import { TaskDrawer } from "@/components/task-drawer";
import { TransitionsView } from "@/components/transitions";
import { TypeText, TypingHint } from "@/components/type-text";
import { ChangeBanner, Toaster } from "@/components/toasts";
import { VoicePanel } from "@/components/voice";
import { api, ApiError, LOCAL_SESSION, openLocalSession, WORKSPACES, type Continuity, type Overview } from "@/lib/api";
import { href, usePoll, useRoute } from "@/lib/hooks";
import { setCalm, useCalm } from "@/lib/motion";
import { setTheme, useTheme } from "@/lib/theme";

const NAV = [
  { id: "overview", label: "Overview", icon: Waypoints },
  { id: "services", label: "Services", icon: Building2 },
  { id: "changes", label: "Policy changes", icon: GitCompareArrows },
  { id: "transitions", label: "Upcoming changes", icon: CalendarClock },
  { id: "fallbacks", label: "Fallbacks", icon: Route },
  { id: "autopilot", label: "Privacy Autopilot", icon: ShieldCheck },
  { id: "review", label: "Review queue", icon: Inbox },
  { id: "activity", label: "Activity", icon: ListChecks },
  { id: "rules", label: "Rules", icon: Scale },
  { id: "monitor", label: "Monitor health", icon: HeartPulse },
  { id: "observability", label: "Observability", icon: Activity },
  { id: "integrations", label: "Integrations", icon: Plug },
];
const ORDER = NAV.map(item => item.id);
const HINTS = ["Jump to a service, section or action", "Try “FinanceParse”", "Try “review queue”", "Try “dark theme”", "Try “export the audit”"];

function Mark() {
  // The gate: two posts and a request passing between them.
  return <svg className="brand-mark" viewBox="0 0 26 26" aria-hidden="true">
    <defs><linearGradient id="markGrad" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stopColor="var(--brand)" /><stop offset="1" stopColor="var(--brand-2)" /></linearGradient></defs>
    <rect x="6.5" y="3" width="2.6" height="20" rx="1.3" fill="url(#markGrad)" />
    <rect x="16.9" y="3" width="2.6" height="20" rx="1.3" fill="url(#markGrad)" opacity=".6" />
    <circle className="core" cx="13" cy="13" r="2.7" fill="var(--allow)" />
  </svg>;
}

/** Slow aurora, grid and grain behind everything; floods amber when a change holds work. */
function Ambient() {
  const alarm = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onAlarm = () => {
      const node = alarm.current;
      if (!node) return;
      node.classList.remove("on");
      void node.offsetWidth;
      node.classList.add("on");
    };
    window.addEventListener("privora:alarm", onAlarm);
    return () => window.removeEventListener("privora:alarm", onAlarm);
  }, []);
  return <div className="ambient" aria-hidden="true">
    <div className="blob b1" /><div className="blob b2" /><div className="blob b3" />
    <div className="sheen" /><div className="grid" /><div ref={alarm} className="alarm" /><div className="veil" /><div className="grain" />
  </div>;
}

/** A soft light follows the pointer over any `.spot` card. */
function useSpotlight() {
  useEffect(() => {
    let frame = 0;
    let last: PointerEvent | null = null;
    const paint = () => {
      frame = 0;
      const target = (last?.target as Element | null)?.closest?.(".spot") as HTMLElement | null;
      if (!target || !last) return;
      const box = target.getBoundingClientRect();
      target.style.setProperty("--mx", `${last.clientX - box.left}px`);
      target.style.setProperty("--my", `${last.clientY - box.top}px`);
    };
    const onMove = (event: PointerEvent) => { last = event; if (!frame) frame = requestAnimationFrame(paint); };
    document.addEventListener("pointermove", onMove, { passive: true });
    return () => { document.removeEventListener("pointermove", onMove); cancelAnimationFrame(frame); };
  }, []);
}

export default function App() {
  const route = useRoute(WORKSPACES[0]?.id ?? "sandbox", ORDER);
  const theme = useTheme();
  const workspace = route.workspace;
  const calm = useCalm();
  const [opened, setOpened] = useState<{ workspace: string; id: string }>();
  const [palette, setPalette] = useState(false);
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
  useSpotlight();

  // ⌘K / Ctrl+K anywhere opens the command menu.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setPalette(open => !open); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The active-section glow slides to whichever link is current.
  const navRef = useRef<HTMLElement>(null);
  const glow = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const link = navRef.current?.querySelector<HTMLElement>("a[aria-current='page']");
    if (!glow.current) return;
    if (!link) { glow.current.style.opacity = "0"; return; }
    glow.current.style.opacity = "1";
    glow.current.style.transform = `translateY(${link.offsetTop}px)`;
    glow.current.style.height = `${link.offsetHeight}px`;
  }, [route.view, workspace, overview.data]);

  const auth = overview.data ? "ok" : overview.error instanceof ApiError && overview.error.status === 401 ? "needed" : "unknown";
  const task = opened?.workspace === workspace ? opened.id : undefined;
  const openTask = useCallback((id: string) => setOpened({ workspace, id }), [workspace]);
  const closeTask = useCallback(() => setOpened(undefined), []);
  const closePalette = useCallback(() => setPalette(false), []);
  const label = WORKSPACES.find(item => item.id === workspace)?.label ?? workspace;
  const waiting = overview.data?.waiting ?? 0;
  const connected = Boolean(overview.data && !overview.error);
  const section = NAV.find(item => item.id === route.view) ?? NAV[0];

  return <div className="shell">
    <a className="skip-link" href="#main" onClick={event => {
      // Hash routes own location.hash, so move focus without navigating.
      event.preventDefault();
      document.getElementById("main")?.focus();
    }}>Skip to content</a>
    <Ambient />
    <aside className="rail">
      <div className="brand"><Mark /><span className="word">Privora</span></div>
      <div className="switcher">
        <label htmlFor="workspace">Workspace</label>
        <select id="workspace" value={workspace} onChange={event => { window.location.hash = href(event.target.value, route.view); }}>
          {WORKSPACES.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </div>
      <nav className="nav" aria-label="Sections" ref={navRef}>
        <span ref={glow} className="nav-glow" aria-hidden="true" style={{ top: 0, opacity: 0 }} />
        {NAV.map(item => {
          const Icon = item.icon;
          return <a key={item.id} href={href(workspace, item.id)} aria-current={section.id === item.id ? "page" : undefined}>
            <Icon size={17} aria-hidden="true" /><span className="label">{item.label}</span>
            {item.id === "review" && waiting > 0 && <span className="badge num" aria-label={`${waiting} held`}>{waiting}</span>}
          </a>;
        })}
      </nav>
      <div className="rail-foot">
        <span className="status"><span className={"live-dot" + (connected ? waiting ? " hold" : "" : " off")} />
          {connected ? waiting ? `Gateway live · ${waiting} held` : "Gateway live" : "Not connected"}</span>
        <span>{overview.data?.workspace.environment === "sandbox" ? "Fictional organization and services" : label}</span>
        <button className="motion-toggle" onClick={() => setCalm(!calm)} aria-pressed={!calm}>
          <span className={"switch" + (calm ? "" : " on")} aria-hidden="true" />Full motion</button>
      </div>
    </aside>

    <main className="main" id="main" tabIndex={-1}>
      <div className="topbar">
        <div className="crumbs"><span>{label}</span><ChevronRight size={14} aria-hidden="true" /><b><TypeText key={workspace + section.id} text={section.label} speed={55} /></b></div>
        <div className="topbar-actions">
          {auth === "ok" && <HoursChip key={workspace + ":hours"} workspace={workspace} />}
          {auth === "ok" && <VoicePanel key={workspace} workspace={workspace} />}
          <button className="icon-btn theme-toggle" aria-label={theme === "dark" ? "Switch to the light theme" : "Switch to the dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme"}
            onClick={event => setTheme(theme === "dark" ? "light" : "dark", { x: event.clientX, y: event.clientY })}>
            <Sun size={17} className="sun" aria-hidden="true" /><Moon size={17} className="moon" aria-hidden="true" />
          </button>
          <button className="search-trigger" onClick={() => setPalette(true)} aria-label="Open the command menu">
            <Search size={15} aria-hidden="true" /><span className="label"><TypingHint hints={HINTS} /></span><span className="kbd">⌘K</span>
          </button>
        </div>
      </div>
      <div className="view-host">
      {auth === "needed" ? <SignIn workspace={workspace} label={label} done={() => void overview.refresh()} />
        : !overview.data ? <div className="view" style={{ paddingTop: "10vh" }}>
          {overview.error ? <div className="message error" role="alert" style={{ maxWidth: 560 }}>
            <strong>{label} isn&apos;t reachable.</strong> {overview.error.message} Start this workspace&apos;s service and this page reconnects on its own.</div>
            : <p className="faint" style={{ display: "flex", gap: 10, alignItems: "center" }}><span className="pulse-dot" />Connecting to {label}…</p>}
        </div>
        : <View key={workspace + route.view} view={route.view} id={route.id} workspace={workspace} overview={overview.data} refresh={() => void overview.refresh()} openTask={openTask} />}
      </div>
    </main>
    {overview.data && <>
      <Toaster workspace={workspace} overview={overview.data} openTask={openTask} />
      <ChangeBanner workspace={workspace} overview={overview.data} />
    </>}
    {task && <TaskDrawer workspace={workspace} taskId={task} close={closeTask} />}
    {palette && <CommandPalette workspace={workspace} overview={overview.data} nav={NAV} calm={calm} theme={theme} close={closePalette} />}
  </div>;
}

/** "Mon 09:00" in the workspace's own time zone. */
function opening(value: string, timeZone: string) {
  const date = new Date(value);
  try {
    return new Intl.DateTimeFormat([], { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).format(date);
  } catch {
    return date.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  }
}

/** Whether the office is open, so a reader knows if held work is being kept overnight. Hidden without business hours. */
function HoursChip({ workspace }: { workspace: string }) {
  const { data } = usePoll(signal => api<Continuity>(workspace, "continuity", { signal }), 60_000, workspace);
  const hours = data?.business_hours;
  if (!data || !hours || data.open_now === null) return null;
  const closes = hours.hours.split("-")[1]?.trim();
  const next = data.next_opening ? opening(data.next_opening, hours.timezone) : null;
  const [full, short] = data.open_now
    ? [`Office open${closes ? ` · closes ${closes}` : ""}`, closes ? `Open · until ${closes}` : "Open"]
    : [`Closed${next ? ` · held work kept until ${next}` : ""}`, next ? `Closed · until ${next}` : "Closed"];
  return <a className={"hours-chip" + (data.open_now ? " open" : "")} href={href(workspace, "transitions")}
    title={`Business hours ${hours.hours.replace("-", "–")}, ${hours.days} (${hours.timezone}). Opens Upcoming changes.`}>
    <i aria-hidden="true" /><span className="long">{full}</span><span className="short">{short}</span>
  </a>;
}

function View({ view, id, workspace, overview, refresh, openTask }: {
  view: string; id?: string; workspace: string; overview: Overview; refresh: () => void; openTask: (id: string) => void;
}) {
  switch (view) {
    case "services": return <ServicesView workspace={workspace} selected={id} />;
    case "changes": return <ChangesView workspace={workspace} selected={id} openTask={openTask} />;
    case "transitions": return <TransitionsView workspace={workspace} selected={id} />;
    case "fallbacks": return <FallbacksView workspace={workspace} />;
    case "review": return <ReviewView workspace={workspace} openTask={openTask} />;
    case "activity": return <ActivityView workspace={workspace} openTask={openTask} />;
    case "rules": return <RulesView workspace={workspace} />;
    case "autopilot": return <AutopilotView workspace={workspace} />;
    case "monitor": return <MonitorView workspace={workspace} checkSeconds={overview.workspace.check_seconds} />;
    case "observability": return <ObservabilityView workspace={workspace} />;
    case "integrations": return <IntegrationsView workspace={workspace} />;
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
    <h1>Sign in to <span className="grad-text">{label}</span></h1>
    <p className="muted">Each workspace has its own administrator credential, so signing in here gives no access to any other workspace.</p>
    <input className="input" type="password" autoComplete="current-password" placeholder="Administrator secret" value={secret} onChange={event => setSecret(event.target.value)} required />
    {error && <p className="message error" role="alert">{error}</p>}
    <button className="btn primary big" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
  </form>;
}

"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Activity, Bell, Bot, ChevronsUpDown, FileSearch, Inbox, LayoutGrid, Menu, Plug, Search, Settings } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, WORKSPACES } from "@/lib/api";
import { ago, reason } from "@/lib/format";
import { useNow } from "@/lib/hooks";
import { path, STATE_LABEL, useWorkspace } from "@/lib/workspace";

export const SECTIONS = [
  { id: "", label: "Overview", icon: LayoutGrid },
  { id: "integrations", label: "Integrations", icon: Plug },
  { id: "policies", label: "Policy Intelligence", icon: FileSearch },
  { id: "agents", label: "Agent Governance", icon: Bot },
  { id: "reviews", label: "Reviews", icon: Inbox },
  { id: "activity", label: "Activity & Audit", icon: Activity },
  { id: "settings", label: "Settings", icon: Settings },
] as const;

function Mark() {
  return <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
    <defs><linearGradient id="pm" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stopColor="#a993ff" /><stop offset="1" stopColor="#71d6f0" /></linearGradient></defs>
    <ellipse cx="13" cy="13" rx="11" ry="4.6" fill="none" stroke="url(#pm)" strokeWidth="1.3" transform="rotate(-24 13 13)" />
    <ellipse cx="13" cy="13" rx="11" ry="4.6" fill="none" stroke="url(#pm)" strokeWidth="1.3" strokeOpacity=".55" transform="rotate(36 13 13)" />
    <circle cx="13" cy="13" r="3" fill="#e9e3ff" />
  </svg>;
}

function sectionOf(pathname: string, workspace: string) {
  const rest = pathname.replace(`/${workspace}`, "").replace(/^\//, "");
  return rest.split("/")[0] ?? "";
}

export function Shell({ children }: { children: ReactNode }) {
  const { workspace, label, overview, error, auth, state } = useWorkspace();
  const pathname = usePathname();
  const current = sectionOf(pathname, workspace);
  const [menu, setMenu] = useState(false);
  const [wsOpen, setWsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const connected = Boolean(overview) && !error;
  const waiting = overview?.waiting ?? 0;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setPaletteOpen(open => !open); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return <div className="app">
    <div className="atmos" aria-hidden="true" />
    <aside className="rail" data-open={menu} aria-label="Main navigation">
      <div className="brand"><Mark /><span>Privora<small>MCP privacy firewall</small></span></div>
      <div className="ws-switch">
        <button type="button" onClick={() => setWsOpen(open => !open)} aria-expanded={wsOpen} aria-haspopup="menu">
          <span className={`ws-glyph ${overview?.workspace.environment === "sandbox" ? "sandbox" : ""}`}>{label[0]}</span>
          <span style={{ minWidth: 0, flex: 1 }}><span className="ellipsis" style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{label}</span>
            <span className="faint mono" style={{ fontSize: 10.5 }}>{overview?.workspace.environment === "sandbox" ? "fictional organisation" : "workspace"}</span></span>
          <ChevronsUpDown size={14} className="faint" />
        </button>
        <AnimatePresence>
          {wsOpen && <motion.div className="ws-menu glass" role="menu" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }}>
            {WORKSPACES.map(item => <Link key={item.id} href={path(item.id, current)} role="menuitem" aria-current={item.id === workspace} onClick={() => setWsOpen(false)}>
              <span className={`ws-glyph ${item.id === "sandbox" ? "sandbox" : ""}`}>{item.label[0]}</span>{item.label}
            </Link>)}
          </motion.div>}
        </AnimatePresence>
      </div>
      <nav className="nav" aria-label="Sections">
        <span className="nav-label">Workspace</span>
        {SECTIONS.map(item => {
          const Icon = item.icon, active = current === item.id;
          return <Link key={item.id} href={path(workspace, item.id)} aria-current={active ? "page" : undefined} onClick={() => setMenu(false)}>
            {active && <motion.span layoutId="nav-active" className="nav-active" transition={{ type: "spring", stiffness: 480, damping: 38 }} />}
            <Icon size={16} aria-hidden="true" />{item.label}
            {item.id === "reviews" && waiting > 0 && <span className="count num" aria-label={`${waiting} held`}>{waiting}</span>}
          </Link>;
        })}
      </nav>
      <div className="rail-foot">
        <span className="conn"><span className={`dot ${connected ? "allow live" : "block"}`} />{connected ? "Gateway connected" : "Not connected"}</span>
        <div className="profile"><span className="avatar">AD</span><span><span style={{ display: "block", fontWeight: 600 }}>Administrator</span><span className="faint mono" style={{ fontSize: 10.5 }}>{label} admin</span></span></div>
      </div>
    </aside>

    <div className="main">
      <header className="topbar">
        <button type="button" className="icon-btn show-sm" onClick={() => setMenu(open => !open)} aria-label="Open navigation"><Menu size={16} /></button>
        <button type="button" className="search" onClick={() => setPaletteOpen(true)}><Search size={15} /><span className="ellipsis">Search<span className="hide-sm"> services, agents, documents…</span></span><span className="kbd hide-sm">Ctrl K</span></button>
        <span style={{ marginLeft: "auto" }} />
        <span className={`status-word ${state}`} role="status"><span className={`dot ${state === "protected" ? "allow" : state === "monitoring" ? "info" : state === "attention" ? "hold" : "block"}`} />{STATE_LABEL[state]}</span>
        <Notifications />
      </header>
      <main className="workspace" id="main">
        {auth === "needed" ? <SignIn /> : !overview ? <Connecting error={error} label={label} /> : children}
      </main>
    </div>
    <AnimatePresence>{paletteOpen && <Palette close={() => setPaletteOpen(false)} />}</AnimatePresence>
  </div>;
}

function Connecting({ error, label }: { error?: Error; label: string }) {
  return <div style={{ paddingTop: "8vh", maxWidth: 560 }}>
    {error ? <div className="notice error" role="alert"><span><strong>{label} isn’t reachable.</strong> {error.message} Start this workspace with start.cmd or start.sh and this page reconnects on its own.</span></div>
      : <div className="stack"><div className="skeleton" style={{ height: 28, width: 240 }} /><div className="skeleton" style={{ height: 380 }} /></div>}
  </div>;
}

function SignIn() {
  const { workspace, label, refresh } = useWorkspace();
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError("");
    try { await api(workspace, "session", { body: { secret } }); setSecret(""); refresh(); }
    catch (failure) { setError((failure as Error).message); } finally { setBusy(false); }
  }
  return <form onSubmit={event => void submit(event)} className="metal pad-l stack" style={{ maxWidth: 440, marginTop: "10vh", gap: 16 }}>
    <h1>Sign in to {label}</h1>
    <p className="muted">Each workspace has its own administrator credential, so signing in here gives no access to any other workspace.</p>
    <input className="input" type="password" autoComplete="current-password" placeholder="Administrator secret" value={secret} onChange={event => setSecret(event.target.value)} required />
    {error && <div className="notice error" role="alert">{error}</div>}
    <button className="btn primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
  </form>;
}

type Note = { id: string; tone: "hold" | "block" | "info"; title: string; detail: string; href: string; at?: string | null };

function Notifications() {
  const { workspace, overview, events } = useWorkspace();
  const [open, setOpen] = useState(false);
  const now = useNow(15000);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (box.current && !box.current.contains(event.target as Node)) setOpen(false); };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  const notes = useMemo<Note[]>(() => {
    if (!overview) return [];
    const list: Note[] = [];
    if (overview.waiting > 0) list.push({ id: "held", tone: "hold", title: `${overview.waiting} request${overview.waiting === 1 ? "" : "s"} held`, detail: "Waiting for terms that meet the rule, or a reviewer.", href: path(workspace, "reviews") });
    for (const provider of overview.providers) {
      if (provider.fetch_status !== "OK" && provider.fetch_status !== "PENDING") list.push({ id: `read-${provider.id}`, tone: "block", title: `Can’t read ${provider.name}’s terms`, detail: provider.fetch_status.replaceAll("_", " ").toLowerCase(), href: path(workspace, "integrations", provider.id), at: provider.last_attempt });
    }
    if (overview.latest_change) list.push({ id: `change-${overview.latest_change.id}`, tone: "info", title: `${overview.latest_change.service} published new terms`, detail: reason(overview.latest_change.reason), href: path(workspace, "policies", overview.latest_change.service_id), at: overview.latest_change.observed_at });
    const blocked = events.filter(event => event.status === "BLOCKED").slice(-3);
    for (const event of blocked) list.push({ id: `blk-${event.id}`, tone: "block", title: "A request was blocked", detail: reason(event.reason), href: path(workspace, "activity", event.task_id), at: event.at });
    return list;
  }, [overview, events, workspace]);
  return <div className="pop-anchor" ref={box}>
    <button type="button" className="icon-btn" aria-label={`Notifications (${notes.length})`} aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <Bell size={16} />
      <AnimatePresence>{notes.length > 0 && <motion.span key={notes.length} className="badge num" initial={{ scale: 0.4 }} animate={{ scale: 1 }} exit={{ scale: 0 }}>{notes.length}</motion.span>}</AnimatePresence>
    </button>
    <AnimatePresence>
      {open && <motion.div className="popover glass" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}>
        <div className="between" style={{ padding: "6px 8px 10px" }}><h3>Notifications</h3><span className="faint mono">{notes.length}</span></div>
        {notes.length === 0 ? <p className="faint" style={{ padding: "6px 8px 12px" }}>Nothing needs attention.</p>
          : notes.map(note => <Link key={note.id} href={note.href} className="note" onClick={() => setOpen(false)}>
            <span className={`dot ${note.tone}`} style={{ marginTop: 6 }} />
            <span style={{ minWidth: 0 }}><span style={{ display: "block", fontWeight: 600, fontSize: 13 }}>{note.title}</span>
              <span className="faint" style={{ fontSize: 12 }}>{note.detail}{note.at ? ` · ${ago(note.at, now)}` : ""}</span></span>
          </Link>)}
      </motion.div>}
    </AnimatePresence>
  </div>;
}

function Palette({ close }: { close: () => void }) {
  const { workspace, overview, events } = useWorkspace();
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const items = useMemo(() => {
    const all: { label: string; hint: string; href: string }[] = [
      ...SECTIONS.map(item => ({ label: item.label, hint: "Section", href: path(workspace, item.id) })),
      ...(overview?.providers ?? []).map(p => ({ label: p.name, hint: "Service", href: path(workspace, "integrations", p.id) })),
      ...(overview?.actors ?? []).map(a => ({ label: a.name, hint: `Agent · ${a.department}`, href: path(workspace, "agents", a.id) })),
      ...[...new Map(events.map(e => [e.resource_id, e])).values()].slice(-20).map(e => ({ label: e.resource_id, hint: "Document", href: path(workspace, "activity", e.task_id) })),
    ];
    const q = query.trim().toLowerCase();
    return (q ? all.filter(item => item.label.toLowerCase().includes(q) || item.hint.toLowerCase().includes(q)) : all).slice(0, 12);
  }, [query, overview, events, workspace]);
  const go = (href: string) => { router.push(href); close(); };
  return <>
    <motion.div className="scrim" onClick={close} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
    <motion.div className="palette glass" role="dialog" aria-modal="true" aria-label="Search" style={{ x: "-50%" }}
      initial={{ opacity: 0, y: -10, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -10, scale: 0.98 }}>
      <input autoFocus placeholder="Search services, agents, documents, sections…" value={query}
        onChange={event => { setQuery(event.target.value); setActive(0); }}
        onKeyDown={event => {
          if (event.key === "Escape") close();
          if (event.key === "ArrowDown") { event.preventDefault(); setActive(i => Math.min(items.length - 1, i + 1)); }
          if (event.key === "ArrowUp") { event.preventDefault(); setActive(i => Math.max(0, i - 1)); }
          if (event.key === "Enter" && items[active]) go(items[active].href);
        }} />
      <ul>{items.length === 0 ? <li><span className="faint" style={{ padding: 12 }}>No matches.</span></li>
        : items.map((item, index) => <li key={`${item.href}-${item.label}`}>
          <button type="button" data-active={index === active} onMouseEnter={() => setActive(index)} onClick={() => go(item.href)}>
            <span style={{ flex: 1 }} className="ellipsis">{item.label}</span><span className="faint mono">{item.hint}</span>
          </button>
        </li>)}</ul>
    </motion.div>
  </>;
}

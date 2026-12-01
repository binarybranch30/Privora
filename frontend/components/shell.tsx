"use client";

import { FileDiff, Home, ListChecks, Menu, Moon, Scale, Search, Server, Sparkles, Sun, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { api, WORKSPACES } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { setCalm, useCalm } from "@/lib/motion";
import { setTheme, useTheme } from "@/lib/theme";
import { useWorkspace } from "@/lib/workspace";
import { CommandPalette } from "./command";
import { Toasts } from "./toasts";
import { ErrorText } from "./ui";

const NAV = [
  { path: "", label: "Home", icon: Home },
  { path: "/changes", label: "Policy changes", icon: FileDiff },
  { path: "/services", label: "Services", icon: Server },
  { path: "/requests", label: "Requests", icon: ListChecks },
  { path: "/rules", label: "Rules & setup", icon: Scale },
];

export function Shell({ children }: { children: ReactNode }) {
  const { workspace, base, label, overview, error, auth } = useWorkspace();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [palette, setPalette] = useState(false);
  const theme = useTheme();
  const calm = useCalm();
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setPalette(value => !value); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const section = pathname.slice(base.length).match(/^\/[^/]*/)?.[0] ?? "";
  const needsReview = overview ? [...overview.providers, ...(overview.sources ?? [])].filter(p => p.status !== "APPROVED").length : 0;
  const held = overview?.waiting ?? 0;
  const sandbox = overview?.workspace.environment === "sandbox" || workspace === "sandbox";

  const nav = <nav className="flex h-full flex-col gap-4 p-3" aria-label="Main">
    <div className="flex items-center justify-between px-2 pt-1">
      <Link href={base} className="flex items-center gap-2 text-[16px] font-semibold tracking-tight"><Logo /><span className="brand-text">Privora</span></Link>
      <button type="button" className="btn btn-sm md:hidden" onClick={() => setOpen(false)} aria-label="Close menu"><X size={14} /></button>
    </div>
    <div>
      <label htmlFor="workspace" className="label px-2">Workspace</label>
      <select id="workspace" className="select" value={workspace} onChange={event => { setOpen(false); router.push(`/${event.target.value}${section}`); }}>
        {WORKSPACES.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select>
      <p className="mt-1.5 px-2 text-xs text-faint">{sandbox ? "Fictional company and services; real enforcement." : "Real providers' published terms."}</p>
    </div>
    <ul className="flex flex-col gap-0.5">
      {NAV.map(item => {
        const active = section === item.path;
        const Icon = item.icon;
        const count = item.path === "/changes" ? needsReview : item.path === "/requests" ? held : 0;
        return <li key={item.path}>
          <Link href={base + item.path} onClick={() => setOpen(false)} aria-current={active ? "page" : undefined}
            className={`relative flex items-center gap-2.5 rounded-md px-2 py-1.5 transition-colors ${active ? "bg-hover font-medium text-fg before:absolute before:top-1.5 before:bottom-1.5 before:-left-3 before:w-[3px] before:rounded-full before:bg-accent" : "text-muted hover:bg-hover hover:text-fg"}`}>
            <Icon size={16} aria-hidden />
            <span className="flex-1">{item.label}</span>
            {count > 0 && <span className="rounded-full bg-warn-soft px-1.5 text-xs font-medium text-warn tabular-nums"
              title={item.path === "/changes" ? `${count} service(s) need review` : `${count} request(s) held`}>{count}</span>}
          </Link>
        </li>;
      })}
    </ul>
    <div className="mt-auto px-2 pb-1 text-xs text-muted">
      {overview && !error
        ? <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-ok" aria-hidden />Connected · terms checked every {overview.workspace.check_seconds}s</span>
        : <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-bad" aria-hidden />{auth === "needed" ? "Signed out" : "Not connected"}</span>}
    </div>
  </nav>;

  return <div className="relative min-h-screen md:grid md:grid-cols-[232px_1fr]">
    <div className="ambient" aria-hidden><div className="blob b1" /><div className="blob b2" /><div className="blob b3" /><div className="sheen" /><div className="grid" /><div className="grain" /><div className="veil" /></div>
    <header className="glass-bar sticky top-0 z-20 flex items-center gap-3 border-b border-line px-4 py-2 md:hidden">
      <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} aria-label="Open menu"><Menu size={15} /></button>
      <Logo /><span className="brand-text font-semibold">Privora</span><span className="truncate text-muted">{label}</span>
    </header>
    <aside className={`glass-rail fixed inset-y-0 left-0 z-30 w-[260px] border-r border-line md:sticky md:top-0 md:z-auto md:block md:h-screen md:w-auto ${open ? "block" : "hidden"}`}>{nav}</aside>
    {open && <div className="fixed inset-0 z-20 bg-black/30 md:hidden" onClick={() => setOpen(false)} aria-hidden />}
    <main className="min-w-0 px-4 pb-6 md:px-8">
      <div className="glass-bar sticky top-0 z-10 -mx-4 mb-6 hidden items-center justify-between gap-3 border-b border-line px-4 py-2.5 md:-mx-8 md:flex md:px-8">
        <span className="truncate text-[13px] text-muted">{label}{overview && <> · <span className="text-fg">{NAV.find(item => item.path === section)?.label ?? "Home"}</span></>}</span>
        <div className="flex items-center gap-2">
          <button type="button" className="search-trigger" onClick={() => setPalette(true)} aria-label="Open the command menu">
            <Search size={14} aria-hidden /><span className="flex-1 text-left">Search or jump to…</span><span className="kbd">Ctrl K</span>
          </button>
          <button type="button" className="icon-btn" aria-label={calm ? "Turn full motion on" : "Calm the motion down"} title={calm ? "Motion: calm" : "Motion: full"}
            aria-pressed={calm} onClick={() => setCalm(!calm)}><Sparkles size={15} className={calm ? "opacity-40" : ""} /></button>
          <button type="button" className="icon-btn" aria-label={theme === "dark" ? "Switch to the light theme" : "Switch to the dark theme"} title={theme === "dark" ? "Light theme" : "Dark theme"}
            onClick={event => setTheme(theme === "dark" ? "light" : "dark", { x: event.clientX, y: event.clientY })}>{theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}</button>
        </div>
      </div>
      <div className="mx-auto max-w-[1200px] pt-6 md:pt-0">
        {auth === "needed" ? <SignIn /> : !overview ? <Connecting error={error} label={label} /> : <div key={pathname} className="page-enter">{children}</div>}
      </div>
    </main>
    <Toasts />
    {palette && <CommandPalette workspace={workspace} base={base} overview={overview} nav={NAV} calm={calm} theme={theme} close={() => setPalette(false)} />}
  </div>;
}

function Connecting({ error, label }: { error?: Error; label: string }) {
  if (!error) return <div className="py-16 text-center text-muted">Connecting to {label}…</div>;
  return <div className="card mx-auto mt-16 max-w-lg p-5">
    <h1 className="text-base">{label} isn&apos;t reachable</h1>
    <p className="mt-1 text-muted">{error.message} Start the workspace with <span className="kbd">./start.sh</span> (or <span className="kbd">start.cmd</span>); this page reconnects on its own.</p>
  </div>;
}

function SignIn() {
  const { workspace, label, refresh } = useWorkspace();
  const [secret, setSecret] = useState("");
  const action = useAction();
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const done = await action.run(() => api(workspace, "session", { body: { secret } }));
    if (done) { setSecret(""); refresh(); }
  }
  return <form onSubmit={event => void submit(event)} className="card mx-auto mt-16 max-w-sm p-5">
    <h1 className="text-base">Sign in to {label}</h1>
    <p className="mt-1 mb-4 text-[13px] text-muted">Each workspace has its own administrator secret (<span className="kbd">LIVE_ADMIN_SECRET</span> in <span className="kbd">.env.{workspace}</span>). Signing in here gives no access to other workspaces.</p>
    <label htmlFor="secret" className="label">Administrator secret</label>
    <input id="secret" className="input" type="password" autoComplete="current-password" value={secret} onChange={event => setSecret(event.target.value)} required />
    <ErrorText message={action.error} />
    <button className="btn btn-primary mt-4 w-full justify-center" disabled={action.busy}>{action.busy ? "Signing in…" : "Sign in"}</button>
  </form>;
}

/** The mark: a gate with one request passing through and one stopped at it. */
function Logo() {
  return <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden>
    <defs><linearGradient id="privora-mark" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="var(--brand-from)" /><stop offset="1" stopColor="var(--brand-to)" /></linearGradient></defs>
    <rect x="1" y="1" width="22" height="22" rx="6" fill="url(#privora-mark)" />
    <rect x="10" y="5" width="4" height="14" rx="2" fill="white" opacity="0.95" />
    <circle cx="5.5" cy="9" r="1.8" fill="white" /><circle cx="18.5" cy="9" r="1.8" fill="white" />
    <circle cx="7.5" cy="15" r="1.8" fill="white" opacity="0.6" />
  </svg>;
}

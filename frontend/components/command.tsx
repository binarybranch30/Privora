"use client";

import { Building2, CornerDownLeft, Download, Layers, Moon, Search, Sparkles, Sun, type LucideIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { WORKSPACES, type Overview } from "@/lib/api";
import { setCalm } from "@/lib/motion";
import { setTheme, type Theme } from "@/lib/theme";

type Item = { id: string; group: string; label: string; hint?: string; icon: LucideIcon; run: () => void };

/** Keeps focus inside the menu, closes on Escape, and returns focus to whatever opened it. */
function useTrap<T extends HTMLElement>(close: () => void) {
  const ref = useRef<T>(null);
  const onClose = useRef(close);
  useEffect(() => { onClose.current = close; });
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("input")?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { event.stopPropagation(); onClose.current(); } };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, []);
  return ref;
}

/** ⌘K / Ctrl+K: jump to any section, service or workspace, plus a few safe, read-only actions. */
export function CommandPalette({ workspace, base, overview, nav, calm, theme, close }: {
  workspace: string; base: string; overview?: Overview; nav: { path: string; label: string; icon: LucideIcon }[];
  calm: boolean; theme: Theme; close: () => void;
}) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const ref = useTrap<HTMLDivElement>(close);

  const items = useMemo<Item[]>(() => [
    ...nav.map(item => ({ id: "nav:" + item.path, group: "Go to", label: item.label, icon: item.icon, run: () => router.push(base + item.path) })),
    ...[...(overview?.providers ?? []), ...(overview?.sources ?? [])].map(provider => ({ id: "svc:" + provider.id, group: "Services", label: provider.name,
      hint: provider.status === "APPROVED" ? "Approved" : "Needs review", icon: Building2, run: () => router.push(`${base}/services/${provider.id}`) })),
    ...WORKSPACES.filter(item => item.id !== workspace).map(item => ({ id: "ws:" + item.id, group: "Workspaces", label: `Switch to ${item.label}`,
      icon: Layers, run: () => router.push(`/${item.id}`) })),
    { id: "export:csv", group: "Actions", label: "Export the audit as CSV", icon: Download, run: () => {
      const link = document.createElement("a");
      link.href = `/api/ws/${workspace}/audit/export?format=csv`;
      link.download = "";
      link.click();
    } },
    { id: "theme", group: "Actions", label: theme === "dark" ? "Switch to the light theme" : "Switch to the dark theme",
      icon: theme === "dark" ? Sun : Moon, run: () => setTheme(theme === "dark" ? "light" : "dark") },
    { id: "motion", group: "Actions", label: calm ? "Turn full motion on" : "Calm the motion down", icon: Sparkles, run: () => setCalm(!calm) },
  ], [nav, overview?.providers, overview?.sources, workspace, base, calm, theme, router]);

  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = items.filter(item => words.every(word => (item.label + " " + item.group).toLowerCase().includes(word)));
  const index = Math.min(active, Math.max(0, shown.length - 1));

  function choose(item: Item | undefined) {
    if (!item) return;
    close();
    item.run();
  }

  let lastGroup = "";
  return <>
    <div className="palette-scrim" onClick={close} />
    <div ref={ref} className="palette" role="dialog" aria-modal="true" aria-label="Command menu">
      <div className="palette-input">
        <Search size={18} className="text-faint" aria-hidden="true" />
        <input value={query} placeholder="Search sections, services and actions…" aria-label="Search" role="combobox"
          aria-expanded="true" aria-controls="palette-list" aria-activedescendant={shown[index] ? "pi-" + shown[index].id : undefined}
          onChange={event => { setQuery(event.target.value); setActive(0); }}
          onKeyDown={event => {
            if (event.key === "ArrowDown") { event.preventDefault(); setActive((index + 1) % Math.max(1, shown.length)); }
            else if (event.key === "ArrowUp") { event.preventDefault(); setActive((index - 1 + shown.length) % Math.max(1, shown.length)); }
            else if (event.key === "Enter") { event.preventDefault(); choose(shown[index]); }
          }} />
        <span className="kbd">esc</span>
      </div>
      <div className="palette-list" id="palette-list" role="listbox">
        {shown.length === 0 && <p className="p-4 text-faint">Nothing matches “{query}”.</p>}
        {shown.map((item, position) => {
          const Icon = item.icon;
          const header = item.group !== lastGroup ? <div className="palette-group" role="presentation">{item.group}</div> : null;
          lastGroup = item.group;
          return <div key={item.id} role="presentation">{header}
            <button type="button" id={"pi-" + item.id} role="option" aria-selected={position === index} className="palette-item" tabIndex={-1}
              onMouseMove={() => setActive(position)} onClick={() => choose(item)}>
              <Icon size={16} aria-hidden="true" />{item.label}{item.hint && <span className="hint">{item.hint}</span>}
            </button></div>;
        })}
      </div>
      <div className="palette-foot"><span><span className="kbd">↑↓</span> move</span><span><span className="kbd"><CornerDownLeft size={11} /></span> open</span></div>
    </div>
  </>;
}

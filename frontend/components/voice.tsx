"use client";

import { Megaphone, Volume2, VolumeX } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useCalm } from "@/lib/motion";

// Spoken alerts (opt-in, per browser) and a 20-second "Brief me". Every sentence comes from the workspace's
// /api/integrations/voice endpoints, which build it from stored fields; audio is fetched from ElevenLabs by the
// backend and cached there. Nothing here plays until the viewer switches it on, and mute stops it at once.

type Clip = { id: string; kind: string; at: string | null; text: string; link: string | null };
type VoiceStatus = { configured: boolean; missing: string[]; alerts: Clip[] };
type Brief = { id: string; text: string; words: number };

const KEY = "privora-voice";
const POLL_MS = 4000;

function stored(): boolean {
  try { return window.localStorage.getItem(KEY) === "on"; } catch { return false; }
}

function remember(on: boolean) {
  try { window.localStorage.setItem(KEY, on ? "on" : "off"); } catch { /* storage may be blocked */ }
}

async function audioFor(workspace: string, clip: string): Promise<string> {
  const response = await fetch(`/api/ws/${workspace}/integrations/voice/audio/${encodeURIComponent(clip)}`, { cache: "no-store" });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(typeof payload?.detail === "string" ? payload.detail : `Audio unavailable (${response.status}).`, response.status);
  }
  return URL.createObjectURL(await response.blob());
}

export function VoicePanel({ workspace }: { workspace: string }) {
  const calm = useCalm();
  const [open, setOpen] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const [muted, setMuted] = useState(false);
  const [status, setStatus] = useState<VoiceStatus>();
  const [caption, setCaption] = useState("");
  const [error, setError] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [briefing, setBriefing] = useState(false);
  const seen = useRef<Set<string> | null>(null);
  const queue = useRef<Clip[]>([]);
  const player = useRef<HTMLAudioElement | null>(null);
  const mutedRef = useRef(muted);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => { mutedRef.current = muted; }, [muted]);
  // The stored choice is read after mount so the server render and the first client render agree.
  useEffect(() => { const timer = window.setTimeout(() => setEnabled(stored()), 0); return () => window.clearTimeout(timer); }, []);

  const halt = useCallback(() => {
    queue.current = [];
    const current = player.current;
    if (current) { current.pause(); current.removeAttribute("src"); }
  }, []);
  const stop = useCallback(() => { halt(); setSpeaking(false); }, [halt]);

  const play = useCallback(async (clip: { id: string; text: string }) => {
    if (mutedRef.current) return;
    setCaption(clip.text);
    setError("");
    try {
      const url = await audioFor(workspace, clip.id);
      if (mutedRef.current) { URL.revokeObjectURL(url); return; }
      const audio = new Audio(url);
      player.current = audio;
      setSpeaking(true);
      await audio.play();
      await new Promise<void>(resolve => {
        const done = () => { audio.removeEventListener("ended", done); audio.removeEventListener("pause", done); resolve(); };
        audio.addEventListener("ended", done);
        audio.addEventListener("pause", done);
      });
      URL.revokeObjectURL(url);
    } catch (failure) {
      const message = failure instanceof DOMException && failure.name === "NotAllowedError"
        ? "Your browser blocked sound. Click “Brief me” once to allow it." : (failure as Error).message;
      setError(message);
    } finally {
      setSpeaking(false);
    }
  }, [workspace]);

  const draining = useRef(false);
  const drainQueue = useCallback(async () => {
    if (draining.current) return;  // one clip at a time, in order
    draining.current = true;
    try {
      while (queue.current.length && !mutedRef.current) {
        const next = queue.current.shift();
        if (next) await play(next);
      }
    } finally {
      draining.current = false;
    }
  }, [play]);

  // Status for the panel (whether a key is configured), even when alerts are off.
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const value = await api<VoiceStatus>(workspace, "integrations/voice?limit=20");
        if (!alive) return;
        setStatus(value);
        if (!enabled) return;
        if (seen.current === null) {
          // Switching on announces what happens from now on, never the history.
          seen.current = new Set(value.alerts.map(item => item.id));
          return;
        }
        const fresh = value.alerts.filter(item => !seen.current!.has(item.id)).reverse();
        fresh.forEach(item => seen.current!.add(item.id));
        if (fresh.length && value.configured && !mutedRef.current) {
          queue.current.push(...fresh);
          void drainQueue();
        }
      } catch {
        // The workspace may be restarting; the next poll tries again.
      }
    };
    void load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(); }, enabled ? POLL_MS : POLL_MS * 5);
    return () => { alive = false; window.clearInterval(timer); };
  }, [workspace, enabled, drainQueue]);

  // Mounted per workspace (keyed by it), so switching workspace starts fresh; leaving stops the sound.
  useEffect(() => () => halt(), [halt]);

  // Close the panel on Escape or a click elsewhere.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    const onClick = (event: MouseEvent) => { if (!panel.current?.contains(event.target as Node)) setOpen(false); };
    window.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => { window.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onClick); };
  }, [open]);

  const toggle = () => {
    const next = !enabled;
    setEnabled(next);
    remember(next);
    seen.current = null;
    if (!next) stop();
  };

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    mutedRef.current = next;
    if (next) stop();
  };

  const brief = async () => {
    setBriefing(true);
    setError("");
    try {
      const value = await api<Brief>(workspace, "integrations/voice/brief");
      if (status?.configured === false) { setCaption(value.text); return; }
      stop();
      await play(value);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBriefing(false);
    }
  };

  const configured = status?.configured ?? false;
  const Icon = enabled && !muted ? Volume2 : VolumeX;
  return <div ref={panel} style={{ position: "relative" }}>
    <button className="icon-btn" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(value => !value)}
      aria-label={enabled ? (muted ? "Spoken alerts are muted" : "Spoken alerts are on") : "Spoken alerts are off"}
      title="Spoken alerts" style={speaking && !calm ? { boxShadow: "0 0 0 4px var(--brand-soft)" } : undefined}>
      <Icon size={17} aria-hidden="true" />
    </button>
    {open && <div role="dialog" aria-label="Spoken alerts" style={{
      position: "absolute", right: 0, top: "calc(100% + 8px)", width: 320, zIndex: 40, padding: 14, borderRadius: 14,
      background: "var(--surface-solid)", border: "1px solid var(--line-strong)", boxShadow: "0 18px 40px -18px rgb(0 0 0 / 45%)",
      display: "grid", gap: 10, fontSize: 13,
    }}>
      <strong style={{ fontSize: 14 }}>Spoken alerts</strong>
      {!configured && status && <p className="message" style={{ margin: 0, animation: "none" }}>
        Voice needs an ElevenLabs key: add {status.missing.join(", ") || "ELEVENLABS_API_KEY"} to this workspace&apos;s env file and
        restart it. Alerts and the briefing are still shown here as text.</p>}
      <button className="motion-toggle" onClick={toggle} aria-pressed={enabled} disabled={!status}>
        <span className={"switch" + (enabled ? " on" : "")} aria-hidden="true" />Announce policy changes and held work
      </button>
      <div style={{ display: "flex", gap: 8 }}>
        <button className="btn" onClick={() => void brief()} disabled={briefing}>
          <Megaphone size={15} aria-hidden="true" />{briefing ? "Preparing…" : "Brief me"}
        </button>
        <button className="btn" onClick={toggleMute} aria-pressed={muted} disabled={!enabled && !speaking}>
          {muted ? <Volume2 size={15} aria-hidden="true" /> : <VolumeX size={15} aria-hidden="true" />}{muted ? "Unmute" : "Mute"}
        </button>
      </div>
      <p className="faint" style={{ margin: 0 }}>Sentences are built from Privora&apos;s records (names, counts and the terms&apos; wording), never written by a model.</p>
      <p aria-live="polite" className="muted" style={{ margin: 0, minHeight: 18 }}>{caption}</p>
      {error && <p role="alert" className="message error" style={{ margin: 0, animation: "none" }}>{error}</p>}
    </div>}
  </div>;
}

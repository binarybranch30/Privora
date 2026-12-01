"use client";

// Typewriter text. Screen readers get the whole text at once; under calm motion it simply appears.

import { useEffect, useState } from "react";
import { useCalm } from "@/lib/motion";

/** Types `text` once, with a caret that blinks a few times and then fades. Remount (key) to replay. */
export function TypeText({ text, speed = 34, delay = 0, className }: { text: string; speed?: number; delay?: number; className?: string }) {
  const calm = useCalm();
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (calm) return;
    let timer = 0;
    const step = (n: number) => {
      setCount(n);
      if (n < text.length) timer = window.setTimeout(() => step(n + 1), speed + (text[n] === " " ? speed : 0));
    };
    timer = window.setTimeout(() => step(1), delay);
    return () => window.clearTimeout(timer);
  }, [text, speed, delay, calm]);
  const shown = calm ? text.length : count;
  return <span className={"type-text" + (shown >= text.length ? " done" : "") + (className ? " " + className : "")}>
    <span className="sr-only">{text}</span>
    <span aria-hidden="true">{text.slice(0, shown)}<span className="caret" /></span>
  </span>;
}

/** Types a hint, pauses, deletes it and types the next: for empty search fields. */
export function TypingHint({ hints, className }: { hints: string[]; className?: string }) {
  const calm = useCalm();
  const [state, setState] = useState({ index: 0, count: 0, deleting: false });
  useEffect(() => {
    if (calm) return;
    const hint = hints[state.index % hints.length];
    const full = state.count >= hint.length;
    const wait = state.deleting ? 22 : full ? 2600 : 48;
    const timer = window.setTimeout(() => setState(current => {
      if (!current.deleting && current.count >= hint.length) return { ...current, deleting: true };
      if (current.deleting && current.count === 0) return { index: current.index + 1, count: 0, deleting: false };
      return { ...current, count: current.count + (current.deleting ? -1 : 1) };
    }), wait);
    return () => window.clearTimeout(timer);
  }, [state, hints, calm]);
  const hint = hints[state.index % hints.length];
  return <span className={"typing-hint" + (className ? " " + className : "")} aria-hidden="true">
    {calm ? hints[0] : hint.slice(0, state.count)}<span className="caret" />
  </span>;
}

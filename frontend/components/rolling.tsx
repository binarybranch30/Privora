"use client";

import { useEffect, useRef, useState } from "react";
import { useCalm } from "@/lib/motion";

/** Tween a number toward its target so counters roll instead of jumping (off under calm motion). */
function useRolling(target: number, duration = 700) {
  const calm = useCalm();
  const [value, setValue] = useState(target);
  const from = useRef(target);
  useEffect(() => {
    if (calm) { from.current = target; return; }
    const start = performance.now();
    const origin = from.current;
    let frame = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      setValue(Math.round(origin + (target - origin) * (1 - Math.pow(1 - t, 4))));
      if (t < 1) frame = requestAnimationFrame(step);
      else from.current = target;
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); from.current = target; };
  }, [target, duration, calm]);
  return calm ? target : value;
}

export function Rolling({ value }: { value: number }) {
  return <span className="tabular-nums">{useRolling(value)}</span>;
}

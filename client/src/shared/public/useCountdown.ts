import { useCallback, useEffect, useState } from "react";

/**
 * A countdown in whole seconds. `start(n)` begins counting down from n (event handlers call it);
 * `seconds` re-renders once a second while it is above zero and stops at 0.
 */
export function useCountdown() {
  const [clock, setClock] = useState({ deadline: 0, now: 0 });
  const running = clock.deadline > clock.now;

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(
      () => setClock((c) => ({ deadline: c.deadline, now: Date.now() })),
      1000,
    );
    return () => window.clearInterval(timer);
  }, [running]);

  const start = useCallback((seconds: number) => {
    const now = Date.now();
    setClock({ deadline: now + Math.max(0, seconds) * 1000, now });
  }, []);

  return { seconds: Math.max(0, Math.ceil((clock.deadline - clock.now) / 1000)), start };
}

/** 45 -> "0:45", 60 -> "1:00". */
export function formatCountdown(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

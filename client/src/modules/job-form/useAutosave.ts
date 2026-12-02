import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { normalizeError, type ApiError } from "@/api/errors";

// Debounced autosave for the form and checklist builders (U13 C4).
//
// * `schedule(value)` is called on every builder change. A burst of changes sends ONE request: the timer is
//   restarted by each change and fires `delayMs` after the last one.
// * Only one request is in flight. A change made meanwhile is sent when it returns, with the new `updatedAt`.
// * STALE_WRITE (409) stops saving and reports "stale": the person chooses to reload; nothing is overwritten.
// * Any other failure keeps the unsaved value; the next change (or `flush`) tries again.
// * Leaving the screen flushes what is pending.

export type SaveStatus = "idle" | "dirty" | "saving" | "saved" | "stale" | "error";

export interface AutosaveOptions<T, R> {
  save: (value: T, version: string | null) => Promise<R>;
  versionOf: (result: R) => string | null;
  initialVersion: string | null;
  /** `pending` is a newer value waiting to be sent (edits made while this save was in flight). */
  onSaved?: (result: R, sent: T, pending: T | null) => void;
  delayMs?: number;
}

export type FlushOutcome = "saved" | "stale" | "error";

export interface Autosave<T> {
  status: SaveStatus;
  error: ApiError | null;
  /** Something was changed and not yet stored. */
  dirty: boolean;
  schedule: (value: T) => void;
  /**
   * Send what is pending now. Resolves when nothing is left to send (or saving cannot continue) with
   * the outcome: "saved" only when everything has reached the server.
   */
  flush: () => Promise<FlushOutcome>;
  /** Use this version for the next save (after something else moved it, such as a publish). */
  setVersion: (version: string | null) => void;
  /** After a reload from the server: forget the stale state and use this version for the next save. */
  reset: (version: string | null) => void;
}

export function useAutosave<T, R>(options: AutosaveOptions<T, R>): Autosave<T> {
  const { delayMs = 1000 } = options;
  const opts = useRef(options);
  useEffect(() => {
    opts.current = options;
  });

  const [status, setStatus] = useState<SaveStatus>("idle");
  const [error, setError] = useState<ApiError | null>(null);
  const pending = useRef<{ value: T } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inflight = useRef<Promise<void> | null>(null);
  const version = useRef<string | null>(options.initialVersion);
  const blocked = useRef(false); // stale: stop sending until reset()
  const mounted = useRef(true);

  const set = useCallback((s: SaveStatus) => {
    if (mounted.current) setStatus(s);
  }, []);

  const run = useCallback((): Promise<void> => {
    if (inflight.current) return inflight.current;
    if (!pending.current || blocked.current) return Promise.resolve();
    const sending = pending.current;
    pending.current = null;
    set("saving");
    const current = (async () => {
      try {
        const result = await opts.current.save(sending.value, version.current);
        version.current = opts.current.versionOf(result);
        if (mounted.current) setError(null);
        opts.current.onSaved?.(result, sending.value, pending.current?.value ?? null);
        set(pending.current ? "dirty" : "saved");
      } catch (e) {
        const err = normalizeError(e);
        if (mounted.current) setError(err);
        pending.current ??= sending; // keep it for the next try
        if (err.code === "STALE_WRITE") {
          blocked.current = true;
          set("stale");
        } else {
          set("error");
        }
        return;
      } finally {
        inflight.current = null;
      }
      if (pending.current && !blocked.current) await run();
    })();
    inflight.current = current;
    return current;
  }, [set]);

  const flush = useCallback(async (): Promise<FlushOutcome> => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    await run();
    // a change that arrived while saving was sent by `run`'s tail call
    while (inflight.current) await inflight.current;
    if (blocked.current) return "stale";
    return pending.current ? "error" : "saved";
  }, [run]);

  const setVersion = useCallback((next: string | null) => {
    version.current = next;
  }, []);

  const schedule = useCallback(
    (value: T) => {
      pending.current = { value };
      if (blocked.current) return;
      set("dirty");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        timer.current = null;
        void run();
      }, opts.current.delayMs ?? delayMs);
    },
    [delayMs, run, set],
  );

  const reset = useCallback(
    (next: string | null) => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      pending.current = null;
      blocked.current = false;
      version.current = next;
      if (mounted.current) setError(null);
      set("idle");
    },
    [set],
  );

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      // Leaving the screen: send what is pending without waiting for the timer.
      if (pending.current && !blocked.current) void run();
    };
  }, [run]);

  return useMemo(
    () => ({
      status,
      error,
      dirty: status === "dirty" || status === "saving" || status === "error" || status === "stale",
      schedule,
      flush,
      setVersion,
      reset,
    }),
    [status, error, schedule, flush, setVersion, reset],
  );
}

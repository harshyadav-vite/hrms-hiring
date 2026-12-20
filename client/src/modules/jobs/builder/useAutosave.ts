import { useCallback, useEffect, useRef, useState } from "react";
import { normalizeError, type ApiError } from "@/api/errors";

export interface AutosaveOptions<P extends object> {
  /** Pending wire changes; `{}` when there is nothing to save. */
  patch: P;
  /** False: never send by itself (an explicit Save button calls `flush`). */
  enabled: boolean;
  /** Do not send while the form is invalid. */
  valid: boolean;
  delayMs?: number;
  /** Sends the patch; rejects with an ApiError. The caller moves its baseline on success. */
  send(patch: P): Promise<void>;
}

export interface Autosave {
  dirty: boolean;
  saving: boolean;
  error: ApiError | null;
  /** Save now; resolves true when it worked (or there was nothing to save). */
  flush(): Promise<boolean>;
  /**
   * Run an explicit save of everything pending (`save` resolves true when it worked). From the moment
   * this is called until `save` settles, autosave sends nothing (no timer, no flush, no unmount send),
   * so two requests with the same version stamp can never race. If it worked, the patch that was
   * pending when it started counts as saved and is not sent again, even by an unmount flush that runs
   * before the next render has recomputed the patch. Edits made meanwhile are autosaved as usual.
   */
  runExclusive(save: () => Promise<boolean>): Promise<boolean>;
  clearError(): void;
}

/**
 * Debounced autosave. A change is sent `delayMs` after the last keystroke; edits made while a save
 * is in flight go out in the next one. A failed save is not retried by itself: the error stays until
 * the patch changes or `flush` is called. Pending edits are sent when the section unmounts.
 */
export function useAutosave<P extends object>(options: AutosaveOptions<P>): Autosave {
  const { patch, enabled, valid, delayMs = 800 } = options;
  const key = JSON.stringify(patch);
  const dirty = key !== "{}";
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const inflight = useRef<Promise<unknown> | null>(null);
  const holding = useRef(false);
  const [held, setHeld] = useState(false);
  const settled = useRef<string | null>(null);
  const latest = useRef({ patch, enabled, valid, dirty, send: options.send });
  latest.current = { patch, enabled, valid, dirty, send: options.send };

  const run = useCallback(async (): Promise<boolean> => {
    if (inflight.current || holding.current) return false;
    const current = latest.current;
    if (!current.dirty || JSON.stringify(current.patch) === settled.current) return true;
    // The timer was set when the form was valid; it may be invalid by now (a text typed past its
    // limit, a resolver that has not caught up). Nothing invalid is ever sent.
    if (!current.valid || !current.enabled) return false;
    setSaving(true);
    setError(null);
    const task = (async () => {
      try {
        await current.send(current.patch);
        return true;
      } catch (e) {
        setError(normalizeError(e));
        return false;
      } finally {
        inflight.current = null;
        setSaving(false);
      }
    })();
    inflight.current = task;
    return task;
  }, []);

  const runExclusive = useCallback(async (save: () => Promise<boolean>): Promise<boolean> => {
    holding.current = true;
    setHeld(true);
    try {
      // an autosave already on its way finishes first (same version stamp)
      await inflight.current;
      const started = JSON.stringify(latest.current.patch);
      const ok = await save();
      if (ok) settled.current = started;
      return ok;
    } finally {
      holding.current = false;
      setHeld(false);
    }
  }, []);

  useEffect(() => {
    if (!enabled || !valid || !dirty || error || held) return undefined;
    const timer = setTimeout(() => void run(), delayMs);
    return () => clearTimeout(timer);
  }, [key, enabled, valid, dirty, error, saving, held, delayMs, run]);

  useEffect(() => {
    // The patch changed (or was saved): a failed attempt no longer applies.
    setError(null);
  }, [key]);

  useEffect(
    () => () => {
      const c = latest.current;
      if (
        c.enabled &&
        c.valid &&
        c.dirty &&
        !inflight.current &&
        !holding.current &&
        JSON.stringify(c.patch) !== settled.current
      ) {
        void c.send(c.patch).catch(() => undefined);
      }
    },
    [],
  );

  return { dirty, saving, error, flush: run, runExclusive, clearError: () => setError(null) };
}

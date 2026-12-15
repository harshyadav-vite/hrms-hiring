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
   * The caller saved what is pending by other means (an explicit save of everything): do not send this
   * patch again, not even on unmount before the next render has recomputed it. A different patch
   * (later edits) is sent as usual.
   */
  markSaved(): void;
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
  const inflight = useRef(false);
  const settled = useRef<string | null>(null);
  const latest = useRef({ patch, enabled, valid, dirty, send: options.send });
  latest.current = { patch, enabled, valid, dirty, send: options.send };

  const run = useCallback(async (): Promise<boolean> => {
    if (inflight.current) return false;
    const current = latest.current;
    if (!current.dirty || JSON.stringify(current.patch) === settled.current) return true;
    inflight.current = true;
    setSaving(true);
    setError(null);
    try {
      await current.send(current.patch);
      return true;
    } catch (e) {
      setError(normalizeError(e));
      return false;
    } finally {
      inflight.current = false;
      setSaving(false);
    }
  }, []);

  useEffect(() => {
    if (!enabled || !valid || !dirty || error) return undefined;
    const timer = setTimeout(() => void run(), delayMs);
    return () => clearTimeout(timer);
  }, [key, enabled, valid, dirty, error, saving, delayMs, run]);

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
        JSON.stringify(c.patch) !== settled.current
      ) {
        void c.send(c.patch).catch(() => undefined);
      }
    },
    [],
  );

  const markSaved = useCallback(() => {
    settled.current = JSON.stringify(latest.current.patch);
  }, []);

  return { dirty, saving, error, flush: run, markSaved, clearError: () => setError(null) };
}

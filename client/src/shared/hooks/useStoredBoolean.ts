import { useCallback, useRef, useState } from "react";

function read(key: string, fallback: boolean): boolean {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === "1") return true;
    if (raw === "0") return false;
    return fallback;
  } catch {
    return fallback; // storage blocked (private mode)
  }
}

function write(key: string, value: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, value ? "1" : "0");
  } catch {
    // storage blocked or full: the choice simply is not remembered
  }
}

/**
 * A true/false UI preference remembered in localStorage ("1" / "0"), for show/hide toggles. Keep the
 * key stable for the life of the component. A missing, unreadable or unrecognised stored value gives
 * `fallback`. Only a layout choice is stored, never data.
 */
export function useStoredBoolean(
  key: string,
  fallback: boolean,
): [boolean, (next: boolean | ((previous: boolean) => boolean)) => void] {
  const [value, setValue] = useState(() => read(key, fallback));
  const latest = useRef(value);
  latest.current = value;
  const set = useCallback(
    (next: boolean | ((previous: boolean) => boolean)) => {
      const resolved = typeof next === "function" ? next(latest.current) : next;
      latest.current = resolved;
      write(key, resolved);
      setValue(resolved);
    },
    [key],
  );
  return [value, set];
}

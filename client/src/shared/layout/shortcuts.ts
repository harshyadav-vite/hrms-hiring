import { useEffect, useRef, type KeyboardEvent as ReactKeyboardEvent } from "react";

/**
 * Global keyboard shortcuts (D13): `/` focuses the search box, Ctrl+K opens the command palette,
 * Ctrl+Enter saves the open dialog, Esc closes. One window listener serves a registry, so two
 * components never fight over a key.
 *
 * A combo is lower-case: "/", "escape", "mod+k" (mod = Ctrl, or Cmd on a Mac), "ctrl+enter".
 * When several handlers share a combo the highest `priority` runs first; a handler that returns
 * `true`, or calls preventDefault(), stops the rest. A grid that wants "/" for its own search
 * registers with a higher priority (or simply calls preventDefault in its own keydown handler: the
 * global listener skips events that are already handled).
 */

export interface Shortcut {
  combo: string;
  handler: (event: KeyboardEvent) => boolean | void;
  /** Default 0. The global search box uses -10 so any screen-level "/" wins. */
  priority?: number;
  /** Run even while focus is in a text field. Default false for single keys, true for combos with a modifier. */
  allowInInput?: boolean;
}

const registry = new Set<Shortcut>();
let listening = false;

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

/** "mod+k" etc. -> does this key event match? */
export function matchesCombo(event: KeyboardEvent, combo: string): boolean {
  const parts = combo.toLowerCase().split("+");
  const key = parts[parts.length - 1] ?? "";
  const wantsMod = parts.includes("mod");
  const wantsCtrl = parts.includes("ctrl");
  const wantsShift = parts.includes("shift");
  const wantsAlt = parts.includes("alt");
  const modDown = event.ctrlKey || event.metaKey;
  if (wantsMod && !modDown) return false;
  if (wantsCtrl && !event.ctrlKey) return false;
  if (!wantsMod && !wantsCtrl && (event.ctrlKey || event.metaKey)) return false;
  if (wantsShift !== event.shiftKey && key.length > 1) return false;
  if (wantsAlt !== event.altKey) return false;
  return event.key.toLowerCase() === key;
}

function onKeyDown(event: KeyboardEvent): void {
  if (event.defaultPrevented || event.isComposing) return;
  const entries = [...registry].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0));
  for (const entry of entries) {
    if (!matchesCombo(event, entry.combo)) continue;
    const hasModifier = /(mod|ctrl|alt)\+/.test(entry.combo);
    const allowInInput = entry.allowInInput ?? hasModifier;
    if (!allowInInput && isEditable(event.target)) continue;
    const stop = entry.handler(event);
    if (stop === true || event.defaultPrevented) return;
  }
}

/** Add a shortcut; returns the function that removes it. */
export function registerShortcut(shortcut: Shortcut): () => void {
  registry.add(shortcut);
  if (!listening && typeof window !== "undefined") {
    window.addEventListener("keydown", onKeyDown);
    listening = true;
  }
  return () => {
    registry.delete(shortcut);
    if (registry.size === 0 && listening) {
      window.removeEventListener("keydown", onKeyDown);
      listening = false;
    }
  };
}

/** Register a shortcut for the lifetime of the component. The handler may change on every render. */
export function useShortcut(shortcut: Shortcut, enabled = true): void {
  const latest = useRef(shortcut.handler);
  latest.current = shortcut.handler;
  const { combo, priority, allowInInput } = shortcut;
  useEffect(() => {
    if (!enabled) return;
    const entry: Shortcut = {
      combo,
      handler: (e) => latest.current(e),
      ...(priority !== undefined ? { priority } : {}),
      ...(allowInInput !== undefined ? { allowInInput } : {}),
    };
    return registerShortcut(entry);
  }, [combo, priority, allowInInput, enabled]);
}

/**
 * `onKeyDown` for a dialog or form: Ctrl+Enter (Cmd+Enter on a Mac) runs `onSubmit` even while focus
 * is in a text field. `<Dialog onKeyDown={onCtrlEnter(save)}>`.
 */
export function onCtrlEnter(onSubmit: () => void): (event: ReactKeyboardEvent) => void {
  return (event) => {
    if (
      event.key === "Enter" &&
      (event.ctrlKey || event.metaKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      onSubmit();
    }
  };
}

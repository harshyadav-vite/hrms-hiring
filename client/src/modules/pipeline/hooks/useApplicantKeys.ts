import { useQueryClient } from "@tanstack/react-query";
import { useShortcut } from "@/shared/layout/shortcuts";
import { neighbour, readGridOrder } from "./useGridOrder";

function aDialogIsOpen(): boolean {
  return document.querySelector('[role="dialog"], [role="alertdialog"]') !== null;
}

/**
 * Keyboard for an open applicant (D13): J = next, K = previous in the grid's current order, Esc closes.
 * Nothing fires while a dialog is open or a field has focus (the shortcut layer skips single keys in
 * fields). Returns the same moves for the on-screen buttons (null = nowhere to go).
 */
export function useApplicantKeys(options: {
  company: string;
  /** Params the grid pins (job page: job, stage): J / K stay inside that grid's own list. */
  scope?: Record<string, string>;
  currentId: string | undefined;
  go(id: string): void;
  close?: () => void;
}): { onNext: (() => void) | null; onPrevious: (() => void) | null } {
  const { company, scope, currentId, go, close } = options;
  const qc = useQueryClient();
  const enabled = Boolean(currentId);

  const step = (delta: 1 | -1): string | null =>
    neighbour(readGridOrder(qc, company, scope), currentId, delta);

  useShortcut(
    {
      combo: "j",
      handler: (e) => {
        if (aDialogIsOpen()) return;
        const id = step(1);
        if (!id) return;
        e.preventDefault();
        go(id);
        return true;
      },
    },
    enabled,
  );
  useShortcut(
    {
      combo: "k",
      handler: (e) => {
        if (aDialogIsOpen()) return;
        const id = step(-1);
        if (!id) return;
        e.preventDefault();
        go(id);
        return true;
      },
    },
    enabled,
  );
  useShortcut(
    {
      combo: "escape",
      handler: (e) => {
        if (!close || aDialogIsOpen()) return;
        e.preventDefault();
        close();
        return true;
      },
    },
    enabled && Boolean(close),
  );

  const next = step(1);
  const previous = step(-1);
  return {
    onNext: next ? () => go(next) : null,
    onPrevious: previous ? () => go(previous) : null,
  };
}

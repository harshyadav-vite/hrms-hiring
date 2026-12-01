import Button from "@mui/material/Button";
import Tooltip from "@mui/material/Tooltip";
import { useEffect, useRef, useState } from "react";
import { newIdempotencyKey } from "@/api/client";
import { toastApiError } from "@/api/errors";
import { useConfirm } from "@/shared/components/confirm";
import { formatNumber } from "@/shared/utils/format";
import "../data-table/data-table.css";
import type { BulkAction } from "../data-table/types";
import { SentHistoryIcon } from "../sent-history/SentHistoryIcon";
import { selectionCount, type BulkResult, type Selection } from "./types";

interface Props<Row> {
  selection: Selection;
  /** Rows the user has ticked that are loaded in the browser (used for eligibility checks). */
  rows: Row[];
  /** Pass only the actions this user may run (the caller does the permission check). */
  actions: BulkAction<Row>[];
  company: string | undefined;
  onClear(): void;
  /** Called with the server's per-row result after a bulk action finished. */
  onResult(result: BulkResult, action: BulkAction<Row>): void;
  /** Hold the "Select all N matching" step visible next to the count. */
  allMatching?: boolean;
}

/** "N selected", the permitted actions, and Clear. Every action confirms first and is sent once. */
export function BulkActionBar<Row>({
  selection,
  rows,
  actions,
  company,
  onClear,
  onResult,
  allMatching,
}: Props<Row>) {
  const count = selectionCount(selection);
  const confirm = useConfirm();
  const [dialogFor, setDialogFor] = useState<BulkAction<Row> | null>(null);
  const [busy, setBusy] = useState(false);
  // One key per user intent: reused if the same action is retried after a failure.
  const keyRef = useRef<{ actionId: string; key: string } | null>(null);
  const inFlight = useRef(false);
  // A different selection is a different intent: never reuse the previous selection's key.
  useEffect(() => {
    keyRef.current = null;
  }, [selection]);

  const reasonFor = (a: BulkAction<Row>): string | null => a.disabledReason?.(rows) ?? null;

  const start = async (a: BulkAction<Row>) => {
    if (reasonFor(a) || inFlight.current) return;
    if (a.Dialog) {
      setDialogFor(a);
      return;
    }
    const run = a.run;
    if (!run) return;
    // Held from the click until the server answers, so a double click sends one request.
    inFlight.current = true;
    setBusy(true);
    try {
      const ok = await confirm({
        title: a.label,
        body: a.confirm(count),
        confirmLabel: a.label,
        tone: a.tone ?? "primary",
      });
      if (!ok) return;
      if (keyRef.current?.actionId !== a.id)
        keyRef.current = { actionId: a.id, key: newIdempotencyKey() };
      const result = await run(selection, { idempotencyKey: keyRef.current.key });
      keyRef.current = null;
      onResult(result, a);
    } catch (e) {
      toastApiError(e, `${a.label} failed`);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  const DialogComponent = dialogFor?.Dialog;
  const singleIds = selection.mode === "ids" ? selection.ids : undefined;

  return (
    <div className="dt-bulk" role="region" aria-label="Bulk actions">
      <span className="dt-bulk-count" role="status" aria-live="polite">
        {formatNumber(count)} selected{allMatching ? " (all matching the filters)" : ""}
      </span>
      {actions.map((a) => {
        const reason = reasonFor(a);
        return (
          <span key={a.id} className="dt-bulk-action">
            <Tooltip
              title={reason ?? ""}
              describeChild
              disableHoverListener={!reason}
              disableFocusListener={!reason}
            >
              <Button
                variant="outlined"
                disabled={busy}
                aria-disabled={reason ? true : undefined}
                data-reason={reason ?? undefined}
                sx={
                  reason
                    ? { cursor: "not-allowed", color: "var(--ink-4)", bgcolor: "var(--surface-3)" }
                    : undefined
                }
                onClick={() => void start(a)}
              >
                {a.label}
                {reason && <span className="sr-only"> (unavailable: {reason})</span>}
              </Button>
            </Tooltip>
            {a.sendsEmailType && company && singleIds && (
              <SentHistoryIcon
                company={company}
                applicationIds={singleIds}
                emailType={a.sendsEmailType}
              />
            )}
          </span>
        );
      })}
      <div className="dt-toolbar-spacer" />
      <Button variant="text" onClick={onClear}>
        Clear selection
      </Button>

      {DialogComponent && dialogFor && (
        <DialogComponent
          selection={selection}
          rows={rows}
          onClose={() => setDialogFor(null)}
          onDone={(r) => {
            const action = dialogFor;
            setDialogFor(null);
            onResult(r, action);
          }}
        />
      )}
    </div>
  );
}

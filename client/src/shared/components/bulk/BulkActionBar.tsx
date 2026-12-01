import Tooltip from "@mui/material/Tooltip";
import { useEffect, useRef, useState } from "react";
import { newIdempotencyKey } from "@/api/client";
import { toastApiError } from "@/api/errors";
import { formatNumber } from "@/shared/utils/format";
import "../data-table/data-table.css";
import { SentHistoryIcon } from "../sent-history/SentHistoryIcon";
import type { BulkAction } from "../data-table/types";
import { ConfirmDialog } from "./ConfirmDialog";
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
  const [confirming, setConfirming] = useState<BulkAction<Row> | null>(null);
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

  const start = (a: BulkAction<Row>) => {
    if (reasonFor(a)) return;
    if (a.Dialog) setDialogFor(a);
    else setConfirming(a);
  };

  const confirm = async () => {
    const action = confirming;
    if (!action?.run || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    if (keyRef.current?.actionId !== action.id)
      keyRef.current = { actionId: action.id, key: newIdempotencyKey() };
    try {
      const result = await action.run(selection, { idempotencyKey: keyRef.current.key });
      keyRef.current = null;
      setConfirming(null);
      onResult(result, action);
    } catch (e) {
      toastApiError(e, `${action.label} failed`);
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
          <span key={a.id} style={{ display: "inline-flex", alignItems: "center", gap: 2 }}>
            <Tooltip
              title={reason ?? ""}
              describeChild
              disableHoverListener={!reason}
              disableFocusListener={!reason}
            >
              <button
                type="button"
                className="dt-btn"
                aria-disabled={reason ? true : undefined}
                data-reason={reason ?? undefined}
                style={
                  reason
                    ? {
                        cursor: "not-allowed",
                        color: "var(--ink-3, #566074)",
                        background: "var(--surface-2, #f3f5f9)",
                      }
                    : undefined
                }
                onClick={() => start(a)}
              >
                {a.label}
                {reason && <span className="sr-only"> (unavailable: {reason})</span>}
              </button>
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
      <button type="button" className="dt-btn dt-btn--link" onClick={onClear}>
        Clear selection
      </button>

      <ConfirmDialog
        open={confirming !== null}
        title={confirming?.label ?? ""}
        body={confirming ? confirming.confirm(count) : null}
        confirmLabel={confirming?.label ?? "Confirm"}
        busy={busy}
        onConfirm={() => void confirm()}
        onCancel={() => setConfirming(null)}
      />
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

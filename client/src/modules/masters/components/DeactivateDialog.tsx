import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  OutlinedInput,
} from "@mui/material";
import { useId, useRef, useState } from "react";
import { toastApiError } from "@/api/errors";
import { newIdempotencyKey } from "@/api/client";
import { bulkDeactivateMasters, type MasterKindConfig, type MasterRow } from "@/api/hooks/masters";
import {
  selectionBody,
  selectionCount,
  type BulkResult,
  type Selection,
} from "@/shared/components/bulk/types";
import { FieldShell } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

export const MIN_REASON = 3;

export interface DeactivateDialogProps {
  company: string;
  config: MasterKindConfig;
  selection: Selection;
  rows: MasterRow[];
  onDone(result: BulkResult): void;
  onClose(): void;
}

/** Bulk deactivate: asks for a reason (kept on the record and in the audit log), then reports per row. */
export function DeactivateDialog({
  company,
  config,
  selection,
  onDone,
  onClose,
}: DeactivateDialogProps) {
  const titleId = useId();
  const count = selectionCount(selection);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const key = useRef(newIdempotencyKey());
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const trimmed = reason.trim();
  const error =
    trimmed.length < MIN_REASON ? `Give a reason of at least ${MIN_REASON} characters.` : undefined;

  const submit = async () => {
    setTouched(true);
    if (error || busy) return;
    setBusy(true);
    try {
      const result = await bulkDeactivateMasters(
        company,
        config.kind,
        selectionBody(selection),
        trimmed,
        key.current,
      );
      onDone(result);
    } catch (e) {
      toastApiError(e, "Deactivate failed");
      key.current = newIdempotencyKey();
    } finally {
      setBusy(false);
    }
  };

  const noun = count === 1 ? config.singular : `${config.title.toLowerCase()}`;
  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => reasonRef.current?.focus() } }}
    >
      <DialogTitle id={titleId}>Deactivate</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          <p className="m-0">
            Deactivate {count} {noun}? They stop appearing in pickers; records that already use them
            keep them.
          </p>
          <FieldShell label="Reason" required error={touched ? error : undefined}>
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                onBlur={() => setTouched(true)}
                multiline
                rows={2}
                fullWidth
                inputRef={reasonRef}
                error={Boolean(touched && error)}
                inputProps={{
                  maxLength: 500,
                  "aria-describedby": a11y["aria-describedby"],
                  "aria-invalid": a11y["aria-invalid"],
                  "aria-required": a11y["aria-required"],
                }}
              />
            )}
          </FieldShell>
        </DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" color="error" disabled={busy}>
            {busy ? "Deactivating…" : "Deactivate"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

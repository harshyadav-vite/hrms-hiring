import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  OutlinedInput,
} from "@mui/material";
import { useId, useRef, useState } from "react";
import { newIdempotencyKey } from "@/api/client";
import { toastApiError } from "@/api/errors";
import { bulkRemoveBlacklist } from "@/api/hooks/blacklist";
import {
  selectionBody,
  selectionCount,
  type BulkResult,
  type Selection,
} from "@/shared/components/bulk/types";
import { FieldShell } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { clearKnownBlocked } from "../blockedCache";
import { REASON_TEXT_MAX, REASON_TEXT_MIN } from "../schemas";

export interface BulkRemoveDialogProps {
  company: string;
  selection: Selection;
  onDone(result: BulkResult): void;
  onClose(): void;
}

/** Bulk remove: one reason is kept on every removed entry. History stays; nothing is deleted. */
export function BulkRemoveDialog({ company, selection, onDone, onClose }: BulkRemoveDialogProps) {
  const titleId = useId();
  const count = selectionCount(selection);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const key = useRef(newIdempotencyKey());
  const ref = useRef<HTMLTextAreaElement>(null);
  const trimmed = reason.trim();
  const error =
    trimmed.length < REASON_TEXT_MIN
      ? `Give a reason, at least ${REASON_TEXT_MIN} characters.`
      : undefined;

  const submit = async () => {
    setTouched(true);
    if (error || busy) return;
    setBusy(true);
    try {
      const result = await bulkRemoveBlacklist(
        company,
        selectionBody(selection),
        trimmed,
        key.current,
      );
      clearKnownBlocked();
      onDone(result);
    } catch (e) {
      toastApiError(e, "Removal failed");
      key.current = newIdempotencyKey();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => ref.current?.focus() } }}
    >
      <DialogTitle id={titleId}>Remove from the blacklist</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          <p className="m-0">
            Remove {count} {count === 1 ? "entry" : "entries"}? These contacts can apply again. The
            entries stay in the history with your reason.
          </p>
          <FieldShell label="Reason for removal" required error={touched ? error : undefined}>
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                onBlur={() => setTouched(true)}
                multiline
                rows={3}
                fullWidth
                inputRef={ref}
                error={Boolean(touched && error)}
                inputProps={{
                  maxLength: REASON_TEXT_MAX,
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
            {busy ? "Removing…" : "Remove"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

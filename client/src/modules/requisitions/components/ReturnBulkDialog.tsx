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
import { bulkReturnRequisitions } from "@/api/hooks/requisitions";
import {
  selectionBody,
  selectionCount,
  type BulkResult,
  type Selection,
} from "@/shared/components/bulk/types";
import { FieldShell } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

export const MIN_COMMENT = 3;

export interface ReturnBulkDialogProps {
  company: string;
  selection: Selection;
  onDone(result: BulkResult): void;
  onClose(): void;
}

/** Bulk return: one comment goes to every raiser (kept on each requisition and in the history). */
export function ReturnBulkDialog({ company, selection, onDone, onClose }: ReturnBulkDialogProps) {
  const titleId = useId();
  const count = selectionCount(selection);
  const [comment, setComment] = useState("");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const key = useRef(newIdempotencyKey());
  const ref = useRef<HTMLTextAreaElement>(null);
  const trimmed = comment.trim();
  const error =
    trimmed.length < MIN_COMMENT
      ? `Say what to change, in at least ${MIN_COMMENT} characters.`
      : undefined;

  const submit = async () => {
    setTouched(true);
    if (error || busy) return;
    setBusy(true);
    try {
      onDone(await bulkReturnRequisitions(company, selectionBody(selection), trimmed, key.current));
    } catch (e) {
      toastApiError(e, "Return failed");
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
      <DialogTitle id={titleId}>Return for changes</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          <p className="m-0">
            Return {count} {count === 1 ? "requisition" : "requisitions"} to the people who raised
            them? They can edit and submit again.
          </p>
          <FieldShell label="Comment" required error={touched ? error : undefined}>
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                onBlur={() => setTouched(true)}
                multiline
                rows={3}
                fullWidth
                inputRef={ref}
                error={Boolean(touched && error)}
                inputProps={{
                  maxLength: 1000,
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
          <Button type="submit" variant="contained" disabled={busy}>
            {busy ? "Returning…" : "Return"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

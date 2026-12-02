import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from "@mui/material";
import { useId, useRef, useState } from "react";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import { useRestoreApplication, type ApplicationRow } from "@/api/hooks/applications";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

/** HR admin brings a rejected application back to the stage it was in (AS-23), with a reason. */
export function RestoreSingle({
  company,
  application,
  onDone,
  onClose,
}: {
  company: string;
  application: ApplicationRow;
  onDone(): void;
  onClose(): void;
}) {
  const titleId = useId();
  const focusRef = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
  const fieldId = useId();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const restore = useRestoreApplication(company);

  const submit = async () => {
    const clean = reason.trim();
    if (!clean) return setError("Enter the reason for restoring.");
    setError(null);
    try {
      await restore.mutateAsync({ id: application.id, reason: clean });
      toast.success(`Restored ${application.number}`);
      onDone();
    } catch (e) {
      setError(normalizeError(e).detail || "The application could not be restored.");
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      slotProps={{ transition: { onEntered: () => focusRef.current?.focus() } }}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Restore {application.number}</DialogTitle>
      <DialogContent className="flex flex-col gap-2">
        <p className="m-0 text-sm text-ink-2">
          {application.candidateName} goes back to where they were before the rejection.
        </p>
        {error ? <Alert severity="error">{error}</Alert> : null}
        <TextField
          id={fieldId}
          label="Reason"
          required
          multiline
          minRows={3}
          inputRef={focusRef}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          slotProps={{ htmlInput: { maxLength: 500 } }}
        />
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button variant="contained" disabled={restore.isPending} onClick={() => void submit()}>
          {restore.isPending ? "Restoring…" : "Restore"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

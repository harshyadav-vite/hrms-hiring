import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import { useId, type ReactNode } from "react";
import "../data-table/data-table.css";

interface Props {
  open: boolean;
  title: string;
  body: ReactNode;
  confirmLabel: string;
  busy?: boolean;
  onConfirm(): void;
  onCancel(): void;
}

/**
 * Local confirm step for bulk actions (U02's useConfirm is not merged yet). Cannot be dismissed
 * while the request is running, so the action is sent once. Esc cancels; focus is trapped and restored by MUI.
 */
export function ConfirmDialog({
  open,
  title,
  body,
  confirmLabel,
  busy,
  onConfirm,
  onCancel,
}: Props) {
  const titleId = useId();
  const bodyId = useId();
  return (
    <Dialog
      open={open}
      onClose={() => {
        if (!busy) onCancel();
      }}
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      maxWidth="xs"
      fullWidth
      slotProps={{ paper: { className: "dt-theme" } }}
    >
      <DialogTitle id={titleId} sx={{ fontSize: 16 }}>
        {title}
      </DialogTitle>
      <DialogContent id={bodyId} sx={{ fontSize: 14 }}>
        {body}
      </DialogContent>
      <DialogActions>
        <button type="button" className="dt-btn" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button
          type="button"
          className="dt-btn dt-btn--primary"
          onClick={onConfirm}
          disabled={busy}
          aria-busy={busy}
        >
          {busy ? "Working…" : confirmLabel}
        </button>
      </DialogActions>
    </Dialog>
  );
}

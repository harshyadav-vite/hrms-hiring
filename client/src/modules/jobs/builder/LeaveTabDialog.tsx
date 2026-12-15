import { Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useRef, useState } from "react";

export type LeaveChoice = "stay" | "discard" | "saved";

export interface LeaveTabDialogProps {
  /** Why each part of this tab is not saved (one line per section). */
  reasons: string[];
  /** Every blocking section can store its edits, so "Save and send back to review" is offered. */
  canSave: boolean;
  /** Runs the sections' saves; true only when all of them went through. */
  onSave(): Promise<boolean>;
  onChoose(choice: LeaveChoice): void;
}

/**
 * "You have unsaved changes on this tab": shown before Next, Back, the tab strip or leaving the
 * builder when edits would be lost. Stay is the default (and Escape); Discard drops the edits; Save
 * only appears when the post can take them and goes through the normal re-review save.
 */
export function LeaveTabDialog({ reasons, canSave, onSave, onChoose }: LeaveTabDialogProps) {
  const id = useId();
  const [saving, setSaving] = useState(false);
  const stayRef = useRef<HTMLButtonElement>(null);

  const save = async () => {
    setSaving(true);
    let ok = false;
    try {
      ok = await onSave();
    } catch {
      ok = false;
    }
    // A failed save stays on the tab: its own banner and field errors say what went wrong.
    onChoose(ok ? "saved" : "stay");
  };

  return (
    <Dialog
      open
      onClose={() => (saving ? undefined : onChoose("stay"))}
      role="alertdialog"
      fullWidth
      maxWidth="xs"
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      slotProps={{ transition: { onEntered: () => stayRef.current?.focus() } }}
    >
      <DialogTitle id={`${id}-title`}>You have unsaved changes on this tab</DialogTitle>
      <DialogContent>
        <div id={`${id}-body`} className="flex flex-col gap-2 text-ink-2">
          <ul className="m-0 list-disc pl-5">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          {canSave ? (
            <p className="m-0">
              Saving them sends this post back to review. It comes off the careers page until an HR
              admin approves it and it is published again.
            </p>
          ) : (
            <p className="m-0">If you leave now, these changes are lost.</p>
          )}
        </div>
      </DialogContent>
      <DialogActions>
        <Button ref={stayRef} variant="outlined" disabled={saving} onClick={() => onChoose("stay")}>
          Stay on this tab
        </Button>
        <Button color="error" disabled={saving} onClick={() => onChoose("discard")}>
          Discard changes
        </Button>
        {canSave ? (
          <Button variant="contained" disabled={saving} onClick={() => void save()}>
            {saving ? "Saving…" : "Save and send back to review"}
          </Button>
        ) : null}
      </DialogActions>
    </Dialog>
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { z } from "zod";
import { normalizeError } from "@/api/errors";
import { DateField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { todayIst } from "@/shared/utils/format";

interface ReopenValues {
  closingDate: string;
}

const schema = z.object({
  closingDate: z
    .string()
    .min(1, "Enter a closing date")
    .refine((v) => v >= todayIst(), { message: "The closing date must be today or later" }),
});

export interface ReopenDialogProps {
  open: boolean;
  jobTitle: string;
  onClose(): void;
  /** Resolves when the server accepted; a rejection is shown in the dialog. */
  onConfirm(closingDate: string): Promise<void>;
}

/** Reopening a closed post needs a new closing date (F07). */
export function ReopenDialog({ open, jobTitle, onClose, onConfirm }: ReopenDialogProps) {
  const titleId = useId();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useForm<ReopenValues>({
    resolver: zodResolver(schema),
    defaultValues: { closingDate: "" },
  });
  const submit = form.handleSubmit(
    async (values) => {
      setError(null);
      setBusy(true);
      try {
        await onConfirm(values.closingDate);
        form.reset();
      } catch (e) {
        const err = normalizeError(e);
        const message = err.fieldErrors.closingDate?.[0];
        if (message)
          form.setError("closingDate", { type: "server", message }, { shouldFocus: true });
        else setError(err.detail || err.title);
      } finally {
        setBusy(false);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );
  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => form.setFocus("closingDate") } }}
    >
      <DialogTitle id={titleId}>{`Reopen "${jobTitle}"?`}</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            <p className="m-0 text-sm text-ink-2">
              The post goes back on the careers page and accepts applications again. Choose when it
              should close.
            </p>
            {error ? (
              <Alert severity="error" role="alert">
                {error}
              </Alert>
            ) : null}
            <DateField<ReopenValues>
              name="closingDate"
              label="New closing date"
              required
              min={todayIst()}
              hint="DD-MM-YYYY. The post closes at 11:59 PM IST on this date."
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={busy}>
              {busy ? "Reopening…" : "Reopen"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}

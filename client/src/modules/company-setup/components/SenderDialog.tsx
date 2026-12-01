import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useCreateSender, useUpdateSender, type SenderRow } from "@/api/hooks/companies";
import { TextField, focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { senderSchema, type SenderValues } from "../schemas";
import { SecretInput } from "./SecretInput";

export interface SenderDialogProps {
  company: string;
  /** Edit this sender; omit to create one. */
  sender?: SenderRow;
  allowedDomains: string[];
  onClose(): void;
}

export function SenderDialog({ company, sender, allowedDomains, onClose }: SenderDialogProps) {
  const create = useCreateSender(company);
  const update = useUpdateSender(company, sender?.id ?? "");
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<SenderValues>({
    resolver: zodResolver(senderSchema),
    defaultValues: {
      fromName: sender?.fromName ?? "",
      fromEmail: sender?.fromEmail ?? "",
      loginUsername: sender?.loginUsername ?? "",
      loginPassword: "", // never pre-filled
    },
  });
  const pending = create.isPending || update.isPending;

  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      const body = {
        fromName: v.fromName,
        fromEmail: v.fromEmail,
        loginUsername: v.loginUsername,
        ...(v.loginPassword ? { loginPassword: v.loginPassword } : {}),
      };
      try {
        if (sender) {
          await update.mutateAsync({ ...body, expectedUpdatedAt: sender.updatedAt });
          toast.success("Sender saved");
        } else {
          await create.mutateAsync(body);
          toast.success("Sender added. Run its Test, then make it the default.");
        }
        onClose();
      } catch (e) {
        const error = normalizeError(e);
        if (!applyFieldErrors(error, form.setError)) setFormError(error.detail || error.title);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const title = sender ? "Edit sender" : "Add sender";
  return (
    <Dialog
      open
      onClose={pending ? undefined : onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby="sender-dialog-title"
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id="sender-dialog-title">{title}</DialogTitle>
      <form onSubmit={(e) => void submit(e)} noValidate>
        <DialogContent className="flex flex-col gap-3">
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <TextField<SenderValues>
            control={form.control}
            name="fromName"
            label="Display name"
            required
            hint="Shown as the sender name, for example VDTC Careers."
          />
          <TextField<SenderValues>
            control={form.control}
            name="fromEmail"
            label="Sender email"
            required
            type="email"
            autoComplete="off"
            hint={
              allowedDomains.length
                ? `Must be on an allowed domain: ${allowedDomains.join(", ")}.`
                : "Add an allowed email domain first (Company settings)."
            }
          />
          <TextField<SenderValues>
            control={form.control}
            name="loginUsername"
            label="Mailbox login (optional)"
            autoComplete="off"
            hint="Only when this mailbox logs in differently from the company mail server login."
          />
          <SecretInput<SenderValues>
            control={form.control}
            name="loginPassword"
            label="Mailbox password (optional)"
            isSet={sender?.passwordSet ?? false}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={pending}>
            {pending ? "Saving…" : "Save"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useResetUserPassword, type UserRow } from "@/api/hooks/users";
import {
  focusFirstInvalid,
  PasswordField,
  PasswordRules,
  passwordRules,
} from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { resetPasswordSchema, type ResetPasswordValues } from "./schemas";

/**
 * The administrator types a temporary password for someone (C04, AS-11). The person is signed out
 * everywhere and must change it at next sign-in. The password is never shown again or kept.
 */
export function ResetPasswordDialog({ user, onClose }: { user: UserRow | null; onClose(): void }) {
  return user ? <ResetForm key={user.id} user={user} onClose={onClose} /> : null;
}

function ResetForm({ user, onClose }: { user: UserRow; onClose(): void }) {
  const titleId = useId();
  const reset = useResetUserPassword();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ResetPasswordValues>({
    resolver: zodResolver(resetPasswordSchema),
    defaultValues: { temporaryPassword: "" },
  });
  const typed = useWatch({ control: form.control, name: "temporaryPassword" });

  const save = form.handleSubmit(
    async (values) => {
      setFormError(null);
      try {
        await reset.mutateAsync({ id: user.id, temporaryPassword: values.temporaryPassword });
        form.reset();
        toast.success(
          `Temporary password set for ${user.fullName}. They must change it at sign-in.`,
        );
        onClose();
      } catch (e) {
        const error = normalizeError(e);
        if (!applyFieldErrors(e, form.setError)) setFormError(error.detail || error.title);
      }
    },
    () => focusFirstInvalid(),
  );

  return (
    <Dialog
      open
      onClose={reset.isPending ? undefined : onClose}
      maxWidth="xs"
      fullWidth
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void save())}
    >
      <DialogTitle id={titleId}>Reset password for {user.fullName}</DialogTitle>
      <DialogContent>
        <form
          id="reset-form"
          onSubmit={(e) => void save(e)}
          noValidate
          className="flex flex-col gap-3 pt-1"
        >
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <p className="m-0 text-ink-3">
            They are signed out everywhere now and must choose their own password the next time they
            sign in.
          </p>
          <PasswordField<ResetPasswordValues>
            control={form.control}
            name="temporaryPassword"
            label="Temporary password"
            required
            autoComplete="new-password"
            hint="At least 12 characters, not a common password, and not like their email or name."
          />
          <PasswordRules rules={passwordRules({ value: typed })} />
        </form>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={reset.isPending}>
          Cancel
        </Button>
        <Button type="submit" form="reset-form" variant="contained" disabled={reset.isPending}>
          {reset.isPending ? "Saving…" : "Set temporary password"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

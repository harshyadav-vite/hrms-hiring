import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useChangePassword } from "@/api/hooks/auth";
import {
  PasswordField,
  PasswordRules,
  passwordRules,
} from "@/shared/components/fields/PasswordField";
import { changePasswordSchema, type ChangePasswordValues } from "../schemas";

/**
 * Current + new + confirm. Used for the forced first-login change (C08) and on the account page.
 * Server answers: PASSWORD_WRONG lands on the current-password field, PASSWORD_WEAK on the new one.
 */
export function ChangePasswordForm({ onChanged }: { onChanged: () => void }) {
  const change = useChangePassword();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ChangePasswordValues>({
    resolver: zodResolver(changePasswordSchema),
    defaultValues: { currentPassword: "", newPassword: "", confirmPassword: "" },
  });
  const [current, next, confirm] = useWatch({
    control: form.control,
    name: ["currentPassword", "newPassword", "confirmPassword"],
  });

  const submit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await change.mutateAsync({
        currentPassword: values.currentPassword,
        newPassword: values.newPassword,
      });
      form.reset();
      onChanged();
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "PASSWORD_WRONG") {
        form.setError(
          "currentPassword",
          { type: "server", message: error.detail || "That is not your current password." },
          { shouldFocus: true },
        );
      } else if (error.code === "PASSWORD_WEAK") {
        form.setError(
          "newPassword",
          {
            type: "server",
            message:
              error.detail ||
              "That password is too easy to guess. Choose a longer or less common one.",
          },
          { shouldFocus: true },
        );
      } else if (!applyFieldErrors(error, form.setError)) {
        setFormError(error.detail || error.title);
      }
    }
  });

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
      {formError ? (
        <Alert severity="error" role="alert">
          {formError}
        </Alert>
      ) : null}
      <PasswordField<ChangePasswordValues>
        control={form.control}
        name="currentPassword"
        label="Current password"
        autoComplete="current-password"
        required
      />
      <PasswordField<ChangePasswordValues>
        control={form.control}
        name="newPassword"
        label="New password"
        autoComplete="new-password"
        required
      />
      <PasswordField<ChangePasswordValues>
        control={form.control}
        name="confirmPassword"
        label="Confirm new password"
        autoComplete="new-password"
        required
      />
      <PasswordRules rules={passwordRules({ value: next, current, confirm })} />
      <Button type="submit" variant="contained" disabled={change.isPending}>
        {change.isPending ? "Saving…" : "Change password"}
      </Button>
    </form>
  );
}

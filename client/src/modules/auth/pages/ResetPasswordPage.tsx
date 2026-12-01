import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useEffect, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useParams } from "react-router";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useResetPassword } from "@/api/hooks/auth";
import {
  PasswordField,
  PasswordRules,
  passwordRules,
} from "@/shared/components/fields/PasswordField";
import { resetPasswordSchema, type ResetPasswordValues } from "../schemas";

export default function ResetPasswordPage() {
  // The token is read once into state; the address bar is then cleaned (below) so it is not left in
  // history, screenshots or a Referer.
  const { token: tokenParam = "" } = useParams();
  const [token] = useState(tokenParam);
  useEffect(() => {
    window.history.replaceState(window.history.state, "", "/reset-password");
  }, []);
  const reset = useResetPassword();
  const [done, setDone] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ResetPasswordValues>({
    resolver: zodResolver(resetPasswordSchema),
    defaultValues: { newPassword: "", confirmPassword: "" },
  });
  const [next, confirm] = useWatch({
    control: form.control,
    name: ["newPassword", "confirmPassword"],
  });

  const submit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await reset.mutateAsync({ token, newPassword: values.newPassword });
      setDone(true);
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "RESET_TOKEN_INVALID") setInvalid(true);
      else if (error.code === "PASSWORD_WEAK") {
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
      } else if (!applyFieldErrors(error, form.setError)) setFormError(error.detail || error.title);
    }
  });

  if (done) {
    return (
      <>
        <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">Password updated</h1>
        <Alert severity="success" className="my-3" role="status">
          Your password has been changed. You can sign in with it now.
        </Alert>
        <Button component={Link} to="/login" variant="contained" fullWidth>
          Go to sign in
        </Button>
      </>
    );
  }

  if (invalid) {
    return (
      <>
        <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">This link no longer works</h1>
        <Alert severity="error" className="my-3" role="alert">
          This reset link is invalid or has expired. Links work once, for 30 minutes.
        </Alert>
        <Button component={Link} to="/forgot-password" variant="contained" fullWidth>
          Send me a new link
        </Button>
      </>
    );
  }

  return (
    <>
      <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">Choose a new password</h1>
      <p className="m-0 mb-4 text-ink-3">Pick a password you have not used elsewhere.</p>
      {formError ? (
        <Alert severity="error" className="mb-3" role="alert">
          {formError}
        </Alert>
      ) : null}
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
        <PasswordField<ResetPasswordValues>
          control={form.control}
          name="newPassword"
          label="New password"
          autoComplete="new-password"
          required
        />
        <PasswordField<ResetPasswordValues>
          control={form.control}
          name="confirmPassword"
          label="Confirm new password"
          autoComplete="new-password"
          required
        />
        <PasswordRules rules={passwordRules({ value: next, confirm })} />
        <Button type="submit" variant="contained" disabled={reset.isPending}>
          {reset.isPending ? "Saving…" : "Set new password"}
        </Button>
      </form>
    </>
  );
}

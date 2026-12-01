import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useForgotPassword } from "@/api/hooks/auth";
import { TextField } from "@/shared/components/fields/TextField";
import { forgotPasswordSchema, type ForgotPasswordValues } from "../schemas";

/** The same sentence whether or not the account exists (C03: never reveal accounts). */
export const FORGOT_SENT_TEXT = "If the email exists, we've sent a link";

export default function ForgotPasswordPage() {
  const forgot = useForgotPassword();
  const [sent, setSent] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ForgotPasswordValues>({
    resolver: zodResolver(forgotPasswordSchema),
    defaultValues: { email: "" },
  });

  const submit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await forgot.mutateAsync({ email: values.email.trim() });
      setSent(true);
    } catch (e) {
      const error = normalizeError(e);
      if (!applyFieldErrors(error, form.setError)) {
        setFormError(
          error.code === "RATE_LIMITED"
            ? error.detail || "Too many requests. Try again later."
            : error.detail || error.title,
        );
      }
    }
  });

  return (
    <>
      <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">Forgot your password?</h1>
      {sent ? (
        <>
          <Alert severity="success" className="my-3" role="status">
            {FORGOT_SENT_TEXT}
          </Alert>
          <p className="m-0 text-ink-3">
            The link works for 30 minutes and can be used once. Check your spam folder too.
          </p>
        </>
      ) : (
        <>
          <p className="m-0 mb-4 text-ink-3">
            Enter your work email and we will send you a link to choose a new password.
          </p>
          {formError ? (
            <Alert severity="error" className="mb-3" role="alert">
              {formError}
            </Alert>
          ) : null}
          <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
            <TextField<ForgotPasswordValues>
              control={form.control}
              name="email"
              label="Email"
              type="email"
              autoComplete="username"
              required
            />
            <Button type="submit" variant="contained" disabled={forgot.isPending}>
              {forgot.isPending ? "Sending…" : "Send link"}
            </Button>
          </form>
        </>
      )}
      <div className="mt-4 text-center">
        <Link to="/login">Back to sign in</Link>
      </div>
    </>
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useSearchParams } from "react-router";
import { applyFieldErrors, normalizeError, type ApiError } from "@/api/errors";
import { useLogin } from "@/api/hooks/auth";
import { useAuthStore } from "@/shared/auth/authStore";
import { safeNextPath } from "@/shared/auth/guards";
import { logoutMessage } from "@/shared/auth/logoutReasons";
import { LoadingScreen } from "@/shared/components/feedback/Screens";
import { PasswordField } from "@/shared/components/fields/PasswordField";
import { TextField } from "@/shared/components/fields/TextField";
import { loginSchema, type LoginValues } from "../schemas";

/** Plan wording, "Company access per employee". Always this text for NO_COMPANY_ACCESS. */
export const NO_COMPANY_ACCESS_TEXT =
  "Your account has no company access yet. Contact the administrator.";

/**
 * What to tell the user for a failed sign-in. The server's own sentence is shown (it is generic for a
 * wrong email or password, so an account's existence is never revealed); the fallbacks only apply if
 * the server sent none.
 */
export function loginErrorMessage(error: ApiError): string {
  switch (error.code) {
    case "NO_COMPANY_ACCESS":
      return NO_COMPANY_ACCESS_TEXT;
    case "INVALID_CREDENTIALS":
      return error.detail || "The email or password is incorrect.";
    case "LOGIN_LOCKED":
    case "RATE_LIMITED":
      return error.detail || "Too many failed attempts. Try again in a few minutes.";
    default: {
      const base = error.detail || error.title || "Could not sign you in.";
      return error.traceId ? `${base} (reference ${error.traceId.slice(0, 8)})` : base;
    }
  }
}

export default function LoginPage() {
  const status = useAuthStore((s) => s.status);
  const reason = useAuthStore((s) => s.logoutReason);
  const [params] = useSearchParams();
  const next = safeNextPath(params.get("next"));
  const [formError, setFormError] = useState<string | null>(null);
  const login = useLogin();
  const form = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  if (status === "booting") return <LoadingScreen label="Checking your session…" />;
  // Signed in (also right after a successful login): the guards send first-login users on to /change-password.
  if (status === "authenticated") return <Navigate to={next ?? "/"} replace />;

  const endedMessage = logoutMessage(reason);

  const submit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await login.mutateAsync({ email: values.email.trim(), password: values.password });
      login.reset();
    } catch (e) {
      login.reset(); // forget the typed password held in the mutation state
      const error = normalizeError(e);
      if (error.code === "VALIDATION_ERROR" && applyFieldErrors(error, form.setError)) return;
      form.resetField("password");
      setFormError(loginErrorMessage(error));
    }
  });

  return (
    <>
      <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">Sign in</h1>
      <p className="m-0 mb-4 text-ink-3">Use your work email and password.</p>
      {endedMessage && !formError ? (
        <Alert severity="info" className="mb-3" role="status">
          {endedMessage}
        </Alert>
      ) : null}
      {formError ? (
        <Alert severity="error" className="mb-3" role="alert">
          {formError}
        </Alert>
      ) : null}
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
        <TextField<LoginValues>
          control={form.control}
          name="email"
          label="Email"
          type="email"
          autoComplete="username"
          required
        />
        <PasswordField<LoginValues>
          control={form.control}
          name="password"
          label="Password"
          autoComplete="current-password"
          required
        />
        <Button type="submit" variant="contained" disabled={login.isPending} fullWidth>
          {login.isPending ? "Signing in…" : "Sign in"}
        </Button>
        <Link to="/forgot-password" className="text-center text-sm">
          Forgot your password?
        </Link>
      </form>
    </>
  );
}

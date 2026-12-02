import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, CircularProgress } from "@mui/material";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { normalizeError } from "@/api/errors";
import { useSendOtp, useVerifyOtp, type OtpPurpose, type OtpTarget } from "@/api/hooks/careers";
import { TextField } from "@/shared/components/fields/TextField";
import { formatCountdown, useCountdown } from "./useCountdown";

/** What `onVerified` receives. `applyToken` is set for purpose "apply" (header `X-Apply-Token`). */
export interface OtpVerified {
  applyToken: string | null;
  /** True when this browser was already trusted for the email and no code was needed. */
  trusted: boolean;
  maskedEmail: string;
}

export interface OtpStepProps {
  /** purpose "apply": the address the candidate typed. */
  email?: string;
  /** Shown while the first code is on its way (status page: the masked address). */
  maskedEmail?: string;
  purpose: OtpPurpose;
  /** purpose "apply": the job being applied to (`PublicJob.id`). */
  jobId?: string;
  /** purpose "status": the raw status token; the code goes to the application's own email. */
  token?: string;
  onVerified(result: OtpVerified): void;
}

const CODE_PATTERN = /^\d{3}\s?\d{3}$/;
const schema = z.object({
  code: z.string().trim().regex(CODE_PATTERN, "Enter the 6-digit code from your email"),
});
type CodeValues = z.infer<typeof schema>;

type Phase = "sending" | "ready" | "refused" | "failed";

/** "Please wait 45 seconds ..." -> 45 (the problem body does not expose Retry-After). */
function waitFrom(detail: string, fallback = 60): number {
  const found = /(\d+)\s*seconds?/i.exec(detail);
  return found?.[1] ? Number(found[1]) : fallback;
}

/**
 * Email verification (C11): sends a 6-digit code, takes it in one field and reports success.
 * The code goes out when the step opens; a browser already trusted for the address skips it
 * (`trusted: true`). A blocked address sees only the neutral refusal text, never a reason.
 */
export function OtpStep({ email, maskedEmail, purpose, jobId, token, onVerified }: OtpStepProps) {
  const send = useSendOtp();
  const verify = useVerifyOtp();
  const timer = useCountdown();
  const [phase, setPhase] = useState<Phase>("sending");
  const [masked, setMasked] = useState(maskedEmail ?? "");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [canResendAnnounced, setCanResendAnnounced] = useState(false);
  const started = useRef(false);
  const headingId = useId();
  const form = useForm<CodeValues>({ resolver: zodResolver(schema), defaultValues: { code: "" } });

  const target: OtpTarget = {
    purpose,
    ...(email ? { email } : {}),
    ...(jobId ? { jobId } : {}),
    ...(token ? { token } : {}),
  };
  const targetRef = useRef(target);
  targetRef.current = target;
  const verifiedRef = useRef(onVerified);
  verifiedRef.current = onVerified;

  const sendCode = useCallback(
    async (resend: boolean) => {
      setError("");
      setCanResendAnnounced(false);
      try {
        const result = await send.mutateAsync(targetRef.current);
        if (result.trusted) {
          verifiedRef.current({
            applyToken: result.applyToken ?? null,
            trusted: true,
            maskedEmail: result.maskedEmail ?? masked,
          });
          return;
        }
        setMasked(result.maskedEmail ?? masked);
        timer.start(result.resendAfterSeconds ?? 60);
        setNotice(resend ? "A new code has been sent." : "");
        setPhase("ready");
      } catch (e) {
        const err = normalizeError(e);
        if (err.code === "APPLICATION_REFUSED") {
          setPhase("refused");
          setError(err.detail);
        } else if (err.code === "OTP_RESEND_TOO_SOON") {
          timer.start(waitFrom(err.detail));
          setNotice("A code was sent a moment ago. Check your inbox, or wait to ask for another.");
          setPhase("ready");
        } else {
          setError(err.detail || err.title);
          setPhase((p) => (p === "sending" ? "failed" : p));
        }
      }
    },
    [send, masked, timer],
  );

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void sendCode(false);
  }, [sendCode]);

  // Tell screen-reader users when asking for another code becomes possible (the countdown itself is
  // not announced every second).
  const wasCounting = useRef(false);
  useEffect(() => {
    if (timer.seconds > 0) wasCounting.current = true;
    else if (wasCounting.current) {
      wasCounting.current = false;
      setCanResendAnnounced(true);
    }
  }, [timer.seconds]);

  const submit = form.handleSubmit(async (values) => {
    setError("");
    try {
      const result = await verify.mutateAsync({
        ...targetRef.current,
        code: values.code.replace(/\s/g, ""),
      });
      verifiedRef.current({
        applyToken: result.applyToken ?? null,
        trusted: false,
        maskedEmail: result.maskedEmail || masked,
      });
    } catch (e) {
      const err = normalizeError(e);
      if (err.code === "OTP_INVALID") {
        form.setError("code", {
          type: "server",
          message: "That code is not correct. Check it and try again.",
        });
      } else if (err.code === "APPLICATION_REFUSED") {
        setPhase("refused");
        setError(err.detail);
      } else {
        setError(err.detail || err.title);
      }
    }
  });

  if (phase === "refused") {
    return (
      <section aria-labelledby={headingId} className="flex flex-col gap-3">
        <h2 id={headingId} className="m-0 text-xl">
          We cannot continue
        </h2>
        <Alert severity="error" role="alert">
          {error}
        </Alert>
      </section>
    );
  }

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h2 id={headingId} className="m-0 text-xl">
        Check your email
      </h2>

      {phase === "sending" ? (
        <p role="status" className="m-0 flex items-center gap-2 text-ink-3">
          <CircularProgress size={16} aria-hidden="true" />
          <span>Sending a code{masked ? ` to ${masked}` : ""}…</span>
        </p>
      ) : null}

      {error ? (
        <Alert severity="error" role="alert">
          {error}
        </Alert>
      ) : null}

      {phase === "failed" ? (
        <div>
          <Button variant="contained" size="medium" onClick={() => void sendCode(false)}>
            Try again
          </Button>
        </div>
      ) : null}

      {phase === "ready" ? (
        <>
          <p className="m-0 text-ink-2">
            We sent a 6-digit code to <strong>{masked}</strong>. It works for 10 minutes.
          </p>
          {notice ? (
            <p role="status" className="m-0 text-ink-3">
              {notice}
            </p>
          ) : null}
          <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-3">
            <TextField<CodeValues>
              control={form.control}
              name="code"
              label="6-digit code"
              required
              autoComplete="one-time-code"
              inputMode="numeric"
              maxLength={7}
              hint="Type the code from the email."
            />
            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" variant="contained" size="medium" disabled={verify.isPending}>
                {verify.isPending ? "Checking…" : "Verify"}
              </Button>
              <Button
                type="button"
                variant="text"
                size="medium"
                disabled={timer.seconds > 0 || send.isPending}
                onClick={() => void sendCode(true)}
              >
                {timer.seconds > 0 ? `Resend in ${formatCountdown(timer.seconds)}` : "Resend code"}
              </Button>
            </div>
          </form>
          <p role="status" className="sr-only">
            {canResendAnnounced ? "You can ask for a new code now." : ""}
          </p>
        </>
      ) : null}
    </section>
  );
}

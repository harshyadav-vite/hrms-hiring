import { Alert, Button, Checkbox, FormControlLabel } from "@mui/material";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { uploadApplyFile, useSubmitApplication, type ApplyResult } from "@/api/hooks/apply";
import { usePublicJob, type PublicJob } from "@/api/hooks/careers";
import {
  FormRenderer,
  visibility,
  type AnswerMap,
  type FileRef,
  type FormRendererHandle,
  type FormSchema,
  type Question,
} from "@/form-engine";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { OtpStep, useCompanyBranding, type OtpVerified } from "@/shared/public";
import { clearDraft, loadDraft, saveDraft } from "../autosave";
import { EmailStep } from "../components/EmailStep";

type Phase = "email" | "otp" | "resume" | "form" | "review" | "done" | "stopped";

interface Stopped {
  title: string;
  message: string;
}

const STEP_NUMBER: Partial<Record<Phase, number>> = {
  email: 1,
  otp: 2,
  resume: 3,
  form: 3,
  review: 4,
};
const STEP_NAME: Partial<Record<Phase, string>> = {
  email: "Your email",
  otp: "Check your email",
  resume: "Your application",
  form: "Your application",
  review: "Review and submit",
};

function systemQuestion(schema: FormSchema, system: string): Question | undefined {
  for (const section of schema.sections) {
    const found = section.items.find((q) => q.system === system);
    if (found) return found;
  }
  return undefined;
}

/** How many steps the stepper layout shows now (visible sections that have a visible question). */
function stepCount(schema: FormSchema, answers: AnswerMap): number {
  const vis = visibility(schema, answers);
  return schema.sections.filter(
    (s) => vis.sections.has(s.id) && s.items.some((q) => vis.questions.has(q.id)),
  ).length;
}

/** True when the candidate has filled in anything besides the locked email. */
function hasTypedAnswers(answers: AnswerMap, emailId: string | undefined): boolean {
  return Object.entries(answers).some(([id, value]) => {
    if (id === emailId || value === undefined || value === null || value === "") return false;
    return !(Array.isArray(value) && value.length === 0);
  });
}

/** The honeypot (G07): present in the page for bots, hidden from people and from assistive tech. */
function Honeypot(props: { value: string; onChange(v: string): void }) {
  return (
    <div
      aria-hidden="true"
      style={{ position: "absolute", left: "-10000px", width: 1, height: 1, overflow: "hidden" }}
    >
      <label htmlFor="apply-hp-website">
        Leave this field empty
        <input
          id="apply-hp-website"
          aria-label="Leave this field empty"
          type="text"
          name="website"
          tabIndex={-1}
          autoComplete="off"
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
        />
      </label>
    </div>
  );
}

interface FlowProps {
  job: PublicJob;
  schema: FormSchema;
  formToken: string;
  company: string;
  /** Ask the server for a fresh form token (the old one expired or was already used). */
  refreshToken(): void;
}

function ApplyFlow({ job, schema, formToken, company, refreshToken }: FlowProps) {
  const [phase, setPhase] = useState<Phase>("email");
  const [email, setEmail] = useState("");
  const [applyToken, setApplyToken] = useState("");
  const [answers, setAnswers] = useState<AnswerMap>({});
  const [serverErrors, setServerErrors] = useState<Record<string, string[]>>({});
  const [formError, setFormError] = useState("");
  const [emailNotice, setEmailNotice] = useState("");
  // Answers saved earlier on this device for the verified email, held back until the candidate chooses.
  const [savedDraft, setSavedDraft] = useState<AnswerMap | null>(null);
  const [whatsapp, setWhatsapp] = useState(false);
  const [website, setWebsite] = useState("");
  const [stopped, setStopped] = useState<Stopped | null>(null);
  const [result, setResult] = useState<ApplyResult | null>(null);
  // The address verified earlier in this visit (lower-cased), to tell a re-verification of the same
  // person (expired token) from a first verification or a different address.
  const verifiedFor = useRef<string | null>(null);
  const handleRef = useRef<FormRendererHandle>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const choiceHeadingRef = useRef<HTMLHeadingElement>(null);
  const emailQuestion = useMemo(() => systemQuestion(schema, "email"), [schema]);
  const submit = useSubmitApplication(job.id, applyToken);

  // Every step starts at the page heading, so a screen reader reads where it is.
  // The choice card moves focus to its own heading instead, so the question is read first.
  useEffect(() => {
    (phase === "resume" ? choiceHeadingRef : headingRef).current?.focus();
  }, [phase]);

  const changeAnswers = useCallback(
    (next: AnswerMap) => {
      setAnswers(next);
      saveDraft(job.id, schema, next, email);
    },
    [job.id, schema, email],
  );

  const freshAnswers = (): AnswerMap => (emailQuestion ? { [emailQuestion.id]: email } : {});

  const onVerified = (verified: OtpVerified) => {
    if (!verified.applyToken) {
      setEmailNotice("We could not confirm your email. Please try again.");
      setPhase("email");
      return;
    }
    setApplyToken(verified.applyToken);
    setServerErrors({});
    setFormError("");
    const again = verifiedFor.current === email.trim().toLowerCase();
    verifiedFor.current = email.trim().toLowerCase();
    // Verifying the same address again in this visit (the token expired on submit): keep what was
    // typed and go straight back to the form; the choice card is for coming back later.
    if (again && hasTypedAnswers(answers, emailQuestion?.id)) {
      setSavedDraft(null);
      setPhase("form");
      return;
    }
    // Nothing is shown or restored until the email is verified: the draft is bound to it.
    const draft = loadDraft(job.id, email);
    if (draft !== null && Object.keys(draft).length > 0) {
      setSavedDraft(draft);
      setAnswers(freshAnswers());
      setPhase("resume");
      return;
    }
    setSavedDraft(null);
    setAnswers(freshAnswers());
    setPhase("form");
  };

  const continueDraft = () => {
    setAnswers({ ...(savedDraft ?? {}), ...freshAnswers() });
    setSavedDraft(null);
    setPhase("form");
  };

  const startNew = () => {
    clearDraft(job.id);
    setSavedDraft(null);
    setAnswers(freshAnswers());
    setPhase("form");
  };

  const uploader = useCallback(
    (file: File, q: Question): Promise<FileRef> => uploadApplyFile(job.id, applyToken, q.id, file),
    [job.id, applyToken],
  );

  const goReview = () => {
    if (handleRef.current?.validate()) {
      setFormError("");
      setPhase("review");
    }
  };

  const send = async () => {
    setFormError("");
    setServerErrors({});
    try {
      const sent = await submit.mutateAsync({
        formToken,
        answers,
        website,
        whatsappOptIn: whatsapp,
      });
      clearDraft(job.id);
      setResult(sent);
      setPhase("done");
    } catch (e) {
      const err = normalizeError(e);
      const hasFieldErrors = Object.keys(err.fieldErrors).length > 0;
      if (err.code === "VALIDATION_ERROR" && hasFieldErrors) {
        setServerErrors(err.fieldErrors);
        setFormError("Some answers need attention. We have marked them for you.");
        setPhase("form");
      } else if (err.code === "APPLICATION_REFUSED") {
        setStopped({ title: "We cannot continue", message: err.detail });
        setPhase("stopped");
      } else if (err.code === "ALREADY_APPLIED") {
        clearDraft(job.id);
        setStopped({ title: "You have already applied", message: err.detail });
        setPhase("stopped");
      } else if (err.code === "REAPPLY_NOT_ALLOWED" || err.code === "JOB_NOT_ACCEPTING") {
        setStopped({
          title: err.code === "JOB_NOT_ACCEPTING" ? "Applications are closed" : err.title,
          message: err.detail,
        });
        setPhase("stopped");
      } else if (err.code === "APPLY_TOKEN_INVALID" || err.code === "OTP_REQUIRED") {
        setEmailNotice("Your email verification has expired. Please verify your email again.");
        setPhase("email");
      } else if (err.code === "FORM_TOKEN_INVALID") {
        refreshToken();
        setFormError(err.detail || "This form has expired. Please press Submit again.");
      } else if (err.status === 429) {
        setFormError("You have tried too many times. Please wait a few minutes and try again.");
      } else {
        setFormError(err.detail || err.title);
      }
    }
  };

  const lastStep = () => stepCount(schema, answers) - 1;
  const stepNumber = STEP_NUMBER[phase];

  if (phase === "stopped" && stopped) {
    return (
      <MessageScreen
        title={stopped.title}
        actions={
          <Button component={Link} to={`/careers/${company}`} variant="contained" size="medium">
            See other jobs
          </Button>
        }
      >
        {stopped.message}
      </MessageScreen>
    );
  }

  if (phase === "done" && result) {
    return (
      <section className="flex flex-col gap-4" aria-labelledby="apply-done-h">
        <h1 id="apply-done-h" ref={headingRef} tabIndex={-1} className="m-0 text-3xl outline-none">
          Application received
        </h1>
        <Alert severity="success" role="status">
          {result.confirmationMessage}
        </Alert>
        <p className="m-0">
          Your application number is{" "}
          <strong className="whitespace-nowrap text-lg" data-testid="application-number">
            {result.number}
          </strong>
          . Keep it for any question you ask us.
        </p>
        <p className="m-0 text-ink-2">
          We have emailed your status link to <strong>{email}</strong>. Use it to follow your
          application at any time. Check your spam folder if you do not see it within a few minutes.
        </p>
        <div>
          <Button component={Link} to={`/careers/${company}`} variant="outlined" size="medium">
            See other jobs
          </Button>
        </div>
      </section>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <div>
        <Link
          to={`/careers/${company}/jobs/${job.slug}`}
          className="inline-flex min-h-11 items-center text-base"
        >
          Back to the job
        </Link>
        <h1
          ref={headingRef}
          tabIndex={-1}
          className="m-0 break-words text-3xl leading-tight outline-none sm:text-4xl"
        >
          Apply for {job.title}
        </h1>
        {stepNumber ? (
          <p role="status" className="m-0 mt-1 text-sm text-ink-3">
            Step {stepNumber} of 4: {STEP_NAME[phase]}
          </p>
        ) : null}
      </div>

      {phase === "email" ? (
        <EmailStep
          initial={email}
          notice={emailNotice}
          onSubmit={(value) => {
            setEmail(value);
            setEmailNotice("");
            setPhase("otp");
          }}
        />
      ) : null}

      {phase === "otp" ? (
        <div className="flex flex-col gap-3">
          <OtpStep purpose="apply" email={email} jobId={job.id} onVerified={onVerified} />
          <div>
            <Button variant="text" size="medium" onClick={() => setPhase("email")}>
              Use a different email address
            </Button>
          </div>
        </div>
      ) : null}

      {phase === "resume" ? (
        <section
          aria-labelledby="apply-resume-h"
          className="flex flex-col gap-3 rounded-ui border border-line p-4"
        >
          <h2
            id="apply-resume-h"
            ref={choiceHeadingRef}
            tabIndex={-1}
            className="m-0 text-xl outline-none"
          >
            Welcome back
          </h2>
          <p className="m-0 text-ink-2">
            You started this application earlier on this device. Do you want to continue where you
            left off? Your name, phone number, email and files are never saved, so you will enter
            those again.
          </p>
          <div className="flex flex-wrap gap-3">
            <Button variant="contained" size="large" sx={{ minHeight: 48 }} onClick={continueDraft}>
              Continue where you left off
            </Button>
            <Button variant="outlined" size="large" sx={{ minHeight: 48 }} onClick={startNew}>
              Start new
            </Button>
          </div>
          <div>
            <Button
              variant="text"
              size="medium"
              onClick={() => {
                // Leaves the stored draft alone: it belongs to the address that was verified.
                setSavedDraft(null);
                setPhase("email");
              }}
            >
              Use a different email address
            </Button>
          </div>
        </section>
      ) : null}

      {phase === "form" ? (
        <div className="flex flex-col gap-4">
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <FormRenderer
            schema={schema}
            mode="apply"
            value={answers}
            onChange={changeAnswers}
            errors={serverErrors}
            lockedIds={emailQuestion ? [emailQuestion.id] : []}
            uploader={uploader}
            handleRef={handleRef}
            onSubmitStep={(index) => {
              if (schema.settings.layout === "stepper" && index >= lastStep()) {
                setFormError("");
                setPhase("review");
              }
            }}
          />
          {schema.settings.layout === "stepper" ? null : (
            <div>
              <Button variant="contained" size="large" sx={{ minHeight: 48 }} onClick={goReview}>
                Review your application
              </Button>
            </div>
          )}
        </div>
      ) : null}

      {phase === "review" ? (
        <div className="flex flex-col gap-4">
          <p className="m-0 text-ink-2">
            Please read your answers once more. You can still go back and change anything.
          </p>
          <FormRenderer schema={schema} mode="readonly" value={answers} />
          <FormControlLabel
            control={
              <Checkbox
                checked={whatsapp}
                onChange={(e) => setWhatsapp(e.target.checked)}
                sx={{ p: "10px" }}
              />
            }
            label="You may also send me updates about this application on WhatsApp (optional)."
          />
          <Honeypot value={website} onChange={setWebsite} />
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <div className="flex flex-wrap gap-3">
            <Button
              variant="outlined"
              size="large"
              sx={{ minHeight: 48 }}
              onClick={() => {
                setFormError("");
                setPhase("form");
              }}
              disabled={submit.isPending}
            >
              Change my answers
            </Button>
            <Button
              variant="contained"
              size="large"
              sx={{ minHeight: 48 }}
              onClick={() => void send()}
              disabled={submit.isPending}
            >
              {submit.isPending ? "Submitting…" : "Submit application"}
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** `/careers/:company/jobs/:slug/apply`: email, code, the job's own form, review, submit. */
export default function ApplyPage() {
  const { company = "", slug = "" } = useParams();
  const companyQuery = useCompanyBranding(company);
  const jobQuery = usePublicJob(company, slug);

  if (jobQuery.isPending || companyQuery.isPending) return <LoadingScreen label="Loading form…" />;
  const back = (
    <Button component={Link} to={`/careers/${company}`} variant="contained" size="medium">
      See all jobs
    </Button>
  );
  if (jobQuery.isError) {
    const notFound = normalizeError(jobQuery.error).status === 404;
    return (
      <MessageScreen
        title={notFound ? "This job is not available" : "We could not load this form"}
        actions={back}
      >
        {notFound
          ? "It may have been removed, or the link is not correct."
          : "Please try again in a little while."}
      </MessageScreen>
    );
  }

  const job = jobQuery.data;
  const schema = job.formSchema as FormSchema | null;
  if (!job.acceptingApplications || !schema || !job.formToken) {
    return (
      <MessageScreen title="This job is not accepting applications" actions={back}>
        {job.notAcceptingMessage ?? "Applications for this job are closed."}
      </MessageScreen>
    );
  }
  return (
    <ApplyFlow
      job={job}
      schema={schema}
      formToken={job.formToken}
      company={company}
      refreshToken={() => void jobQuery.refetch()}
    />
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useRef, useState } from "react";
import { FormProvider, useForm, type FieldErrors } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  checkAvailability,
  useAdminCompanyOptions,
  useCreateCompany,
} from "@/api/hooks/adminCompanies";
import { useCurrentCompany } from "@/shared/auth/permissions";
import { focusFirstInvalid } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { DetailsStep } from "./DetailsStep";
import { EmailStep } from "./EmailStep";
import { MastersStep } from "./MastersStep";
import {
  buildPayload,
  chooseProblems,
  EMPTY_VALUES,
  initialMasterChoices,
  initialTemplateChoices,
  LAST_STEP,
  STEP_FIELDS,
  STEP_TITLES,
  stepOfServerField,
  wizardSchema,
  type MasterChoices,
  type PersonChoice,
  type TemplateChoices,
  type WizardValues,
} from "./model";
import { PeopleStep } from "./PeopleStep";

interface Props {
  open: boolean;
  onClose(): void;
}

/**
 * New company: four steps in one dialog, nothing is saved until Create. Steps 1 and 2 live in
 * react-hook-form (validated per step), steps 3 and 4 in plain state. Opened from Admin > Companies
 * and from the company selector. After Create the admin is taken into the new company's set-up.
 */
export default function NewCompanyWizard({ open, onClose }: Props) {
  return open ? <Wizard onClose={onClose} /> : null;
}

function messagesOf(errors: FieldErrors<WizardValues>): string[] {
  return Object.values(errors)
    .map((e) => (typeof e?.message === "string" ? e.message : ""))
    .filter(Boolean);
}

function Wizard({ onClose }: { onClose(): void }) {
  const titleId = useId();
  const navigate = useNavigate();
  const current = useCurrentCompany();
  const create = useCreateCompany();
  const companies = useAdminCompanyOptions();
  const [step, setStep] = useState(0);
  const [masters, setMasters] = useState<MasterChoices>(initialMasterChoices);
  const [templates, setTemplates] = useState<TemplateChoices>(initialTemplateChoices);
  const [people, setPeople] = useState<PersonChoice[]>([]);
  const [stepErrors, setStepErrors] = useState<Record<number, string[]>>({});
  const [checking, setChecking] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  // True from the press of Next on the last step until Create has answered: a double click (or
  // Ctrl+Enter held down) must not start a second create while the steps are re-validated.
  const submitting = useRef(false);

  const form = useForm<WizardValues>({
    resolver: zodResolver(wizardSchema),
    defaultValues: EMPTY_VALUES,
    mode: "onTouched",
  });

  // Each step change moves focus to its heading, which a screen reader then announces.
  useEffect(() => {
    headingRef.current?.focus();
  }, [step]);

  const setErrorsFor = (index: number, messages: string[]) =>
    setStepErrors((prev) => ({ ...prev, [index]: messages }));

  const busy = create.isPending || checking;

  const validateForm = async (index: 0 | 1): Promise<boolean> => {
    const fields = [...STEP_FIELDS[index]!];
    const ok = await form.trigger(fields);
    if (!ok) {
      setErrorsFor(index, messagesOf(form.formState.errors));
      focusFirstInvalid(form.formState.errors, form.setFocus);
      return false;
    }
    setErrorsFor(index, []);
    return true;
  };

  /** Step 1 also asks the server whether the web address and the code are free. */
  const checkTaken = async (): Promise<boolean> => {
    const { slug, code } = form.getValues();
    setChecking(true);
    try {
      const result = await checkAvailability({
        slug: slug.trim().toLowerCase(),
        code: code.trim().toUpperCase(),
      });
      const now = form.getValues();
      if (
        now.slug.trim().toLowerCase() !== slug.trim().toLowerCase() ||
        now.code.trim().toUpperCase() !== code.trim().toUpperCase()
      ) {
        // Edited while we were asking: that answer is about something else. Press Next again.
        return false;
      }
      const problems: string[] = [];
      if (result.slug && !result.slug.available) {
        const message = result.slug.message ?? "This web address cannot be used.";
        form.setError("slug", { type: "server", message });
        problems.push(message);
      }
      if (result.code && !result.code.available) {
        const message = result.code.message ?? "This short code cannot be used.";
        form.setError("code", { type: "server", message });
        problems.push(message);
      }
      if (problems.length > 0) {
        setErrorsFor(0, problems);
        focusFirstInvalid(form.formState.errors, form.setFocus);
        return false;
      }
      return true;
    } catch (e) {
      toastApiError(e, "Could not check the web address");
      return false;
    } finally {
      setChecking(false);
    }
  };

  const submit = () => {
    const payload = buildPayload(form.getValues(), masters, templates, people);
    create.mutate(payload, {
      onSuccess: (company) => {
        const noHr = company.warnings.includes("NO_HR_ADMIN");
        onClose();
        if (company.profileRefreshed === false) {
          // The company exists, but the profile could not be re-read, so its routes would answer
          // "no access" until the next poll. Send the admin to the list instead (a retry of
          // Create would only give a 409).
          toast.success(`${company.name} is created; open it from the list.`);
          void navigate("/admin/companies");
          return;
        }
        toast.success(
          `${company.name} is created. Finish its set-up: mail server, domain and sender.${
            noHr ? " No HR admin was added yet." : ""
          }`,
        );
        void navigate(`/c/${encodeURIComponent(company.slug)}/settings/smtp`);
      },
      onSettled: () => {
        submitting.current = false;
      },
      onError: (e) => {
        const error = normalizeError(e);
        const keys = Object.entries(error.fieldErrors);
        if (keys.length === 0) {
          toastApiError(e, "Could not create the company");
          setErrorsFor(LAST_STEP, [error.detail || error.title]);
          return;
        }
        const grouped: Record<number, string[]> = {};
        for (const [key, messages] of keys) {
          const at = stepOfServerField(key);
          grouped[at] = [...(grouped[at] ?? []), ...messages];
          if (at === 0 || at === 1) {
            const name =
              key === "allowedEmailDomains"
                ? "domains"
                : key === "allowedOrigins"
                  ? "origins"
                  : key;
            if (name in EMPTY_VALUES) {
              form.setError(name as keyof WizardValues, {
                type: "server",
                message: messages.join(" "),
              });
            }
          }
        }
        setStepErrors(grouped);
        setStep(Math.min(...Object.keys(grouped).map(Number)));
      },
    });
  };

  const next = async () => {
    if (busy || submitting.current) return;
    if (step === LAST_STEP) {
      submitting.current = true;
      let started = false;
      try {
        started = await createFromLastStep();
      } finally {
        // Create releases the guard itself when it answers.
        if (!started) submitting.current = false;
      }
      return;
    }
    if (step === 0) {
      if (!(await validateForm(0))) return;
      if (!(await checkTaken())) return;
      setStep(1);
    } else if (step === 1) {
      if (!(await validateForm(1))) return;
      setStep(2);
    } else if (step === 2) {
      const problems = chooseProblems(masters, templates, people, 2);
      setErrorsFor(2, problems);
      if (problems.length > 0) return;
      setStep(3);
    }
  };

  /** Re-validates every step, then sends Create. True once the request has been started. */
  const createFromLastStep = async (): Promise<boolean> => {
    // Steps 1 and 2 are checked again: an earlier server error may have reopened them.
    for (const index of [0, 1] as const) {
      if (!(await validateForm(index))) {
        setStep(index);
        return false;
      }
    }
    const problems = chooseProblems(masters, templates, people, 3);
    setErrorsFor(3, problems);
    if (problems.length > 0) return false;
    submit();
    return true;
  };

  const errorsHere = stepErrors[step] ?? [];
  const names = companies.data ?? [];

  return (
    <Dialog
      open
      onClose={busy ? undefined : onClose}
      maxWidth="md"
      fullWidth
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void next())}
    >
      <DialogTitle id={titleId}>New company</DialogTitle>
      <DialogContent>
        <nav aria-label="Steps" className="mb-3">
          <ol className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-sm">
            {STEP_TITLES.map((title, i) => (
              <li
                key={title}
                aria-current={i === step ? "step" : undefined}
                className={i === step ? "font-semibold text-ink-1" : "text-ink-3"}
              >
                {i + 1}. {title}
                {i < step ? <span className="sr-only"> (done)</span> : null}
              </li>
            ))}
          </ol>
        </nav>
        <h2 ref={headingRef} tabIndex={-1} className="m-0 mb-3 text-lg font-semibold outline-none">
          Step {step + 1} of {STEP_TITLES.length}: {STEP_TITLES[step]}
        </h2>
        {step < 2 && errorsHere.length > 0 ? (
          <Alert severity="error" role="alert" className="mb-3">
            <strong>Please fix this to continue:</strong>
            <ul className="m-0 pl-5">
              {errorsHere.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          </Alert>
        ) : null}
        <FormProvider {...form}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void next();
            }}
            noValidate
          >
            {step === 0 ? <DetailsStep /> : null}
            {step === 1 ? (
              <EmailStep
                companies={names}
                loading={companies.isLoading}
                currentSlug={current?.slug ?? null}
              />
            ) : null}
            {step === 2 ? (
              <MastersStep
                companies={names}
                loading={companies.isLoading}
                masters={masters}
                onMasters={setMasters}
                templates={templates}
                onTemplates={setTemplates}
                errors={errorsHere}
              />
            ) : null}
            {step === 3 ? (
              <div className="flex flex-col gap-3">
                <Alert severity="info" icon={false} role="note">
                  Creating <strong>{form.getValues("name")}</strong> (
                  {form.getValues("code").toUpperCase()}) at web address{" "}
                  <strong>{form.getValues("slug")}</strong>. The web address is permanent.
                </Alert>
                <PeopleStep people={people} onPeople={setPeople} errors={errorsHere} />
              </div>
            ) : null}
          </form>
        </FormProvider>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button
          onClick={() => {
            setStep((s) => Math.max(0, s - 1));
          }}
          disabled={busy || step === 0}
        >
          Back
        </Button>
        <Button variant="contained" onClick={() => void next()} disabled={busy}>
          {step === LAST_STEP
            ? create.isPending
              ? "Creating…"
              : "Create company"
            : checking
              ? "Checking…"
              : "Next"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

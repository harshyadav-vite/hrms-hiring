import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError, toastApiError } from "@/api/errors";
import {
  useSaveSmtp,
  useSmtpConfig,
  useTestSmtp,
  type SmtpConfigView,
  type TestPart,
} from "@/api/hooks/companies";
import { useCompany } from "@/shared/auth";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { SecretInput } from "../components/SecretInput";
import { SetupChecklistBanner } from "../components/SetupChecklistBanner";
import { TestChip } from "../components/TestChip";
import { smtpSchema, type SmtpValues } from "../schemas";

const SECURITY = [
  { value: "starttls", label: "STARTTLS" },
  { value: "ssl", label: "SSL/TLS" },
];
const SMTP_PORTS = ["25", "465", "587"].map((p) => ({ value: p, label: p }));
const IMAP_PORTS = ["143", "993"].map((p) => ({ value: p, label: p }));

function toValues(c: SmtpConfigView | undefined): SmtpValues {
  return {
    smtpHost: c?.smtp?.host ?? "",
    smtpPort: (c?.smtp ? String(c.smtp.port) : "587") as SmtpValues["smtpPort"],
    smtpSecurity: c?.smtp?.security ?? "starttls",
    smtpUsername: c?.smtp?.username ?? "",
    smtpPassword: "", // never pre-filled
    imapHost: c?.imap?.host ?? "",
    imapPort: (c?.imap ? String(c.imap.port) : "993") as SmtpValues["imapPort"],
    imapSecurity: c?.imap?.security ?? "ssl",
    imapUsername: c?.imap?.username ?? "",
    imapPassword: "", // never pre-filled
    imapSentFolder: c?.imap?.sentFolder ?? "Sent",
  };
}

function PartLine({ label, part }: { label: string; part: TestPart | null }) {
  if (!part) return null;
  return (
    <li className="flex flex-wrap items-center gap-2">
      <strong>{label}</strong>
      <TestChip ok={part.ok} />
      <span>{part.detail}</span>
    </li>
  );
}

export default function SmtpSettingsPage() {
  const { slug } = useCompany();
  const config = useSmtpConfig(slug);
  const save = useSaveSmtp(slug);
  const test = useTestSmtp(slug);
  const [formError, setFormError] = useState<string | null>(null);

  const form = useForm<SmtpValues>({
    resolver: zodResolver(smtpSchema),
    defaultValues: toValues(undefined),
  });
  useEffect(() => {
    if (config.data && !form.formState.isDirty) form.reset(toValues(config.data));
  }, [config.data, form]);

  const dirty = form.formState.isDirty;
  const view = config.data;

  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        const saved = await save.mutateAsync({
          smtp: {
            host: v.smtpHost,
            port: Number(v.smtpPort),
            security: v.smtpSecurity,
            username: v.smtpUsername,
            ...(v.smtpPassword ? { password: v.smtpPassword } : {}),
          },
          imap: {
            host: v.imapHost,
            port: Number(v.imapPort),
            security: v.imapSecurity,
            username: v.imapUsername,
            sentFolder: v.imapSentFolder,
            ...(v.imapPassword ? { password: v.imapPassword } : {}),
          },
          expectedUpdatedAt: view?.updatedAt ?? null,
        });
        form.reset(toValues(saved));
        toast.success("Mail server settings saved. Run the Test next.");
      } catch (e) {
        const error = normalizeError(e);
        const mapped: Record<string, string> = {
          "smtp.host": "smtpHost",
          "smtp.port": "smtpPort",
          "smtp.security": "smtpSecurity",
          "smtp.username": "smtpUsername",
          "smtp.password": "smtpPassword",
          "imap.host": "imapHost",
          "imap.port": "imapPort",
          "imap.security": "imapSecurity",
          "imap.username": "imapUsername",
          "imap.password": "imapPassword",
          "imap.sentFolder": "imapSentFolder",
        };
        let applied = false;
        Object.entries(error.fieldErrors).forEach(([k, msgs], i) => {
          const name = mapped[k];
          if (name && msgs.length) {
            form.setError(
              name as keyof SmtpValues,
              { type: "server", message: msgs.join(" ") },
              { shouldFocus: i === 0 },
            );
            applied = true;
          }
        });
        if (!applied && !applyFieldErrors(error, form.setError)) {
          setFormError(error.detail || error.title);
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const runTest = async () => {
    try {
      await test.mutateAsync();
      toast.success("The mail server test passed");
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "SMTP_TEST_FAILED") toast.error("The mail server test failed. See below.");
      else toastApiError(e, "Could not run the test");
    }
  };

  const last = view?.lastTest ?? null;
  const testBlockedReason = !view?.configured
    ? "Save the settings first"
    : dirty
      ? "Save your changes first"
      : null;

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <PageHeader
        title="Mail server"
        subtitle="SMTP sends the emails; IMAP keeps a copy in the Sent folder. Passwords are encrypted and never shown again."
      />
      <SetupChecklistBanner company={slug} />
      {config.isError ? (
        <Alert severity="error" role="alert">
          Could not load the mail server settings.
        </Alert>
      ) : null}
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-4">
        {formError ? (
          <Alert severity="error" role="alert">
            {formError}
          </Alert>
        ) : null}
        <fieldset className="m-0 flex min-w-0 flex-col gap-3 rounded-ui border border-line bg-surface p-4">
          <legend className="px-1 text-h3 font-semibold text-ink-1">Sending (SMTP)</legend>
          <TextField<SmtpValues>
            control={form.control}
            name="smtpHost"
            label="Server"
            required
            autoComplete="off"
            hint="For example smtp.gmail.com or mail.vdtc.co.in."
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField<SmtpValues>
              control={form.control}
              name="smtpPort"
              label="Port"
              options={SMTP_PORTS}
              required
            />
            <SelectField<SmtpValues>
              control={form.control}
              name="smtpSecurity"
              label="Security"
              options={SECURITY}
              required
            />
          </div>
          <TextField<SmtpValues>
            control={form.control}
            name="smtpUsername"
            label="Login name"
            autoComplete="off"
            hint="Usually the full email address of the mailbox."
          />
          <SecretInput<SmtpValues>
            control={form.control}
            name="smtpPassword"
            label="Password"
            isSet={view?.smtp?.passwordSet ?? false}
          />
        </fieldset>
        <fieldset className="m-0 flex min-w-0 flex-col gap-3 rounded-ui border border-line bg-surface p-4">
          <legend className="px-1 text-h3 font-semibold text-ink-1">Sent copy (IMAP)</legend>
          <TextField<SmtpValues>
            control={form.control}
            name="imapHost"
            label="Server"
            required
            autoComplete="off"
            hint="For example imap.gmail.com or mail.vdtc.co.in."
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField<SmtpValues>
              control={form.control}
              name="imapPort"
              label="Port"
              options={IMAP_PORTS}
              required
            />
            <SelectField<SmtpValues>
              control={form.control}
              name="imapSecurity"
              label="Security"
              options={SECURITY}
              required
            />
          </div>
          <TextField<SmtpValues>
            control={form.control}
            name="imapSentFolder"
            label="Sent folder"
            required
            hint='Usually "Sent". Gmail uses "[Gmail]/Sent Mail".'
          />
          <TextField<SmtpValues>
            control={form.control}
            name="imapUsername"
            label="Login name"
            autoComplete="off"
            hint="Leave empty to use the sending login."
          />
          <SecretInput<SmtpValues>
            control={form.control}
            name="imapPassword"
            label="Password"
            isSet={view?.imap?.passwordSet ?? false}
            hint="Leave empty to keep the saved password (or the sending password if none is saved)."
          />
        </fieldset>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="contained" disabled={save.isPending || !dirty}>
            {save.isPending ? "Saving…" : "Save mail server"}
          </Button>
          <Button
            variant="outlined"
            disabled={test.isPending || testBlockedReason !== null}
            onClick={() => void runTest()}
          >
            {test.isPending ? "Testing…" : "Test connection"}
          </Button>
          {testBlockedReason ? (
            <span className="text-sm text-ink-3">{testBlockedReason}.</span>
          ) : null}
        </div>
      </form>

      <section
        aria-labelledby="smtp-result"
        className="rounded-lg border border-line bg-surface p-4"
      >
        <h2 id="smtp-result" className="m-0 mb-2 text-base font-semibold">
          Last test
        </h2>
        {last ? (
          <div role="status">
            <p className="m-0 mb-2 flex flex-wrap items-center gap-2">
              <TestChip ok={last.ok} />
              <span className="text-ink-3">{formatDateTime(last.testedAt)}</span>
            </p>
            <ul className="m-0 flex list-none flex-col gap-1 p-0">
              <PartLine label="SMTP" part={last.smtp} />
              <PartLine label="IMAP" part={last.imap} />
            </ul>
          </div>
        ) : (
          <p className="m-0 text-ink-3">
            <TestChip ok={null} /> The settings have not been tested since they were last saved.
          </p>
        )}
      </section>
    </div>
  );
}

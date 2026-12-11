import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, FormControlLabel, Switch } from "@mui/material";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, FormProvider, useForm } from "react-hook-form";
import { applyFieldErrors } from "@/api/errors";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { useSaveJobSettings, type JobVisibility } from "@/api/hooks/jobs";
import { SelectField, TextField } from "@/shared/components/fields";
import { useBuilder, useReportStatus } from "../builder/BuilderContext";
import { useAutosave } from "../builder/useAutosave";
import {
  MAX_CONFIRMATION,
  settingsPatch,
  settingsSchema,
  toSettingsForm,
  type SettingsFormValues,
} from "../schemas";
import type { SectionProps } from "./DetailsSection";

export const VISIBILITY_OPTIONS: Array<{ value: JobVisibility; label: string }> = [
  { value: "public", label: "Public: listed on the careers page" },
  { value: "link_only", label: "Link only: not listed, anyone with the link can apply" },
  { value: "internal", label: "Internal: listed only to signed-in staff" },
];

/** The settings block of tab 6: default sender, visibility, one application per email, message. */
export default function SettingsSection({
  company,
  jobId,
  job,
  readOnly,
  onDirtyChange,
}: SectionProps) {
  const builder = useBuilder();
  const save = useSaveJobSettings(company, jobId);
  const form = useForm<SettingsFormValues>({
    resolver: zodResolver(settingsSchema),
    defaultValues: toSettingsForm(job),
    mode: "onChange",
  });
  const baseline = useRef<SettingsFormValues>(toSettingsForm(job));
  const stamp = useRef(job.updatedAt);
  stamp.current = job.updatedAt;
  const [, bump] = useState(0);

  const values = form.watch();
  const patch = settingsPatch(values, baseline.current);
  const dirty = Object.keys(patch).length > 0;

  const autosave = useAutosave({
    patch,
    enabled: !readOnly,
    valid: form.formState.isValid,
    send: async (p) => {
      const basis = form.getValues();
      try {
        await save.mutateAsync({ ...p, expectedUpdatedAt: stamp.current });
        const next = { ...baseline.current };
        for (const key of Object.keys(p) as Array<keyof SettingsFormValues>) {
          (next as Record<string, unknown>)[key] = basis[key];
        }
        baseline.current = next;
        bump((n) => n + 1);
      } catch (e) {
        applyFieldErrors(e, form.setError);
        throw e;
      }
    },
  });
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);
  useReportStatus("settings", {
    saving: autosave.saving,
    error: autosave.error ? autosave.error.detail || autosave.error.title : null,
    dirty,
  });

  const senders = useSenders(company);
  const senderOptions = useMemo(
    () => (senders.data ?? []).map((s) => ({ value: s.id, label: senderLabel(s) })),
    [senders.data],
  );
  const stale = autosave.error?.code === "STALE_WRITE";
  const problem =
    autosave.error && !stale && autosave.error.code !== "VALIDATION_ERROR" ? autosave.error : null;

  return (
    <FormProvider {...form}>
      <form
        noValidate
        aria-label="Settings"
        className="flex flex-col gap-4"
        onSubmit={(e) => e.preventDefault()}
      >
        {stale ? (
          <Alert
            severity="warning"
            role="alert"
            action={
              <Button color="inherit" size="small" onClick={() => builder.reloadJob()}>
                Load the latest
              </Button>
            }
          >
            Someone else changed this post while you were editing. Load the latest version and make
            your change again.
          </Alert>
        ) : null}
        {problem ? (
          <Alert severity="error" role="alert">
            {problem.detail || problem.title}
          </Alert>
        ) : null}
        <SelectField<SettingsFormValues>
          name="defaultSenderId"
          label="Default sender"
          options={senderOptions}
          placeholder="Use the company default"
          disabled={readOnly}
          hint="Emails about this job go out from this address. Only approved company addresses are listed."
        />
        <SelectField<SettingsFormValues>
          name="visibility"
          label="Visibility"
          options={VISIBILITY_OPTIONS}
          disabled={readOnly}
        />
        <div>
          <Controller
            control={form.control}
            name="oneApplicationPerEmail"
            render={({ field }) => (
              <FormControlLabel
                control={
                  <Switch
                    checked={field.value}
                    onChange={(e) => field.onChange(e.target.checked)}
                    disabled={readOnly}
                  />
                }
                label="One application per email address"
              />
            )}
          />
          <p className="m-0 text-xs text-ink-3">
            On by default. Turn it off only if the same person may apply to this job more than once.
          </p>
        </div>
        <TextField<SettingsFormValues>
          name="confirmationMessage"
          label="Confirmation message"
          multiline
          rows={4}
          maxLength={MAX_CONFIRMATION}
          disabled={readOnly}
          hint="Shown to candidates after they apply. Leave empty to use the standard message."
        />
      </form>
    </FormProvider>
  );
}

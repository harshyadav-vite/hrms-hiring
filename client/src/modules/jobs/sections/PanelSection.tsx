import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button } from "@mui/material";
import { useEffect, useMemo, useRef, useState } from "react";
import { FormProvider, useFieldArray, useForm } from "react-hook-form";
import { applyFieldErrors } from "@/api/errors";
import { useCompanyPeople, useSaveJobPanel } from "@/api/hooks/jobs";
import { Icon, IconAction } from "@/shared/components/feedback/Icon";
import { TextField } from "@/shared/components/fields";
import { useBuilder, useReportStatus } from "../builder/BuilderContext";
import { useAutosave } from "../builder/useAutosave";
import { MultiSelect, type PickOption } from "../components/MultiSelect";
import {
  MAX_ROUND_NAME,
  MAX_ROUNDS,
  MIN_PANEL,
  panelPayload,
  panelSchema,
  toPanelForm,
  type PanelFormValues,
} from "../schemas";
import type { SectionProps } from "./DetailsSection";

/** Tab 4: panel (two or more people), score scale and rounds. Autosaves once the form is valid. */
export default function PanelSection({
  company,
  jobId,
  job,
  readOnly,
  onDirtyChange,
}: SectionProps) {
  const builder = useBuilder();
  const save = useSaveJobPanel(company, jobId);
  const form = useForm<PanelFormValues>({
    resolver: zodResolver(panelSchema),
    defaultValues: toPanelForm(job),
    mode: "onChange",
  });
  const rounds = useFieldArray({ control: form.control, name: "rounds" });
  const baseline = useRef(panelPayload(toPanelForm(job)));
  const stamp = useRef(job.updatedAt);
  stamp.current = job.updatedAt;
  const [, bump] = useState(0);

  const values = form.watch();
  const payload = panelPayload(values);
  const changed = JSON.stringify(payload) !== JSON.stringify(baseline.current);
  const patch = changed ? payload : {};

  const autosave = useAutosave({
    patch,
    enabled: !readOnly,
    valid: form.formState.isValid,
    send: async (p) => {
      try {
        await save.mutateAsync({
          ...(p as ReturnType<typeof panelPayload>),
          expectedUpdatedAt: stamp.current,
        });
        baseline.current = p as ReturnType<typeof panelPayload>;
        bump((n) => n + 1);
      } catch (e) {
        applyFieldErrors(e, form.setError);
        throw e;
      }
    },
  });
  useEffect(() => onDirtyChange(changed), [changed, onDirtyChange]);
  useReportStatus("panel", {
    saving: autosave.saving,
    error: autosave.error ? autosave.error.detail || autosave.error.title : null,
    dirty: changed,
  });

  const people = useCompanyPeople(company, !readOnly);
  const options: PickOption[] = useMemo(() => {
    const map = new Map<string, string>(job.panel.map((p) => [p.id, p.fullName]));
    for (const p of people.data ?? []) map.set(p.id, `${p.fullName} (${p.email})`);
    return [...map].map(([id, label]) => ({ id, label }));
  }, [people.data, job.panel]);

  const stale = autosave.error?.code === "STALE_WRITE";
  const problem =
    autosave.error && !stale && autosave.error.code !== "VALIDATION_ERROR" ? autosave.error : null;
  const roundsError =
    form.formState.errors.rounds?.message ?? form.formState.errors.rounds?.root?.message;

  return (
    <FormProvider {...form}>
      <form
        noValidate
        aria-label="Panel and scoring"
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
        <MultiSelect<PanelFormValues>
          name="panelIds"
          label="Panel members"
          required
          options={options}
          loading={people.isLoading}
          disabled={readOnly}
          placeholder="Add a person"
          hint={`At least ${MIN_PANEL} people. Anyone on the panel can interview and score any candidate.`}
        />
        <TextField<PanelFormValues>
          name="scoreMax"
          label="Score scale (maximum score)"
          required
          inputMode="decimal"
          maxLength={6}
          disabled={readOnly}
          hint="Panel scores are out of this number. The default is 10; use 5 or 100 if you prefer."
          className="flex max-w-xs flex-col gap-1"
        />
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-1 text-sm font-medium text-ink-2">Interview rounds</legend>
          <p className="m-0 text-xs text-ink-3">
            One round by default. Add more, for example Technical and Partner. A round that already
            has interviews cannot be removed.
          </p>
          <ol className="m-0 flex list-none flex-col gap-2 p-0">
            {rounds.fields.map((row, index) => (
              <li key={row.id} className="flex items-end gap-2">
                <TextField<PanelFormValues>
                  name={`rounds.${index}.name`}
                  label={`Round ${index + 1} name`}
                  maxLength={MAX_ROUND_NAME}
                  disabled={readOnly}
                  className="flex min-w-0 flex-1 flex-col gap-1"
                />
                {readOnly ? null : (
                  <div className="flex items-center pb-1">
                    <IconAction
                      icon="ArrowUp"
                      label={`Move round ${index + 1} up`}
                      disabled={index === 0}
                      onClick={() => rounds.move(index, index - 1)}
                    />
                    <IconAction
                      icon="ArrowDown"
                      label={`Move round ${index + 1} down`}
                      disabled={index === rounds.fields.length - 1}
                      onClick={() => rounds.move(index, index + 1)}
                    />
                    <IconAction
                      icon="Trash2"
                      label={`Remove round ${index + 1}`}
                      disabled={rounds.fields.length <= 1}
                      onClick={() => rounds.remove(index)}
                    />
                  </div>
                )}
              </li>
            ))}
          </ol>
          {roundsError ? (
            <p role="alert" className="m-0 text-xs text-danger">
              {roundsError}
            </p>
          ) : null}
          {readOnly ? null : (
            <div>
              <Button
                variant="outlined"
                startIcon={<Icon name="Plus" size={15} decorative />}
                disabled={rounds.fields.length >= MAX_ROUNDS}
                onClick={() => rounds.append({ name: "" }, { shouldFocus: true })}
              >
                Add a round
              </Button>
            </div>
          )}
        </fieldset>
      </form>
    </FormProvider>
  );
}

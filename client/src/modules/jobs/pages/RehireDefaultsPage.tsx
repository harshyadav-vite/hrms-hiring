import {
  Alert,
  Button,
  FormControl,
  FormControlLabel,
  FormLabel,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useEffect, useId, useRef, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  useCreateStandardRehireForm,
  useRehireDefaults,
  useSaveRehireDefaults,
  type JobVisibility,
  type RehireDefaults,
} from "@/api/hooks/jobs";
import { useCompany } from "@/shared/auth";
import { SelectField } from "@/shared/components/fields";
import { PageHeader } from "@/shared/components/PageHeader";
import { VISIBILITY_OPTIONS } from "../sections/SettingsSection";

interface Values {
  stageTemplateId: string;
  formTemplateId: string;
  visibility: JobVisibility;
}

const toValues = (d: RehireDefaults): Values => ({
  stageTemplateId: d.stageTemplate?.id ?? "",
  formTemplateId: d.formTemplate?.id ?? "",
  visibility: d.visibility,
});

/**
 * /c/:company/settings/rehire-defaults (jobs.defaults.manage): what a job made from a rehire
 * requisition starts with. Every value can still be changed on the job itself.
 */
export default function RehireDefaultsPage() {
  const { slug } = useCompany();
  const query = useRehireDefaults(slug);
  const save = useSaveRehireDefaults(slug);
  const standard = useCreateStandardRehireForm(slug);
  const visibilityLabelId = useId();
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<Values>({
    defaultValues: { stageTemplateId: "", formTemplateId: "", visibility: "link_only" },
  });
  const { reset, setValue } = form;
  const data = query.data;
  // Fill the form once, when the page first loads. Later answers (a save, the standard form) set
  // only what they changed, so unsaved choices in the other fields are kept.
  const filled = useRef(false);
  useEffect(() => {
    if (data && !filled.current) {
      filled.current = true;
      reset(toValues(data));
    }
  }, [data, reset]);

  const visibility = form.watch("visibility");

  const submit = form.handleSubmit(async (values) => {
    setProblem(null);
    try {
      const saved = await save.mutateAsync({
        stageTemplateId: values.stageTemplateId || null,
        formTemplateId: values.formTemplateId || null,
        visibility: values.visibility,
        ...(data ? { expectedUpdatedAt: data.updatedAt } : {}),
      });
      reset(toValues(saved));
      toast.success("Rehire defaults saved");
    } catch (e) {
      const err = normalizeError(e);
      setProblem(err.detail || err.title);
    }
  });

  const makeStandard = async () => {
    try {
      const updated = await standard.mutateAsync();
      // Only the form choice changes: the stage template and visibility may hold unsaved edits.
      setValue("formTemplateId", updated.formTemplate?.id ?? "", { shouldDirty: true });
      toast.success("The short form is ready and selected");
    } catch (e) {
      toastApiError(e);
    }
  };

  return (
    <>
      <PageHeader
        title="Rehire defaults"
        subtitle="What a new job starts with when it is made from a rehire requisition"
        breadcrumbs={[{ label: "Setup" }, { label: "Rehire defaults" }]}
      />
      <div className="mx-auto flex max-w-2xl flex-col gap-4">
        <p className="m-0 text-sm text-ink-2">
          These are only starting points. The HR user can change every one of them on the job.
        </p>
        {query.isError ? (
          <Alert severity="error" role="alert">
            Could not load the rehire defaults. Reload the page to try again.
          </Alert>
        ) : null}
        {problem ? (
          <Alert severity="error" role="alert">
            {problem}
          </Alert>
        ) : null}
        {data ? (
          <FormProvider {...form}>
            <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-4">
              <SelectField<Values>
                name="stageTemplateId"
                label="Stage template"
                placeholder="Use the company default pipeline"
                options={data.options.stageTemplates.map((t) => ({ value: t.id, label: t.name }))}
                hint="The pipeline stages a rehire job starts with."
              />
              <div className="flex flex-col gap-2">
                <SelectField<Values>
                  name="formTemplateId"
                  label="Application form"
                  placeholder="Use the standard application form"
                  options={data.options.formTemplates.map((t) => ({ value: t.id, label: t.name }))}
                  hint="A shorter form for returning employees."
                />
                <div>
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => void makeStandard()}
                    disabled={standard.isPending}
                  >
                    {standard.isPending ? "Creating…" : "Create a standard short form"}
                  </Button>
                </div>
              </div>
              <FormControl>
                <FormLabel id={visibilityLabelId}>Visibility</FormLabel>
                <RadioGroup
                  aria-labelledby={visibilityLabelId}
                  value={visibility}
                  onChange={(e) => form.setValue("visibility", e.target.value as JobVisibility)}
                >
                  {VISIBILITY_OPTIONS.map((o) => (
                    <FormControlLabel
                      key={o.value}
                      value={o.value}
                      control={<Radio />}
                      label={o.label}
                    />
                  ))}
                </RadioGroup>
              </FormControl>
              <Alert severity="info">Rehire jobs get no test set unless you add one.</Alert>
              <div>
                <Button type="submit" variant="contained" disabled={save.isPending}>
                  {save.isPending ? "Saving…" : "Save"}
                </Button>
              </div>
            </form>
          </FormProvider>
        ) : query.isError ? null : (
          <p className="m-0 text-sm text-ink-3">Loading the rehire defaults…</p>
        )}
      </div>
    </>
  );
}

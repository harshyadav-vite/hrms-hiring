import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, FormControlLabel, Switch } from "@mui/material";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, FormProvider, useForm, type FieldErrors } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors } from "@/api/errors";
import {
  useCompanyPeople,
  useEligibleRequisitions,
  useSaveJobDetails,
  type JobDetail,
  type JobDetailsChange,
} from "@/api/hooks/jobs";
import { useSkillSuggestions } from "@/api/hooks/masterLists";
import { useMasterOptions } from "@/api/hooks/masters";
import {
  DateField,
  ExperienceField,
  MoneyField,
  SelectField,
  TextField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { richTextProblem } from "@/shared/components/rich-text/limits";
import { RichTextField } from "@/shared/components/rich-text/RichTextField";
import { useConfirm } from "@/shared/components/confirm";
import { usePermission } from "@/shared/auth";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { useReportBlocking } from "@/shared/hooks/useReportBlocking";
import { FieldGroup } from "@/shared/components/layout-kit";
import { EMPTY, formatDateLong } from "@/shared/utils/format";
import { useBuilder, useReportStatus, type PreviewDraft } from "../builder/BuilderContext";
import { useAutosave } from "../builder/useAutosave";
import { ChipsField } from "../components/ChipsField";
import { MultiSelect, type PickOption } from "../components/MultiSelect";
import {
  MAX_OPENINGS,
  MAX_TITLE,
  RE_REVIEW_KEYS,
  detailsPatch,
  detailsSchema,
  gatedChanges,
  toDetailsForm,
  type DetailsFormValues,
} from "../schemas";

export interface SectionProps {
  company: string;
  jobId: string;
  job: JobDetail;
  readOnly: boolean;
  onDirtyChange(dirty: boolean): void;
  onBlockingChange?(reason: string | null): void;
}

/** Same tidy-up as the server (masters/services.py `_tidy`): one space, trimmed; compared ignoring case. */
const skillKey = (text: string) => text.replace(/\s+/g, " ").trim().toLowerCase();

/** Tab 1. Drafts autosave; on an approved, published or paused post the changes that need a new
 * review (title, description, salary) wait for an explicit "Save and send back to review". */
export default function DetailsSection({ company, jobId, job, readOnly, onDirtyChange, onBlockingChange }: SectionProps) {
  const confirm = useConfirm();
  const builder = useBuilder();
  const isDraft = job.state === "draft";
  const save = useSaveJobDetails(company, jobId);
  const form = useForm<DetailsFormValues>({
    resolver: zodResolver(detailsSchema),
    defaultValues: toDetailsForm(job),
    mode: "onChange",
  });
  const baseline = useRef<DetailsFormValues>(toDetailsForm(job));
  const [, bump] = useState(0);
  const stamp = useRef(job.updatedAt);
  stamp.current = job.updatedAt;

  const values = form.watch();
  const fullPatch = useMemo(() => detailsPatch(values, baseline.current), [values]);
  const gatedLabels = isDraft ? [] : gatedChanges(values, baseline.current);
  const safePatch = useMemo(() => {
    if (isDraft) return fullPatch;
    const copy: JobDetailsChange = { ...fullPatch };
    for (const key of RE_REVIEW_KEYS) delete copy[key];
    return copy;
  }, [fullPatch, isDraft]);
  // The resolver answers a moment after a keystroke; the rich-text limits are known at once, so an
  // over-long text is never sent in that moment.
  const textsOk = [values.description, values.responsibilities, values.requirements].every(
    (text) => richTextProblem(text) === null,
  );
  const valid = form.formState.isValid && textsOk;

  // Moves the baseline to what was sent, then lets the form adopt what the server normalised.
  const commit = async (patch: JobDetailsChange) => {
    const basis = form.getValues();
    try {
      const result = await save.mutateAsync({ ...patch, expectedUpdatedAt: stamp.current });
      stamp.current = result.updatedAt; // the next request must not wait for a re-render to know it
      const next = { ...baseline.current };
      for (const key of Object.keys(patch) as Array<keyof DetailsFormValues>) {
        (next as Record<string, unknown>)[key] = basis[key];
      }
      const served = toDetailsForm(result);
      if (JSON.stringify(form.getValues().skills) === JSON.stringify(basis.skills)) {
        next.skills = served.skills;
        form.setValue("skills", served.skills, { shouldDirty: false });
      }
      baseline.current = next;
      bump((n) => n + 1);
      return result;
    } catch (e) {
      applyFieldErrors(e, form.setError);
      throw e;
    }
  };

  const autosave = useAutosave({
    patch: safePatch,
    enabled: !readOnly,
    valid,
    send: async (patch) => {
      await commit(patch);
    },
  });

  const [explicitSaving, setExplicitSaving] = useState(false);
  const dirty = Object.keys(fullPatch).length > 0;
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);
  useReportStatus("details", {
    saving: autosave.saving || explicitSaving,
    error: autosave.error ? autosave.error.detail || autosave.error.title : null,
    dirty,
  });
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  // Stores every pending change, gated ones included. True when it went through.
  // Autosave is held while it runs, so it can neither race this request nor re-send its part after it.
  const persistGated = (): Promise<boolean> =>
    autosave.runExclusive(async () => {
      setExplicitSaving(true);
      try {
        // Read after any autosave already on its way has finished, so nothing sent twice.
        const patchNow = detailsPatch(form.getValues(), baseline.current);
        if (Object.keys(patchNow).length > 0) await commit(patchNow);
        toast.success("Saved. The post is back in review.");
        return true;
      } catch {
        /* the field errors and the banner show what went wrong */
        return false;
      } finally {
        setExplicitSaving(false);
      }
    });

  // A save that cannot start must say why: the field shows its message, and this toast tells the user
  // where to look (the button that was pressed may be far from the invalid field).
  const onInvalid = (errors: FieldErrors<DetailsFormValues>) => {
    focusFirstInvalid(errors, form.setFocus);
    toast.error("This post cannot be saved yet. Fix the fields marked with an error, then save again.");
  };

  const saveGated = async () => {
    const ok = await confirm({
      title: `Save changes to "${job.title}"?`,
      body: `Changing the ${gatedLabels.join(", ")} sends this post back to review. It comes off the careers page until an HR admin approves it and it is published again.`,
      confirmLabel: "Save and send back to review",
      tone: "danger",
    });
    if (!ok) return;
    await persistGated();
  };

  // Leaving the tab would lose the gated edits: tell the builder, and let its prompt save them (the
  // prompt itself explains the review step, so this path does not ask a second time).
  useReportBlocking(
    onBlockingChange,
    gatedLabels.length > 0 && !readOnly
      ? `Changes to the ${gatedLabels.join(", ")} need a new review and are not saved yet.`
      : null,
  );
  const leaveSave = useRef<() => Promise<boolean>>(() => Promise.resolve(false));
  leaveSave.current = async () => {
    if (!(await form.trigger())) {
      onInvalid(form.formState.errors);
      return false;
    }
    return persistGated();
  };
  const { registerBlockingSave } = builder;
  useEffect(() => {
    registerBlockingSave("details", () => leaveSave.current());
    return () => registerBlockingSave("details", null);
  }, [registerBlockingSave]);

  // --- options ---
  const canPick = !readOnly;
  // Skills: suggestions from the master (server search, debounced); free typing stays allowed and a
  // chip that is not in the active list shows a quiet "new" marker. Jobs keep plain strings.
  const [skillSearch, setSkillSearch] = useState("");
  const canReadSkills = usePermission("masters.view") && !readOnly;
  const skillSuggestions = useSkillSuggestions(company, useDebounce(skillSearch, 300), 20, {
    enabled: canReadSkills,
  });
  const skillMaster = useMasterOptions(company, "skills", { enabled: canReadSkills });
  const listedSkills = useMemo(
    () => (skillMaster.data ? new Set(skillMaster.data.map((s) => skillKey(s.label))) : null),
    [skillMaster.data],
  );
  const locations = useMasterOptions(company, "locations");
  const employmentTypes = useMasterOptions(company, "employment-types");
  const people = useCompanyPeople(company, canPick);
  const eligible = useEligibleRequisitions(company, canPick && isDraft);

  const locationOptions: PickOption[] = useMemo(() => {
    const map = new Map<string, string>(job.locations.map((l) => [l.id, l.name]));
    for (const o of locations.data ?? []) map.set(o.id, o.label);
    return [...map].map(([id, label]) => ({ id, label }));
  }, [locations.data, job.locations]);
  const typeOptions = useMemo(() => {
    const map = new Map<string, string>();
    if (job.employmentType) map.set(job.employmentType.id, job.employmentType.name);
    for (const o of employmentTypes.data ?? []) map.set(o.id, o.label);
    return [...map].map(([value, label]) => ({ value, label }));
  }, [employmentTypes.data, job.employmentType]);
  const personOptions: PickOption[] = useMemo(() => {
    const map = new Map<string, string>();
    for (const p of [job.hiringManager, ...job.recruiters]) if (p) map.set(p.id, p.fullName);
    for (const p of people.data ?? []) map.set(p.id, `${p.fullName} (${p.email})`);
    return [...map].map(([id, label]) => ({ id, label }));
  }, [people.data, job.hiringManager, job.recruiters]);
  const requisitionOptions = useMemo(() => {
    const map = new Map<string, string>();
    if (job.requisition) {
      map.set(job.requisition.id, `${job.requisition.number ?? "Requisition"} · ${job.requisition.roleTitle}`);
    }
    for (const r of eligible.data ?? []) {
      map.set(r.id, `${r.number ?? "Requisition"} · ${r.roleTitle} · ${r.departmentName} · ${r.remaining} of ${r.openings} openings free`);
    }
    return [...map].map(([value, label]) => ({ value, label }));
  }, [eligible.data, job.requisition]);

  // --- live preview ---
  const { setDraft } = builder;
  const locationNames = useMemo(() => {
    const byId = new Map(locationOptions.map((o) => [o.id, o.label]));
    return values.locationIds.map((id) => byId.get(id) ?? id);
  }, [locationOptions, values.locationIds]);
  const typeName = typeOptions.find((t) => t.value === values.employmentTypeId)?.label ?? "";
  const draftKey = JSON.stringify([values, locationNames, typeName]);
  useEffect(() => {
    const draft: PreviewDraft = {
      title: values.title,
      locations: locationNames,
      employmentType: typeName,
      expMin: values.expMin,
      expMax: values.expMax,
      openings: /^\d+$/.test(values.openings.trim()) ? Number(values.openings.trim()) : null,
      salaryMin: values.salaryMin,
      salaryMax: values.salaryMax,
      showSalary: values.showSalary,
      description: values.description,
      responsibilities: values.responsibilities,
      requirements: values.requirements,
      skills: values.skills,
      closingDate: values.closingDate,
    };
    setDraft(draft);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- draftKey stands for its inputs
  }, [draftKey, setDraft]);
  useEffect(() => () => setDraft(null), [setDraft]);

  const ro = readOnly;
  const stale = autosave.error?.code === "STALE_WRITE";
  const problem = autosave.error && !stale ? autosave.error : null;

  return (
    <FormProvider {...form}>
      <form
        noValidate
        aria-label="Job details"
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          void form.handleSubmit(
            () => (gatedLabels.length > 0 ? saveGated() : void autosave.flush()),
            onInvalid,
          )();
        }}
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
            Someone else changed this post while you were editing. Your recent edits were not saved.
            Load the latest version, then make them again.
          </Alert>
        ) : null}
        {problem && problem.code !== "VALIDATION_ERROR" ? (
          <Alert severity="error" role="alert">
            {problem.detail || problem.title}
          </Alert>
        ) : null}
        {gatedLabels.length > 0 && !ro ? (
          <Alert
            severity="info"
            action={
              <Button
                color="inherit"
                size="small"
                onClick={() => void form.handleSubmit(saveGated, onInvalid)()}
                disabled={explicitSaving || autosave.saving}
              >
                Save and send back to review
              </Button>
            }
          >
            Changing the {gatedLabels.join(", ")} sends this post back to review. Nothing is saved until
            you confirm.
          </Alert>
        ) : null}

        <FieldGroup title="The role">
            <TextField<DetailsFormValues>
              name="title"
              label="Job title"
              required
              maxLength={MAX_TITLE}
              disabled={ro}
              className="flex flex-col gap-1 md:col-span-2"
            />
            {isDraft || !job.requisition ? (
              <SelectField<DetailsFormValues>
                name="requisitionId"
                label="Requisition"
                required
                options={requisitionOptions}
                placeholder="Choose an approved requisition"
                disabled={ro || !isDraft}
                hint="Only approved requisitions with free openings are listed."
              />
            ) : (
              <div className="flex flex-col gap-1">
                <span className="text-sm font-medium text-ink-2">Requisition</span>
                <span className="text-sm text-ink-1">
                  {job.requisition.number ?? EMPTY} · {job.requisition.roleTitle}
                </span>
              </div>
            )}
            <div className="flex flex-col gap-1">
              <span className="text-sm font-medium text-ink-2">Department</span>
              <span className="text-sm text-ink-1">{job.department.name}</span>
              <span className="text-xs text-ink-3">Taken from the requisition.</span>
            </div>
            <MultiSelect<DetailsFormValues>
              name="locationIds"
              label="Locations"
              options={locationOptions}
              loading={locations.isLoading}
              disabled={ro}
              placeholder="Add a location"
            />
            <SelectField<DetailsFormValues>
              name="employmentTypeId"
              label="Employment type"
              options={typeOptions}
              placeholder="Not set"
              disabled={ro}
            />
            <ExperienceField<DetailsFormValues> name="expMin" label="Minimum experience" disabled={ro} />
            <ExperienceField<DetailsFormValues>
              name="expMax"
              label="Maximum experience"
              hint="Leave empty for no upper limit"
              disabled={ro}
            />
            <TextField<DetailsFormValues>
              name="openings"
              label="Openings"
              required
              inputMode="numeric"
              maxLength={String(MAX_OPENINGS).length}
              disabled={ro}
              hint={
                job.requisition
                  ? `At most the openings still free on ${job.requisition.number ?? "the requisition"}.`
                  : "Pick a requisition first; its openings cap this number."
              }
            />
            <DateField<DetailsFormValues>
              name="closingDate"
              label="Closing date"
              disabled={ro}
              hint="DD-MM-YYYY. The post closes at 11:59 PM IST on this date."
            />
        </FieldGroup>
        <FieldGroup title="Salary">
            <MoneyField<DetailsFormValues> name="salaryMin" label="Salary from (₹ per year)" disabled={ro} />
            <MoneyField<DetailsFormValues> name="salaryMax" label="Salary up to (₹ per year)" disabled={ro} />
            <div className="md:col-span-2">
              <Controller
                control={form.control}
                name="showSalary"
                render={({ field }) => (
                  <FormControlLabel
                    control={
                      <Switch
                        checked={field.value}
                        onChange={(e) => field.onChange(e.target.checked)}
                        disabled={ro}
                      />
                    }
                    label="Show the salary range to candidates"
                  />
                )}
              />
              <p className="m-0 text-xs text-ink-3">Off by default. The range stays internal while this is off.</p>
            </div>
        </FieldGroup>
        <FieldGroup title="What candidates read" columns={1}>
            <RichTextField<DetailsFormValues>
              name="description"
              label="Description"
              readOnly={ro}
              className="flex flex-col gap-1 md:col-span-2"
            />
            <RichTextField<DetailsFormValues>
              name="responsibilities"
              label="Responsibilities"
              readOnly={ro}
              className="flex flex-col gap-1 md:col-span-2"
            />
            <RichTextField<DetailsFormValues>
              name="requirements"
              label="Requirements"
              readOnly={ro}
              className="flex flex-col gap-1 md:col-span-2"
            />
            <ChipsField<DetailsFormValues>
              name="skills"
              label="Skills"
              hint="Type a skill and press Enter, or pick one from the list. Skills not in the list are kept and shown to HR to add."
              suggestions={skillSuggestions.data ?? []}
              onSearch={setSkillSearch}
              isNew={listedSkills ? (skill) => !listedSkills.has(skillKey(skill)) : undefined}
              disabled={ro}
              className="flex flex-col gap-1 md:col-span-2"
            />
        </FieldGroup>
        <FieldGroup title="People">
            <SelectField<DetailsFormValues>
              name="hiringManagerId"
              label="Hiring manager"
              options={personOptions.map((p) => ({ value: p.id, label: p.label }))}
              placeholder="Not set"
              disabled={ro}
            />
            <MultiSelect<DetailsFormValues>
              name="recruiterIds"
              label="Recruiters"
              options={personOptions}
              loading={people.isLoading}
              disabled={ro}
              placeholder="Add a recruiter"
            />
        </FieldGroup>
        <FieldGroup title="Public link" columns={1}>
            <TextField<DetailsFormValues>
              name="slug"
              label="Link name"
              disabled={ro || !isDraft}
              className="flex flex-col gap-1 md:col-span-2"
              hint={
                isDraft
                  ? `Shown in the public link: ${job.publicUrl.replace(/[^/]+$/, "")}<link name>. Can be changed only while the post is a draft.`
                  : "The link is fixed once the post leaves draft."
              }
            />
        </FieldGroup>
        {job.closingAt ? (
          <p className="m-0 text-xs text-ink-3">
            Closes on {formatDateLong(job.closingAt)} at 11:59 PM IST.
          </p>
        ) : null}
      </form>
    </FormProvider>
  );
}

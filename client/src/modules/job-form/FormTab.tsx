import { Alert, Button } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  downloadQuestionTemplate,
  fetchFormDraft,
  formDraftKey,
  listFormTemplates,
  loadFormTemplate,
  parseQuestionFile,
  saveFormDraft,
  saveFormTemplate,
  useFormDraft,
  usePublishForm,
  type FormDraft,
} from "@/api/hooks/forms";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { FormBuilder } from "@/form-engine/builder";
import type { FormSchema } from "@/form-engine/schema";
import { Icon } from "@/shared/components/feedback/Icon";
import { LoadingScreen } from "@/shared/components/feedback";
import { useConfirm } from "@/shared/components/confirm";
import { usePermission } from "@/shared/auth";
import { AnswerListsProvider } from "./AnswerListsProvider";
import { FormPreview } from "./FormPreview";
import { liveKey, useLiveSchemas } from "./liveSchema";
import { SaveIndicator } from "./SaveIndicator";
import { useReportBlocking } from "@/shared/hooks/useReportBlocking";
import { useAutosave } from "./useAutosave";

/** Tab 2, "Application form" (public): the builder on the job's draft, autosave, publish. */
export function FormTab(props: JobBuilderSectionProps) {
  const { company, jobId } = props;
  const draft = useFormDraft(company, jobId);
  if (draft.isPending) return <LoadingScreen label="Loading the application form…" />;
  if (draft.isError) {
    return (
      <Alert
        severity="error"
        action={
          <Button color="inherit" size="small" onClick={() => void draft.refetch()}>
            Try again
          </Button>
        }
      >
        {draft.error.detail || "We could not load the application form."}
      </Alert>
    );
  }
  return <FormEditor {...props} initial={draft.data} />;
}

function declarationLabelOf(schema: FormSchema): string | undefined {
  for (const s of schema.sections)
    for (const q of s.items) if (q.system === "declaration") return q.label;
  return undefined;
}

function withDeclarationLabel(schema: FormSchema, label: string | undefined): FormSchema {
  if (label === undefined) return schema;
  let changed = false;
  const sections = schema.sections.map((s) => ({
    ...s,
    items: s.items.map((q) => {
      if (q.system !== "declaration" || q.label === label) return q;
      changed = true;
      return { ...q, label };
    }),
  }));
  return changed ? { ...schema, sections } : schema;
}

function errorOf(e: unknown, fallback: string): Error {
  const err = normalizeError(e);
  return new Error(err.detail || err.title || fallback);
}

function FormEditor({
  company,
  jobId,
  readOnly,
  onDirtyChange,
  onBlockingChange,
  initial,
}: JobBuilderSectionProps & { initial: FormDraft }) {
  const qc = useQueryClient();
  const confirm = useConfirm();
  const canSaveTemplates = usePermission("forms.templates.manage");
  const publish = usePublishForm(company, jobId);
  const live = useLiveSchemas.getState();
  const key = liveKey("application", jobId);
  const mounted = useRef(false);
  // Every write after mount goes through here: a save or a builder change that lands after unmount
  // must not bring back an entry the unmount cleared (the next mount would preview stale edits).
  const setLive = (schema: FormSchema) => {
    if (mounted.current) live.set(key, schema);
  };

  const [meta, setMeta] = useState<FormDraft>(initial);
  const metaRef = useRef(meta);
  metaRef.current = meta;
  const [value, setValue] = useState<FormSchema>(initial.schema);
  const [epoch, setEpoch] = useState(0); // remounts the builder after a reload

  useEffect(() => {
    mounted.current = true;
    live.set(key, initial.schema);
    return () => {
      mounted.current = false; // a save that finishes after this must not bring the entry back
      live.clear(key);
    };
    // only on mount / unmount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const autosave = useAutosave<FormSchema, FormDraft>({
    initialVersion: initial.updatedAt,
    save: (schema, version) =>
      saveFormDraft(company, jobId, { schema, expectedUpdatedAt: version }),
    versionOf: (r) => r.updatedAt,
    onSaved: (saved, sent, pending) => {
      metaRef.current = saved; // publish reads this straight after a flush, before a re-render
      setMeta(saved);
      qc.setQueryData(formDraftKey(company, jobId), saved);
      if (pending === null) {
        if (JSON.stringify(saved.schema) !== JSON.stringify(sent)) {
          // The server tidied something (for example the declaration wording): follow it.
          setValue(saved.schema);
          setLive(saved.schema);
        }
      } else {
        // Edits were made while this save was in flight: never replace them with the server's copy.
        // Only the declaration wording (the one thing the server rewrites) is carried over.
        const patched = withDeclarationLabel(pending, declarationLabelOf(saved.schema));
        if (patched !== pending) {
          setValue(patched);
          setLive(patched);
        }
      }
      for (const n of saved.notices) toast.info(n);
    },
  });

  useEffect(() => {
    onDirtyChange(autosave.dirty);
  }, [autosave.dirty, onDirtyChange]);
  // A stale write is never retried on unmount, so leaving now would lose the recent edits.
  useReportBlocking(
    onBlockingChange,
    autosave.status === "stale"
      ? "Someone else changed this form, so your recent edits were not saved."
      : null,
  );

  const reload = async () => {
    const fresh = await qc.fetchQuery({
      queryKey: formDraftKey(company, jobId),
      queryFn: () => fetchFormDraft(company, jobId),
      staleTime: 0,
    });
    autosave.reset(fresh.updatedAt);
    setMeta(fresh);
    setValue(fresh.schema);
    setLive(fresh.schema);
    setEpoch((n) => n + 1);
  };

  const templates = useMemo(
    () =>
      readOnly
        ? undefined
        : {
            list: async () =>
              (
                await listFormTemplates(company).catch((e: unknown) => {
                  throw errorOf(e, "Could not load templates.");
                })
              ).map(({ id, name }) => ({ id, name })),
            load: (id: string) =>
              loadFormTemplate(company, id).catch((e: unknown) => {
                throw errorOf(e, "Could not load that template.");
              }),
            ...(canSaveTemplates
              ? {
                  save: async (name: string, schema: FormSchema) => {
                    try {
                      await saveFormTemplate(company, name, schema);
                    } catch (e) {
                      throw errorOf(e, "Could not save the template.");
                    }
                  },
                }
              : {}),
          },
    [company, readOnly, canSaveTemplates],
  );

  const importQuestions = useMemo(
    () =>
      readOnly
        ? undefined
        : async (file: File) => {
            let result;
            try {
              result = await parseQuestionFile(company, file, "application");
            } catch (e) {
              throw errorOf(e, "Could not read that file.");
            }
            const bad = result.rows.filter((r) => !r.ok);
            if (bad.length > 0) {
              toast.warning(
                `${bad.length} ${bad.length === 1 ? "row was" : "rows were"} not imported`,
                {
                  description: bad
                    .slice(0, 3)
                    .map((r) => `Row ${r.index}: ${r.errors[0] ?? "not valid"}`)
                    .join(" "),
                },
              );
            }
            if (result.imported === 0) {
              throw new Error(
                bad[0]
                  ? `Row ${bad[0].index}: ${bad[0].errors[0]}`
                  : "No questions found in that file.",
              );
            }
            return result.sections;
          },
    [company, readOnly],
  );

  const onPublish = async () => {
    const outcome = await autosave.flush();
    if (outcome !== "saved") {
      toast.error(
        outcome === "stale"
          ? "This form was changed by someone else. Reload it before publishing."
          : "Your latest changes could not be saved, so nothing was published. Try again.",
      );
      return;
    }
    const current = metaRef.current;
    if (current.problems.length > 0) {
      toast.error("Fix the problems in the form before publishing it.");
      return;
    }
    const ok = await confirm({
      title: `Publish form version ${current.nextVersionNo}?`,
      body: "Approved posts go back to review.",
      confirmLabel: "Publish",
    });
    if (!ok) return;
    try {
      const done = await publish.mutateAsync();
      toast.success(
        `Form version ${done.versionNo} published.` +
          (done.reReview ? " The job post went back to review." : ""),
      );
      const fresh = await qc.fetchQuery({
        queryKey: formDraftKey(company, jobId),
        queryFn: () => fetchFormDraft(company, jobId),
        staleTime: 0,
      });
      metaRef.current = fresh;
      setMeta(fresh);
      // Publishing can touch the draft's timestamp (the company declaration wording is re-applied):
      // carry the new one so the next autosave is not taken for a stale write.
      autosave.setVersion(fresh.updatedAt);
    } catch (e) {
      toastApiError(e, "Could not publish the form.");
    }
  };

  const latest = meta.latestVersion;
  const publishBlocked =
    readOnly ||
    publish.isPending ||
    autosave.status === "stale" ||
    (!meta.unpublishedChanges && autosave.status !== "dirty");

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col">
          <h2 className="m-0 text-lg font-semibold text-ink-1">Application form</h2>
          <p className="m-0 text-ink-3" data-testid="form-version-line">
            {latest
              ? `Published version ${latest.versionNo}${latest.used ? " (candidates have applied with it)" : ""}.`
              : "Not published yet."}
            {meta.unpublishedChanges && latest ? " You have unpublished changes." : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {readOnly ? null : (
            <Button
              size="small"
              variant="outlined"
              onClick={() =>
                void downloadQuestionTemplate(company, "application").catch((e: unknown) =>
                  toastApiError(e),
                )
              }
              startIcon={<Icon name="Download" decorative size={14} />}
            >
              Excel template
            </Button>
          )}
          {readOnly ? null : (
            <Button
              variant="contained"
              disabled={publishBlocked}
              onClick={() => void onPublish()}
              startIcon={<Icon name="Send" decorative size={14} />}
            >
              Publish version {meta.nextVersionNo}
            </Button>
          )}
        </div>
      </div>
      {meta.requiresReReview && !readOnly ? (
        <Alert severity="info">
          This job post is {meta.jobState.replace("_", " ")}. Publishing a new form version sends it
          back to review.
        </Alert>
      ) : null}
      <SaveIndicator
        status={autosave.status}
        error={autosave.error}
        onRetry={() => void autosave.flush()}
        onReload={() => void reload()}
      />
      <AnswerListsProvider company={company}>
        <FormBuilder
          key={epoch}
          kind="application"
          value={value}
          readOnly={readOnly}
          onChange={(next) => {
            setLive(next);
            if (!readOnly) autosave.schedule(next);
          }}
          {...(templates ? { templates } : {})}
          {...(importQuestions ? { importQuestions } : {})}
          renderPreview={(schema) => (
            <FormPreview schema={schema} kind="application" label="Candidate view" />
          )}
        />
      </AnswerListsProvider>
    </div>
  );
}

/** `Preview` of the registry entry: the candidate view of the draft, following every edit. */
export function FormTabPreview({ company, jobId }: JobBuilderSectionProps) {
  const draft = useFormDraft(company, jobId);
  const liveSchema = useLiveSchemas((s) => s.schemas[liveKey("application", jobId)]);
  const schema = liveSchema ?? draft.data?.schema;
  if (!schema) return <LoadingScreen label="Loading the preview…" />;
  return <FormPreview schema={schema} kind="application" label="Application form preview" />;
}

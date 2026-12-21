import { Alert, Button } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  checklistKey,
  fetchJobChecklist,
  listChecklistTemplates,
  loadChecklistTemplate,
  saveChecklistTemplate,
  saveJobChecklist,
  useJobChecklist,
  type JobChecklist,
} from "@/api/hooks/checklists";
import { downloadQuestionTemplate, parseQuestionFile } from "@/api/hooks/forms";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { FormBuilder } from "@/form-engine/builder";
import type { FormSchema } from "@/form-engine/schema";
import { LoadingScreen } from "@/shared/components/feedback";
import { Icon } from "@/shared/components/feedback/Icon";
import { FormPreview } from "@/modules/job-form/FormPreview";
import { liveKey, useLiveSchemas } from "@/modules/job-form/liveSchema";
import { SaveIndicator } from "@/modules/job-form/SaveIndicator";
import { useReportBlocking } from "@/shared/hooks/useReportBlocking";
import { useAutosave } from "@/modules/job-form/useAutosave";

/** Tab 5, "Documents" (team only): the document checklist sent to candidates at the Documents stage. */
export function ChecklistTab(props: JobBuilderSectionProps) {
  const { company, jobId } = props;
  const checklist = useJobChecklist(company, jobId);
  if (checklist.isPending) return <LoadingScreen label="Loading the document checklist…" />;
  if (checklist.isError) {
    return (
      <Alert
        severity="error"
        action={
          <Button color="inherit" size="small" onClick={() => void checklist.refetch()}>
            Try again
          </Button>
        }
      >
        {checklist.error.detail || "We could not load the document checklist."}
      </Alert>
    );
  }
  return <ChecklistEditor {...props} initial={checklist.data} />;
}

function errorOf(e: unknown, fallback: string): Error {
  const err = normalizeError(e);
  return new Error(err.detail || err.title || fallback);
}

function ChecklistEditor({
  company,
  jobId,
  readOnly,
  onDirtyChange,
  onBlockingChange,
  initial,
}: JobBuilderSectionProps & { initial: JobChecklist }) {
  const qc = useQueryClient();
  const live = useLiveSchemas.getState();
  const key = liveKey("checklist", jobId);
  const mounted = useRef(false);
  // Every write after mount goes through here: a save or a builder change that lands after unmount
  // must not bring back an entry the unmount cleared (the next mount would preview stale edits).
  const setLive = (schema: FormSchema) => {
    if (mounted.current) live.set(key, schema);
  };
  const [meta, setMeta] = useState<JobChecklist>(initial);
  const [value, setValue] = useState<FormSchema>(initial.schema);
  const [epoch, setEpoch] = useState(0);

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

  const autosave = useAutosave<FormSchema, JobChecklist>({
    initialVersion: initial.updatedAt,
    save: (schema, version) =>
      saveJobChecklist(company, jobId, { schema, expectedUpdatedAt: version }),
    versionOf: (r) => r.updatedAt,
    onSaved: (saved, sent, pending) => {
      setMeta(saved);
      qc.setQueryData(checklistKey(company, jobId), saved);
      // Adopt the server's copy only when nothing newer is waiting: edits made while this save was
      // in flight must survive (the next save converges on the server's tidied version).
      if (pending === null && JSON.stringify(saved.schema) !== JSON.stringify(sent)) {
        setValue(saved.schema);
        setLive(saved.schema);
      }
    },
  });

  useEffect(() => {
    onDirtyChange(autosave.dirty);
  }, [autosave.dirty, onDirtyChange]);
  // A stale write is never retried on unmount, so leaving now would lose the recent edits.
  useReportBlocking(
    onBlockingChange,
    autosave.status === "stale"
      ? "Someone else changed this checklist, so your recent edits were not saved."
      : null,
  );

  const reload = async () => {
    const fresh = await qc.fetchQuery({
      queryKey: checklistKey(company, jobId),
      queryFn: () => fetchJobChecklist(company, jobId),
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
                await listChecklistTemplates(company).catch((e: unknown) => {
                  throw errorOf(e, "Could not load templates.");
                })
              ).map(({ id, name }) => ({ id, name })),
            load: (id: string) =>
              loadChecklistTemplate(company, id).catch((e: unknown) => {
                throw errorOf(e, "Could not load that template.");
              }),
            save: async (name: string, schema: FormSchema) => {
              try {
                await saveChecklistTemplate(company, name, schema);
              } catch (e) {
                throw errorOf(e, "Could not save the template.");
              }
            },
          },
    [company, readOnly],
  );

  const importQuestions = useMemo(
    () =>
      readOnly
        ? undefined
        : async (file: File) => {
            let result;
            try {
              result = await parseQuestionFile(company, file, "checklist");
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
                  : "No items found in that file.",
              );
            }
            return result.sections;
          },
    [company, readOnly],
  );

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col">
          <h2 className="m-0 text-lg font-semibold text-ink-1">Documents</h2>
          <p className="m-0 text-ink-3">
            What a candidate uploads at the Documents stage. Only your team sees this tab.
            {meta.versionNo ? ` Checklist version ${meta.versionNo}.` : ""}
            {meta.hasRequests
              ? " Requests have been sent, so each change becomes a new version."
              : ""}
          </p>
        </div>
        {readOnly ? null : (
          <Button
            size="small"
            variant="outlined"
            onClick={() =>
              void downloadQuestionTemplate(company, "checklist").catch((e: unknown) =>
                toastApiError(e),
              )
            }
            startIcon={<Icon name="Download" decorative size={14} />}
          >
            Excel template
          </Button>
        )}
      </div>
      {meta.itemCount === 0 && autosave.status === "idle" ? (
        <Alert severity="info">
          Add at least one item before this job post can be sent for review.
        </Alert>
      ) : null}
      <SaveIndicator
        status={autosave.status}
        error={autosave.error}
        onRetry={() => void autosave.flush()}
        onReload={() => void reload()}
      />
      <FormBuilder
        key={epoch}
        kind="checklist"
        value={value}
        readOnly={readOnly}
        onChange={(next) => {
          setLive(next);
          if (!readOnly) autosave.schedule(next);
        }}
        {...(templates ? { templates } : {})}
        {...(importQuestions ? { importQuestions } : {})}
        renderPreview={(schema) => (
          <FormPreview schema={schema} kind="checklist" label="Candidate view" />
        )}
      />
    </div>
  );
}

/** `Preview` of the registry entry: the checklist as the candidate sees it, every item "Waiting". */
export function ChecklistTabPreview({ company, jobId }: JobBuilderSectionProps) {
  const checklist = useJobChecklist(company, jobId);
  const liveSchema = useLiveSchemas((s) => s.schemas[liveKey("checklist", jobId)]);
  const schema = liveSchema ?? checklist.data?.schema;
  if (!schema) return <LoadingScreen label="Loading the preview…" />;
  return <FormPreview schema={schema} kind="checklist" label="Document checklist preview" />;
}

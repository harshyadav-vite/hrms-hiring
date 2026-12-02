import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { FormSchema } from "@/form-engine/schema";
import { saveResponse } from "@/shared/utils/download";

// Application form of a job (U13). Query keys follow AS-43 with the first path segment as domain:
// ["jobs", company, "form", jobId] for the draft and ["forms", company, ...] for templates.

export interface SchemaProblem {
  path: string;
  code: string;
  message: string;
}

export interface FormVersionInfo {
  versionNo: number;
  publishedAt: string;
  used: boolean;
}

export interface FormDraft {
  jobId: string;
  schema: FormSchema;
  updatedAt: string;
  /** What `validate_schema` still reports; publishing is refused while this is not empty. */
  problems: SchemaProblem[];
  latestVersion: FormVersionInfo | null;
  nextVersionNo: number;
  unpublishedChanges: boolean;
  jobState: string;
  /** Publishing sends an approved, published or paused post back to review. */
  requiresReReview: boolean;
  notices: string[];
}

export interface PublishedForm extends FormVersionInfo {
  reReview: boolean;
  jobState: string;
}

export interface FormTemplateRow {
  id: string;
  name: string;
  kind: string;
  questions: number;
  createdAt: string;
  updatedAt: string;
}

export interface QuestionImportResult {
  kind: "application" | "checklist";
  sections: FormSchema["sections"];
  rows: Array<{ index: number; ok: boolean; errors: string[] }>;
  imported: number;
  skipped: number;
}

export const formDraftKey = (company: string, jobId: string) =>
  ["jobs", company, "form", jobId] as const;

export function fetchFormDraft(
  company: string,
  jobId: string,
  signal?: AbortSignal,
): Promise<FormDraft> {
  return api
    .get<FormDraft>(cpath(company, `/jobs/${jobId}/form/draft`), { ...(signal ? { signal } : {}) })
    .then((r) => r.data);
}

export function useFormDraft(company: string, jobId: string): UseQueryResult<FormDraft, ApiError> {
  return useQuery<FormDraft, ApiError>({
    queryKey: formDraftKey(company, jobId),
    queryFn: ({ signal }) => fetchFormDraft(company, jobId, signal),
    // The builder owns the draft while it is open: never refetch it under the person's hands.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
}

export interface SaveDraftInput {
  schema: FormSchema;
  expectedUpdatedAt: string | null;
}

/**
 * PUT the draft. Autosave sends one request per burst. No key is passed here: the axios client adds a
 * fresh Idempotency-Key to every write, and a PUT of the same content is harmless to repeat anyway.
 */
export function saveFormDraft(
  company: string,
  jobId: string,
  input: SaveDraftInput,
  idempotencyKey?: string,
): Promise<FormDraft> {
  return api
    .put<FormDraft>(cpath(company, `/jobs/${jobId}/form/draft`), input, {
      ...(idempotencyKey ? { idempotencyKey } : {}),
    })
    .then((r) => r.data);
}

export function usePublishForm(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<void, PublishedForm>({
    mutationFn: async (_vars, ctx) =>
      (
        await api.post<PublishedForm>(cpath(company, `/jobs/${jobId}/form/publish`), undefined, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs", company] }),
  });
}

export const formTemplatesKey = (company: string) => ["forms", company, "templates"] as const;

export function listFormTemplates(company: string): Promise<FormTemplateRow[]> {
  return api
    .get<{ results: FormTemplateRow[] }>(cpath(company, "/form-templates"))
    .then((r) => r.data.results);
}

export function loadFormTemplate(company: string, id: string): Promise<FormSchema> {
  return api
    .get<{ schema: FormSchema }>(cpath(company, `/form-templates/${encodeURIComponent(id)}`))
    .then((r) => r.data.schema);
}

export function saveFormTemplate(
  company: string,
  name: string,
  schema: FormSchema,
): Promise<FormTemplateRow> {
  return api
    .post<FormTemplateRow>(cpath(company, "/form-templates"), { name, schema })
    .then((r) => r.data);
}

/** Excel / CSV question import (F09). The server parses and returns sections; nothing is saved. */
export function parseQuestionFile(
  company: string,
  file: File,
  kind: "application" | "checklist",
): Promise<QuestionImportResult> {
  const body = new FormData();
  body.append("file", file, file.name);
  body.append("kind", kind);
  return api
    .post<QuestionImportResult>(cpath(company, "/form-imports/parse"), body)
    .then((r) => r.data);
}

export async function downloadQuestionTemplate(
  company: string,
  kind: "application" | "checklist",
): Promise<void> {
  const res = await api.get<Blob>(cpath(company, "/form-imports/template"), {
    params: { kind },
    responseType: "blob",
  });
  saveResponse(
    res,
    kind === "checklist" ? "checklist-items-template.xlsx" : "form-questions-template.xlsx",
  );
}

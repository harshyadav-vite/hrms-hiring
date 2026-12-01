import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import type { ApiError } from "@/api/errors";
import type { FormSchema } from "@/form-engine/schema";
import type { SchemaProblem } from "./forms";

// Document checklist of a job (U13). Keys: ["jobs", company, "checklist", jobId] (AS-43, domain "jobs").

export interface JobChecklist {
  jobId: string;
  schema: FormSchema;
  /** null until the first save. */
  versionNo: number | null;
  updatedAt: string | null;
  itemCount: number;
  problems: SchemaProblem[];
  /** After a request was sent every change becomes a new version. */
  hasRequests: boolean;
}

export interface ChecklistTemplateRow {
  id: string;
  name: string;
  items: number;
  createdAt: string;
  updatedAt: string;
}

export const checklistKey = (company: string, jobId: string) =>
  ["jobs", company, "checklist", jobId] as const;

export function fetchJobChecklist(
  company: string,
  jobId: string,
  signal?: AbortSignal,
): Promise<JobChecklist> {
  return api
    .get<JobChecklist>(cpath(company, `/jobs/${jobId}/document-checklist`), {
      ...(signal ? { signal } : {}),
    })
    .then((r) => r.data);
}

export function useJobChecklist(
  company: string,
  jobId: string,
): UseQueryResult<JobChecklist, ApiError> {
  return useQuery<JobChecklist, ApiError>({
    queryKey: checklistKey(company, jobId),
    queryFn: ({ signal }) => fetchJobChecklist(company, jobId, signal),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
}

export function saveJobChecklist(
  company: string,
  jobId: string,
  input: { schema: FormSchema; expectedUpdatedAt: string | null },
  idempotencyKey?: string,
): Promise<JobChecklist> {
  return api
    .put<JobChecklist>(cpath(company, `/jobs/${jobId}/document-checklist`), input, {
      ...(idempotencyKey ? { idempotencyKey } : {}),
    })
    .then((r) => r.data);
}

export function listChecklistTemplates(company: string): Promise<ChecklistTemplateRow[]> {
  return api
    .get<{ results: ChecklistTemplateRow[] }>(cpath(company, "/checklist-templates"))
    .then((r) => r.data.results);
}

export function loadChecklistTemplate(company: string, id: string): Promise<FormSchema> {
  return api
    .get<{ schema: FormSchema }>(cpath(company, `/checklist-templates/${encodeURIComponent(id)}`))
    .then((r) => r.data.schema);
}

export function saveChecklistTemplate(
  company: string,
  name: string,
  schema: FormSchema,
): Promise<ChecklistTemplateRow> {
  return api
    .post<ChecklistTemplateRow>(cpath(company, "/checklist-templates"), { name, schema })
    .then((r) => r.data);
}

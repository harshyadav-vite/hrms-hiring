import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";

// Custom pipeline stages, stage templates and a job's pipeline columns (U23, H01).
// Query keys follow AS-43: ["stages" | "stage-templates", company, "list", endpoint, params] for the
// grids (useListQuery) and ["stages", company, ...] for these hooks; every write invalidates the
// domains it touches (including ["applications", company], whose board follows the template).

export interface StageRow {
  id: string;
  /** `custom:<id>`: the key applications carry in `stage`. */
  key: string;
  name: string;
  /** What the candidate sees for this stage. */
  candidateLabel: string;
  position: number;
  active: boolean;
  openApplications: number;
  templates: number;
  createdAt: string;
  updatedAt: string;
}

export interface TemplateRow {
  id: string;
  name: string;
  isDefault: boolean;
  /** `applied`, `custom:<id>`, `screening`, `shortlisted` in order. */
  entries: string[];
  postHireSteps?: PostHireStep[];
  jobsUsing: number;
  createdAt: string;
  updatedAt: string;
}

/** A step after Hired (U78). Only "Workman onboarding" exists, and it is a stub: no application can
 * be in it, and every screen shows it as under development. Set from the backend only. */
export interface PostHireStep {
  key: string;
  label: string;
  status: "under_development";
}

export interface PipelineColumn {
  stage: string;
  label: string;
  kind: "core" | "custom";
  movable: boolean;
  candidateLabel: string | null;
  count: number;
}

export interface PipelineColumns {
  jobId: string;
  templateId: string | null;
  templateName: string | null;
  usesDefault: boolean;
  columns: PipelineColumn[];
  closed: Array<{ stage: string; label: string; count: number }>;
  postHireSteps?: PostHireStep[];
}

/** Every custom stage of the company (a short list: used by pickers and the template editor). */
export function useAllStages(
  company: string,
  enabled = true,
): UseQueryResult<StageRow[], ApiError> {
  return useQuery<StageRow[], ApiError>({
    queryKey: ["stages", company, "all"],
    queryFn: () =>
      api
        .get<{ results: StageRow[] }>(cpath(company, "/stages"), { params: { pageSize: 100 } })
        .then((r) => r.data.results),
    enabled,
    staleTime: 15_000,
  });
}

export function useAllTemplates(
  company: string,
  enabled = true,
): UseQueryResult<TemplateRow[], ApiError> {
  return useQuery<TemplateRow[], ApiError>({
    queryKey: ["stage-templates", company, "all"],
    queryFn: () =>
      api
        .get<{ results: TemplateRow[] }>(cpath(company, "/stage-templates"), {
          params: { pageSize: 100 },
        })
        .then((r) => r.data.results),
    enabled,
    staleTime: 15_000,
  });
}

export function usePipelineColumns(
  company: string,
  jobId: string | undefined,
  enabled = true,
): UseQueryResult<PipelineColumns, ApiError> {
  return useQuery<PipelineColumns, ApiError>({
    queryKey: ["stages", company, "columns", jobId ?? ""],
    queryFn: () =>
      api
        .get<PipelineColumns>(cpath(company, `/jobs/${jobId}/pipeline-columns`))
        .then((r) => r.data),
    enabled: Boolean(jobId) && enabled,
    staleTime: 10_000,
  });
}

function useInvalidateStages(company: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all(
      ["stages", "stage-templates", "applications", "jobs"].map((domain) =>
        qc.invalidateQueries({ queryKey: [domain, company] }),
      ),
    );
}

export interface StageInput {
  name: string;
  candidateLabel: string;
  position?: number;
}

export function useCreateStage(company: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<StageInput, StageRow>({
    mutationFn: (v, ctx) =>
      api
        .post<StageRow>(cpath(company, "/stages"), v, { idempotencyKey: ctx.idempotencyKey })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useUpdateStage(company: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<
    { id: string; expectedUpdatedAt?: string } & Partial<StageInput>,
    StageRow
  >({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .patch<StageRow>(cpath(company, `/stages/${id}`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useSetStageActive(company: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<{ id: string; active: boolean }, StageRow>({
    mutationFn: ({ id, active }, ctx) =>
      api
        .post<StageRow>(
          cpath(company, `/stages/${id}/${active ? "activate" : "deactivate"}`),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export interface TemplateInput {
  name: string;
  entries: string[];
  isDefault?: boolean;
}

export function useCreateTemplate(company: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<TemplateInput, TemplateRow>({
    mutationFn: (v, ctx) =>
      api
        .post<TemplateRow>(cpath(company, "/stage-templates"), v, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useUpdateTemplate(company: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<
    { id: string; expectedUpdatedAt?: string } & Partial<TemplateInput>,
    TemplateRow
  >({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .patch<TemplateRow>(cpath(company, `/stage-templates/${id}`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

/** `PUT /jobs/<id>/stage-template`; `null` = use the company default. */
export function useSetJobStageTemplate(company: string, jobId: string) {
  const invalidate = useInvalidateStages(company);
  return useIdempotentMutation<
    { stageTemplateId: string | null; expectedUpdatedAt?: string },
    { jobId: string; stageTemplateId: string | null; updatedAt: string }
  >({
    mutationFn: (v, ctx) =>
      api
        .put<{ jobId: string; stageTemplateId: string | null; updatedAt: string }>(
          cpath(company, `/jobs/${jobId}/stage-template`),
          v,
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

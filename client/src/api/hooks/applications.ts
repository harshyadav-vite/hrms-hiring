import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";
import type { PostHireStep } from "./stages";

// Pipeline API (U16). Query keys follow AS-43: ["applications", company, "list" | "detail" | ...];
// every write invalidates ["applications", company] (which also refreshes the grid and the board).
// Masking is done by the server: a value in these types is already what this viewer may see.

export interface KnockoutFlag {
  questionId: string;
  label: string;
}

export interface TagRef {
  id: string;
  name: string;
  /** False once HR switched the tag off: it still shows on the applicant and can be removed. */
  active?: boolean;
}

export interface ApplicationCan {
  move: boolean;
  reject: boolean;
  restore: boolean;
  notes: boolean;
  tags: boolean;
  compensation: boolean;
}

/** One row of the applicant grid, a kanban card and the export source. */
export type ApplicationRow = {
  id: string;
  number: string;
  candidateName: string;
  /** Masked unless the viewer holds `applications.contact.view` (C12). */
  email: string;
  phone: string;
  contactMasked: boolean;
  jobId: string;
  jobTitle: string;
  departmentId: string;
  departmentName: string;
  /** Internal key: applied, screening, shortlisted, interview, documents, offer, hired, rejected, withdrawn, offer_declined, custom:<id>. */
  stage: string;
  /** What staff read: "Applied", "Phone screen", "Offer declined" … */
  stageLabel: string;
  isOpen: boolean;
  /** ISO-8601 UTC. */
  appliedAt: string;
  knockoutFlags: KnockoutFlag[];
  tags: TagRef[];
  rejectionReason: { id: string; label: string } | null;
  /** What this viewer may do on this application's job (panel keys are per job, E08). */
  can: ApplicationCan;
  updatedAt: string;
};

export type ApplicationDetail = ApplicationRow & {
  candidateId: string;
  jobState: string;
  submittedAt: string;
  declarationAt: string | null;
  /** What the candidate sees on their status page. */
  candidateStatus: string;
  stageBeforeRejection: string;
  stageBeforeRejectionLabel: string;
  rejection: { reason: string; comment: string; at: string | null; by: string } | null;
  resume: { documentId: string; filename: string; sizeBytes: number | null } | null;
  hasCompensationAnswers: boolean;
  /** Is the candidate on the blacklist (any company)? `null` when this viewer may not manage it. */
  blacklisted: boolean | null;
  /** Each provider's dict under its name (assessment latest score, next interview …). */
  summary: Record<string, unknown>;
  createdAt: string;
};

export interface AnswersPayload {
  formVersionId: string;
  schema: Record<string, unknown>;
  /** Non-sensitive answers by question id; contact answers masked per viewer. */
  answers: Record<string, unknown>;
  /** Compensation questions: never in `answers`. */
  sensitiveQuestionIds: string[];
  canUnmask: boolean;
}

export interface NoteRow {
  id: string;
  body: string;
  author: { id: string; name: string };
  createdAt: string;
}

export interface BoardColumn {
  stage: string;
  label: string;
  /** false = read-only column (Interview … Hired): cards cannot be dragged in or out (H02). */
  movable: boolean;
  count: number;
  hasMore: boolean;
  cards: ApplicationRow[];
}

export interface BoardPayload {
  job: { id: string; title: string; state: string };
  columns: BoardColumn[];
  closed: { stage: string; label: string; count: number }[];
  postHireSteps?: PostHireStep[];
}

export interface TagOption {
  id: string;
  name: string;
  uses: number;
}

const keys = {
  all: (company: string) => ["applications", company] as const,
  detail: (company: string, id: string) => ["applications", company, "detail", id] as const,
  answers: (company: string, id: string) => ["applications", company, "answers", id] as const,
  other: (company: string, id: string) => ["applications", company, "other", id] as const,
  notes: (company: string, id: string) => ["applications", company, "notes", id] as const,
  board: (company: string, jobId: string) => ["applications", company, "board", jobId] as const,
  stageCounts: (company: string, jobId: string) =>
    ["applications", company, "stage-counts", jobId] as const,
  tags: (company: string) => ["applications", company, "tags"] as const,
};
export { keys as applicationKeys };

export const APPLICATIONS_ENDPOINT = "/applications";

export function useApplication(
  company: string,
  id: string | undefined,
): UseQueryResult<ApplicationDetail, ApiError> {
  return useQuery<ApplicationDetail, ApiError>({
    queryKey: keys.detail(company, id ?? ""),
    queryFn: () =>
      api.get<ApplicationDetail>(cpath(company, `/applications/${id}`)).then((r) => r.data),
    enabled: Boolean(id),
    // Every fetch of the detail is an audited contact view for HR admins: do not refetch just
    // because the window regained focus or the tab was re-opened within a few minutes.
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
}

/** One application of the same candidate in any company: the AS-04 fields and nothing else. */
export interface OtherApplication {
  companyName: string;
  companySlug: string;
  jobTitle: string;
  number: string;
  /** The staff stage name. */
  stageLabel: string;
  /** ISO-8601 UTC. */
  appliedAt: string;
}

/** Every call is an audited event, so this is fetched only when the panel is opened. */
export function useOtherApplications(
  company: string,
  id: string,
): UseQueryResult<OtherApplication[], ApiError> {
  return useQuery<OtherApplication[], ApiError>({
    queryKey: keys.other(company, id),
    queryFn: () =>
      api
        .get<{ results: OtherApplication[] }>(
          cpath(company, `/applications/${id}/other-applications`),
        )
        .then((r) => r.data.results),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
}

export function useApplicationAnswers(
  company: string,
  id: string,
): UseQueryResult<AnswersPayload, ApiError> {
  return useQuery<AnswersPayload, ApiError>({
    queryKey: keys.answers(company, id),
    queryFn: () =>
      api.get<AnswersPayload>(cpath(company, `/applications/${id}/answers`)).then((r) => r.data),
  });
}

export function useNotes(
  company: string,
  id: string,
  enabled = true,
): UseQueryResult<NoteRow[], ApiError> {
  return useQuery<NoteRow[], ApiError>({
    queryKey: keys.notes(company, id),
    queryFn: () =>
      api
        .get<{ results: NoteRow[] }>(cpath(company, `/applications/${id}/notes`))
        .then((r) => r.data.results),
    enabled,
  });
}

export function useBoard(
  company: string,
  jobId: string | undefined,
): UseQueryResult<BoardPayload, ApiError> {
  return useQuery<BoardPayload, ApiError>({
    queryKey: keys.board(company, jobId ?? ""),
    queryFn: () =>
      api.get<BoardPayload>(cpath(company, `/applications/board/${jobId}`)).then((r) => r.data),
    enabled: Boolean(jobId),
    staleTime: 10_000,
  });
}

/** One stage of the job page funnel: the key is the value the grid's `stage` filter takes. */
export interface StageCount {
  key: string;
  label: string;
  count: number;
}

/** Numbers and labels only (U51): what this viewer may see on the job, nothing about people. */
export interface StageCounts {
  jobId: string;
  /** Pipeline order: applied, screening, shortlisted, the job's own stages, interview, documents, offer, hired. */
  stages: StageCount[];
  /** Rejected, withdrawn and offer declined. */
  closed: StageCount[];
  /** Applications `?open=true` lists (hired is not open). */
  open: number;
  total: number;
}

/**
 * Per-stage counts of one job. Lives under ["applications", company] so every move, reject or bulk
 * action that invalidates that prefix refreshes the tabs too.
 */
export function useStageCounts(
  company: string,
  jobId: string,
  enabled = true,
): UseQueryResult<StageCounts, ApiError> {
  return useQuery<StageCounts, ApiError>({
    queryKey: keys.stageCounts(company, jobId),
    queryFn: ({ signal }) =>
      api
        .get<StageCounts>(
          cpath(company, `/applications/stage-counts/${encodeURIComponent(jobId)}`),
          {
            signal,
          },
        )
        .then((r) => r.data),
    enabled,
    staleTime: 10_000,
  });
}

export interface StageOption {
  value: string;
  label: string;
}

/** Every stage staff can filter by: core stages plus the company's active custom sub-stages. */
export function useStageOptions(company: string): UseQueryResult<StageOption[]> {
  return useQuery<StageOption[]>({
    queryKey: ["applications", company, "stage-options"],
    queryFn: () =>
      api
        .get<{ results: StageOption[] }>(cpath(company, "/applications/stage-options"))
        .then((r) => r.data.results),
    staleTime: 60_000,
  });
}

export function useTagOptions(company: string, search: string): UseQueryResult<TagOption[]> {
  return useQuery<TagOption[]>({
    queryKey: [...keys.tags(company), search],
    queryFn: () =>
      api
        .get<{ results: TagOption[] }>(cpath(company, "/tags"), { params: { search } })
        .then((r) => r.data.results),
    staleTime: 30_000,
  });
}

/** Unmask salary answers (C12). The server logs the reason; the answers are held in memory only. */
export async function unmaskCompensation(
  company: string,
  id: string,
  reason: string,
): Promise<Record<string, unknown>> {
  const res = await api.post<{ answers: Record<string, unknown> }>(
    cpath(company, `/applications/${id}/unmask-compensation`),
    { reason },
  );
  return res.data.answers;
}

// --- writes ----------------------------------------------------------------------------------

export interface RejectInput {
  rejectionReasonId: string;
  comment?: string;
  sendEmail?: boolean;
  senderId?: string | null;
  cc?: string[];
  bcc?: string[];
}

function useInvalidate(company: string) {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: keys.all(company) });
}

export function useMoveApplication(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string; toStage: string }, ApplicationDetail>({
    mutationFn: (v, ctx) =>
      api
        .post<ApplicationDetail>(
          cpath(company, `/applications/${v.id}/move`),
          { toStage: v.toStage },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useRejectApplication(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string } & RejectInput, ApplicationDetail>({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .post<ApplicationDetail>(cpath(company, `/applications/${id}/reject`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useRestoreApplication(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string; reason: string }, ApplicationDetail>({
    mutationFn: ({ id, reason }, ctx) =>
      api
        .post<ApplicationDetail>(
          cpath(company, `/applications/${id}/restore`),
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useAddNote(company: string, id: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ body: string }, NoteRow>({
    mutationFn: (v, ctx) =>
      api
        .post<NoteRow>(cpath(company, `/applications/${id}/notes`), v, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.notes(company, id) });
      void qc.invalidateQueries({ queryKey: ["history", company] });
    },
  });
}

export function useAddTag(company: string, id: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ name: string }, { tags: TagRef[] }>({
    mutationFn: (v, ctx) =>
      api
        .post<{ tags: TagRef[] }>(cpath(company, `/applications/${id}/tags`), v, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export function useRemoveTag(company: string, id: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ tagId: string }, { tags: TagRef[] }>({
    mutationFn: (v, ctx) =>
      api
        .delete<{ tags: TagRef[] }>(cpath(company, `/applications/${id}/tags/${v.tagId}`), {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

// --- bulk ------------------------------------------------------------------------------------

type SelectionBody = { ids: string[] } | { filter: Record<string, string> };

export function bulkMove(
  company: string,
  selection: SelectionBody,
  toStage: string,
  idempotencyKey?: string,
): Promise<BulkResult> {
  return api
    .post<BulkResult>(
      cpath(company, "/applications/bulk/move"),
      { ...selection, toStage },
      { idempotencyKey },
    )
    .then((r) => r.data);
}

export function bulkReject(
  company: string,
  selection: SelectionBody,
  input: RejectInput,
  idempotencyKey?: string,
): Promise<BulkResult> {
  return api
    .post<BulkResult>(
      cpath(company, "/applications/bulk/reject"),
      { ...selection, ...input },
      { idempotencyKey },
    )
    .then((r) => r.data);
}

export function bulkTag(
  company: string,
  selection: SelectionBody,
  name: string,
  idempotencyKey?: string,
): Promise<BulkResult> {
  return api
    .post<BulkResult>(
      cpath(company, "/applications/bulk/tag"),
      { ...selection, name },
      { idempotencyKey },
    )
    .then((r) => r.data);
}

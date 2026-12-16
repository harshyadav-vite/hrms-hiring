import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";

// Jobs API (U12). Query keys follow AS-43: details ["jobs", company, "detail", id]; every write
// invalidates ["jobs", company]. `JobDetail` is the contract U13/U14 sections receive as `job`.

export type JobState =
  | "draft"
  | "in_review"
  | "approved"
  | "published"
  | "paused"
  | "closed"
  | "archived";

export type JobVisibility = "public" | "link_only" | "internal";

/** The readiness codes of CONTRACTS section 10 (`fieldErrors.missing`) plus U12's detail fields. */
export type ReadinessCode =
  | "PANEL_MISSING"
  | "MAX_MARKS_MISSING"
  | "CHECKLIST_MISSING"
  | "CHECKLIST_INVALID"
  | "OFFER_TEMPLATE_MISSING";

export type JobAction =
  | "submit_review"
  | "approve"
  | "send_back"
  | "publish"
  | "pause"
  | "resume"
  | "close"
  | "reopen"
  | "archive"
  | "clone";

export interface PersonRef {
  id: string;
  fullName: string;
}

export interface JobRound {
  no: number;
  name: string;
}

export interface ExperienceValue {
  years: number;
  months: number;
}

export interface JobReviewEntry {
  id: string;
  action:
    | "submitted"
    | "approved"
    | "sent_back"
    | "auto_returned"
    | "published"
    | "paused"
    | "closed"
    | "reopened"
    | "archived";
  comment: string;
  actorName: string;
  at: string;
}

/**
 * A job post as the builder and the other tabs see it. Declared as a `type` (not an interface) so it
 * is assignable to the placeholder `JobDetail` of `@/app/registry-types`.
 * U13/U14's local `{ id; title; state; companySlug; scoreMax; rounds }` is a subset of this.
 */
export type JobDetail = {
  id: string;
  companySlug: string;
  title: string;
  slug: string;
  state: JobState;
  requisition: {
    id: string;
    number: string | null;
    roleTitle: string;
    openings: number;
    /** new_role | replacement | rehire (v1.6); hidden, like the whole object, for panel-only users. */
    reason?: string;
  } | null;
  department: { id: string; name: string };
  locations: Array<{ id: string; name: string }>;
  employmentType: { id: string; name: string } | null;
  expMin: ExperienceValue;
  expMax: ExperienceValue | null;
  openings: number;
  hiredCount: number;
  salaryMin: number | null;
  salaryMax: number | null;
  showSalary: boolean;
  description: string;
  responsibilities: string;
  requirements: string;
  skills: string[];
  hiringManager: PersonRef | null;
  recruiters: PersonRef[];
  panel: PersonRef[];
  /** Maximum panel score (default 10). */
  scoreMax: number;
  rounds: JobRound[];
  defaultSenderId: string | null;
  stageTemplateId: string | null;
  visibility: JobVisibility;
  oneApplicationPerEmail: boolean;
  confirmationMessage: string;
  /** Instant the post auto-closes (23:59 IST on the closing date). */
  closingAt: string | null;
  /** The closing date as an IST calendar date, `YYYY-MM-DD`. */
  closingDate: string | null;
  publishedAt: string | null;
  /** `PUBLIC_URL/careers/<company>/jobs/<slug>` */
  publicUrl: string;
  createdBy: PersonRef | null;
  createdAt: string;
  updatedAt: string;
  lastReview: JobReviewEntry | null;
  readiness: { ready: boolean; missing: string[]; details: string[] };
  /** Actions the viewer may take on this post right now (state and permission). */
  actions: JobAction[];
  /** Why an action is not offered (e.g. approve: "You wrote this post"). */
  actionNotes: Partial<Record<JobAction, string>>;
  /** May the viewer edit tabs 1, 4 and 6 now (state and `jobs.create` on this job). */
  editable: boolean;
  /** Why not, when `editable` is false. */
  readOnlyReason: string;
  /** True when the viewer sees this post only as a panel member (read-only). */
  panelOnly: boolean;
};

export interface JobRow {
  id: string;
  title: string;
  slug: string;
  state: JobState;
  departmentId: string;
  departmentName: string;
  locations: string[];
  openings: number;
  hiredCount: number;
  hiringManagerName: string | null;
  closingAt: string | null;
  closingDate: string | null;
  applicationsCount: number;
  updatedAt: string;
  /** The careers link (works only while the post is published). */
  publicUrl: string;
}

export interface EligibleRequisition {
  id: string;
  number: string | null;
  roleTitle: string;
  departmentName: string;
  openings: number;
  remaining: number;
  /** new_role | replacement | rehire: a rehire job starts with the rehire defaults (U57). */
  reason?: string;
}

export interface CompanyPerson {
  id: string;
  fullName: string;
  email: string;
}

export const jobKeys = {
  detail: (company: string, id: string) => ["jobs", company, "detail", id] as const,
  eligible: (company: string) => ["jobs", company, "relation", "/jobs/eligible-requisitions"] as const,
  rehireDefaults: (company: string) => ["jobs", company, "rehire-defaults"] as const,
  people: (company: string) => ["jobs", company, "relation", "/jobs/people"] as const,
  reviews: (company: string, id: string) => ["jobs", company, "detail", id, "reviews"] as const,
};

export function useJob(company: string, id: string): UseQueryResult<JobDetail> {
  return useQuery<JobDetail>({
    queryKey: jobKeys.detail(company, id),
    queryFn: async ({ signal }) =>
      (await api.get<JobDetail>(cpath(company, `/jobs/${id}`), { signal })).data,
  });
}

export function useEligibleRequisitions(
  company: string,
  enabled = true,
): UseQueryResult<EligibleRequisition[]> {
  return useQuery<EligibleRequisition[]>({
    queryKey: jobKeys.eligible(company),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<{ results: EligibleRequisition[] }>(
          cpath(company, "/jobs/eligible-requisitions"),
          { signal },
        )
      ).data.results,
  });
}

/** Active members of the company, for the panel, hiring manager and recruiter pickers. */
export function useCompanyPeople(company: string, enabled = true): UseQueryResult<CompanyPerson[]> {
  return useQuery<CompanyPerson[]>({
    queryKey: jobKeys.people(company),
    enabled,
    queryFn: async ({ signal }) =>
      (await api.get<{ results: CompanyPerson[] }>(cpath(company, "/jobs/people"), { signal })).data
        .results,
  });
}

export function useJobReviews(company: string, id: string, enabled = true) {
  return useQuery<JobReviewEntry[]>({
    queryKey: jobKeys.reviews(company, id),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<{ results: JobReviewEntry[] }>(cpath(company, `/jobs/${id}/reviews`), {
          signal,
        })
      ).data.results,
  });
}

/** Fields tab 1 can change. Experience is years + months (D09); the closing date is `YYYY-MM-DD`. */
export interface JobDetailsChange {
  title?: string;
  slug?: string;
  requisitionId?: string;
  locationIds?: string[];
  employmentTypeId?: string | null;
  expMin?: ExperienceValue;
  expMax?: ExperienceValue | null;
  openings?: number;
  salaryMin?: number | null;
  salaryMax?: number | null;
  showSalary?: boolean;
  description?: string;
  responsibilities?: string;
  requirements?: string;
  skills?: string[];
  hiringManagerId?: string | null;
  recruiterIds?: string[];
  closingDate?: string | null;
}

export interface JobSettingsChange {
  defaultSenderId?: string | null;
  visibility?: JobVisibility;
  oneApplicationPerEmail?: boolean;
  confirmationMessage?: string;
}

export interface JobPanelChange {
  panelIds: string[];
  scoreMax: number;
  rounds: JobRound[];
}

export interface JobCreateInput {
  requisitionId: string;
  title?: string;
  openings?: number;
}

/** The PATCH answer: the post plus whether the edit sent it back to review. */
export type JobSaveResult = JobDetail & { sentBackToReview?: boolean };

type Stamped = { expectedUpdatedAt?: string };

export function useCreateJob(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<JobCreateInput, JobDetail>({
    mutationFn: async (input, ctx) =>
      (
        await api.post<JobDetail>(cpath(company, "/jobs"), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs", company] }),
  });
}

function useJobWrite<TVars>(
  company: string,
  id: string,
  method: "patch" | "put" | "post",
  path: string,
) {
  const qc = useQueryClient();
  return useIdempotentMutation<TVars, JobSaveResult>({
    mutationFn: async (vars, ctx) =>
      (
        await api.request<JobSaveResult>({
          method,
          url: cpath(company, `/jobs/${id}${path}`),
          data: vars,
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(jobKeys.detail(company, id), data);
      void qc.invalidateQueries({ queryKey: ["jobs", company, "list"] });
    },
  });
}

export const useSaveJobDetails = (company: string, id: string) =>
  useJobWrite<JobDetailsChange & Stamped>(company, id, "patch", "");
export const useSaveJobSettings = (company: string, id: string) =>
  useJobWrite<JobSettingsChange & Stamped>(company, id, "patch", "/settings");
export const useSaveJobPanel = (company: string, id: string) =>
  useJobWrite<JobPanelChange & Stamped>(company, id, "put", "/panel");

/** Body of the review/state actions: comment (send back, optional elsewhere), closing date (reopen). */
export interface JobActionBody {
  comment?: string;
  closingDate?: string;
}

const ACTION_PATH: Record<Exclude<JobAction, "clone">, string> = {
  submit_review: "submit-review",
  approve: "approve",
  send_back: "send-back",
  publish: "publish",
  pause: "pause",
  resume: "resume",
  close: "close",
  reopen: "reopen",
  archive: "archive",
};

export function useJobAction(company: string, id: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<
    { action: Exclude<JobAction, "clone"> } & JobActionBody,
    JobDetail
  >({
    mutationFn: async ({ action, ...body }, ctx) =>
      (
        await api.post<JobDetail>(cpath(company, `/jobs/${id}/${ACTION_PATH[action]}`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(jobKeys.detail(company, id), data);
      void qc.invalidateQueries({ queryKey: ["jobs", company] });
    },
  });
}

export function useCloneJob(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ id: string }, JobDetail>({
    mutationFn: async ({ id }, ctx) =>
      (
        await api.post<JobDetail>(
          cpath(company, `/jobs/${id}/clone`),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs", company] }),
  });
}

export type BulkJobAction = "close" | "pause";

export async function bulkJobs(
  company: string,
  action: BulkJobAction,
  body: { ids: string[] } | { filter: Record<string, string> },
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `/jobs/bulk/${action}`),
    body,
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}

export type QrFormat = "png" | "svg";

/** Fetch the QR image of a job's public link (the bytes, for a download or the poster). */
export async function fetchJobQr(
  company: string,
  id: string,
  format: QrFormat,
): Promise<Blob> {
  const res = await api.get<Blob>(cpath(company, `/jobs/${id}/qr/${format}`), {
    responseType: "blob",
  });
  return res.data;
}

// --- Rehire defaults (U57): `GET/PUT settings/rehire-defaults`, jobs.defaults.manage ---

export interface RehireDefaultsOption {
  id: string;
  name: string;
}

export interface RehireDefaults {
  stageTemplate: RehireDefaultsOption | null;
  formTemplate: RehireDefaultsOption | null;
  visibility: JobVisibility;
  updatedAt: string;
  options: { stageTemplates: RehireDefaultsOption[]; formTemplates: RehireDefaultsOption[] };
  noTestSet: boolean;
}

export interface RehireDefaultsInput {
  stageTemplateId: string | null;
  formTemplateId: string | null;
  visibility: JobVisibility;
  expectedUpdatedAt?: string;
}

export function useRehireDefaults(company: string, enabled = true): UseQueryResult<RehireDefaults> {
  return useQuery<RehireDefaults>({
    queryKey: jobKeys.rehireDefaults(company),
    enabled,
    queryFn: async ({ signal }) =>
      (await api.get<RehireDefaults>(cpath(company, "/settings/rehire-defaults"), { signal })).data,
  });
}

export function useSaveRehireDefaults(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<RehireDefaultsInput, RehireDefaults>({
    mutationFn: async (input, ctx) =>
      (
        await api.put<RehireDefaults>(cpath(company, "/settings/rehire-defaults"), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => qc.setQueryData(jobKeys.rehireDefaults(company), data),
  });
}

/** Makes the "Rehire - short form" template (once) and selects it. */
export function useCreateStandardRehireForm(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<void, RehireDefaults>({
    mutationFn: async (_input, ctx) =>
      (
        await api.post<RehireDefaults>(
          cpath(company, "/settings/rehire-defaults/standard-form"),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(jobKeys.rehireDefaults(company), data);
      void qc.invalidateQueries({ queryKey: ["form-templates", company] });
    },
  });
}

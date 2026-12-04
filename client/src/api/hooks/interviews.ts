import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";

// Interviews API (U21). Query keys follow AS-43: ["interviews", company, "list" | "application", ...];
// every write invalidates ["interviews", company] and the applicant drawer (["applications", company]).

export type InterviewMode = "in_person" | "virtual";
export type InterviewState = "scheduled" | "postponed" | "cancelled" | "completed";
export type InterviewResponse = "awaiting" | "confirmed" | "declined";
export type Attendance = "present" | "absent";

/** One row of the interview list; also what every write returns. Times are ISO-8601 UTC. */
export interface InterviewRow {
  id: string;
  applicationId: string;
  number: string;
  candidateName: string;
  jobId: string;
  jobTitle: string;
  roundNo: number;
  roundName: string;
  startsAt: string;
  durationMinutes: number;
  mode: InterviewMode;
  venue: string;
  meetingUrl: string;
  candidateNote: string;
  state: InterviewState;
  /** Interview day (U25): null until the candidate is marked at the desk. */
  attendance?: Attendance | null;
  response: InterviewResponse;
  responseReason: string;
  respondedAt: string | null;
  responseSource: "candidate" | "staff" | null;
  batchId: string | null;
  invitedAt: string | null;
  /** Declined while still scheduled: the recruiter must act (shown red). */
  flagged: boolean;
  senderId: string | null;
  updatedAt: string;
}

export const INTERVIEWS_ENDPOINT = "/interviews";

const keys = {
  all: (company: string) => ["interviews", company] as const,
  forApplication: (company: string, applicationId: string) =>
    ["interviews", company, "application", applicationId] as const,
};
export { keys as interviewKeys };

function useInvalidate(company: string) {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: keys.all(company) });
    void qc.invalidateQueries({ queryKey: ["applications", company] });
    void qc.invalidateQueries({ queryKey: ["history", company] });
    void qc.invalidateQueries({ queryKey: ["messages", company] });
  };
}

/** The interviews of one application (the drawer tab), oldest round first. */
export function useApplicationInterviews(
  company: string,
  applicationId: string,
): UseQueryResult<InterviewRow[], ApiError> {
  return useQuery<InterviewRow[], ApiError>({
    queryKey: keys.forApplication(company, applicationId),
    queryFn: () =>
      api
        .get<{ results: InterviewRow[] }>(cpath(company, INTERVIEWS_ENDPOINT), {
          params: { applicationId, sort: "roundNo", pageSize: "100" },
        })
        .then((r) => r.data.results),
  });
}

// --- writes ----------------------------------------------------------------------------------

export interface MailInput {
  senderId?: string | null;
  cc?: string[];
  bcc?: string[];
}

export interface PlaceInput {
  mode: InterviewMode;
  venue?: string;
  meetingUrl?: string;
}

export interface ScheduleInput extends MailInput, PlaceInput {
  roundNo: number;
  startsAt: string;
  durationMinutes: number;
  candidateNote?: string;
}

export function useScheduleInterview(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ applicationId: string } & ScheduleInput, InterviewRow>({
    mutationFn: ({ applicationId, ...body }, ctx) =>
      api
        .post<InterviewRow>(cpath(company, `/applications/${applicationId}/interviews`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export interface RescheduleInput extends MailInput {
  startsAt?: string;
  durationMinutes?: number;
  mode?: InterviewMode;
  venue?: string;
  meetingUrl?: string;
  candidateNote?: string;
  expectedUpdatedAt?: string;
}

export function useRescheduleInterview(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string } & RescheduleInput, InterviewRow>({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .patch<InterviewRow>(cpath(company, `/interviews/${id}`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export interface ReasonInput extends MailInput {
  reason: string;
  expectedUpdatedAt?: string;
}

function useReasonAction(company: string, action: "postpone" | "cancel") {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string } & ReasonInput, InterviewRow>({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .post<InterviewRow>(cpath(company, `/interviews/${id}/${action}`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export const usePostponeInterview = (company: string) => useReasonAction(company, "postpone");
export const useCancelInterview = (company: string) => useReasonAction(company, "cancel");

/** A phone-in answer entered by staff (response_source "staff"). */
export function useSetInterviewResponse(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<
    { id: string; response: "confirmed" | "declined"; reason?: string },
    InterviewRow
  >({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .post<InterviewRow>(cpath(company, `/interviews/${id}/response`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

// --- bulk ------------------------------------------------------------------------------------

type SelectionBody = { ids: string[] } | { filter: Record<string, string> };

export interface BulkScheduleInput extends MailInput, PlaceInput {
  roundNo: number;
  /** ISO calendar date "YYYY-MM-DD" (IST). */
  date: string;
  /** 24-hour "HH:mm" (IST). */
  firstSlot: string;
  gapMinutes: number;
  breakStart?: string;
  breakEnd?: string;
  candidateNote?: string;
  /** Edited slots, in the order shown; the server uses them as given. */
  slots?: { applicationId: string; startsAt: string }[];
}

export interface SlotPreviewRow {
  applicationId: string;
  number: string;
  candidateName: string;
  eligible: boolean;
  /** Why this applicant cannot be scheduled (empty when eligible). */
  reason: string;
  startsAt: string | null;
  endsAt: string | null;
}

export interface SlotPreview {
  jobId: string | null;
  jobTitle: string;
  slots: SlotPreviewRow[];
}

export type BulkPreviewInput = Omit<BulkScheduleInput, "slots" | "senderId" | "cc" | "bcc">;

/** The computed slots; nothing is written. */
export function previewBulkSlots(
  company: string,
  selection: SelectionBody,
  input: BulkPreviewInput,
): Promise<SlotPreview> {
  return api
    .post<SlotPreview>(cpath(company, "/interviews/bulk-schedule/preview"), {
      ...selection,
      ...input,
    })
    .then((r) => r.data);
}

export type BulkScheduleResult = BulkResult & { batchId: string | null };

export function bulkScheduleInterviews(
  company: string,
  selection: SelectionBody,
  input: BulkScheduleInput,
  idempotencyKey?: string,
): Promise<BulkScheduleResult> {
  return api
    .post<BulkScheduleResult>(
      cpath(company, "/interviews/bulk-schedule"),
      { ...selection, ...input },
      { idempotencyKey },
    )
    .then((r) => r.data);
}

// --- the candidate's status page (public, token in the path, device cookie) ----------------------

/** What the status page receives for the `interviews` section (CONTRACTS 6; nothing internal). */
export interface StatusInterviewItem {
  id: string;
  roundName: string;
  startsAt: string;
  endsAt: string;
  mode: InterviewMode;
  venue: string;
  meetingUrl: string;
  candidateNote: string;
  writtenTestFirst: boolean;
  state: "scheduled" | "postponed" | "cancelled";
  response: InterviewResponse;
  responseReason: string;
  canRespond: boolean;
  /** Relative to /api/v1/public/applications/<token>/ */
  icsUrl: string;
}
export interface StatusInterviewsSection {
  items: StatusInterviewItem[];
}

export function answerInterviewPublic(
  token: string,
  interviewId: string,
  answer: { response: "confirmed" } | { response: "declined"; reason: string },
  idempotencyKey?: string,
): Promise<StatusInterviewsSection> {
  const base = `/public/applications/${encodeURIComponent(token)}/interviews/${interviewId}`;
  const call =
    answer.response === "confirmed"
      ? api.post<StatusInterviewsSection>(`${base}/confirm`, {}, { idempotencyKey })
      : api.post<StatusInterviewsSection>(
          `${base}/decline`,
          { reason: answer.reason },
          { idempotencyKey },
        );
  return call.then((r) => r.data);
}

export function interviewIcsUrl(token: string, icsUrl: string): string {
  return `/api/v1/public/applications/${encodeURIComponent(token)}/${icsUrl}`;
}

// --- interview day (U25) -----------------------------------------------------------------------

export type DecisionValue = "qualified" | "not_qualified" | "on_hold";

export interface BatchSlot {
  interviewId: string;
  applicationId: string;
  number: string;
  candidateName: string;
  startsAt: string;
  durationMinutes: number;
  state: InterviewState;
  response: InterviewResponse;
  attendance: Attendance | null;
  /** The decision that counts, once the panel recorded one (only for packet viewers). */
  decision: DecisionValue | null;
  isOpen: boolean;
  updatedAt: string;
}

/** One interview day: GET /interview-batches/<id>. Slots are in start order, no contact details. */
export interface BatchDay {
  id: string;
  jobId: string;
  jobTitle: string;
  roundNo: number;
  roundName: string;
  /** ISO calendar date "YYYY-MM-DD". */
  date: string;
  mode: InterviewMode;
  venue: string;
  meetingUrl: string;
  can: { attendance: boolean; packet: boolean; scores: boolean };
  counts: { total: number; present: number; absent: number; unmarked: number };
  slots: BatchSlot[];
}

const dayKeys = {
  batch: (company: string, batchId: string) => ["interviews", company, "batch", batchId] as const,
};

export function useBatchDay(company: string, batchId: string): UseQueryResult<BatchDay, ApiError> {
  return useQuery<BatchDay, ApiError>({
    queryKey: dayKeys.batch(company, batchId),
    queryFn: () =>
      api.get<BatchDay>(cpath(company, `/interview-batches/${batchId}`)).then((r) => r.data),
  });
}

/** Present or absent at the desk. A repeat of the same value is a 409 the screen avoids sending. */
export function useSetAttendance(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string; attendance: Attendance }, InterviewRow>({
    mutationFn: ({ id, attendance }, ctx) =>
      api
        .post<InterviewRow>(
          cpath(company, `/interviews/${id}/attendance`),
          { attendance },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

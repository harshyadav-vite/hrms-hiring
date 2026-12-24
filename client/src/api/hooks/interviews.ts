import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { API_BASE } from "@/api/apiBase";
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
  /** The application is still open (attendance can only be marked on an open one). */
  isOpen?: boolean;
  /** What the viewer holds on this row's job (the list only; not in a write's answer). */
  can?: { packet: boolean; attendance: boolean };
  /** The panel's latest decision, only where the viewer may open the packet. */
  decision?: DecisionValue | null;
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

/**
 * The salary query lives under its own root, not under ["interviews", company], so the broad
 * invalidation after an unrelated mutation cannot trigger another (logged) read of the figure.
 */
export const salaryKey = (company: string, applicationId: string) =>
  ["negotiated-salary", company, applicationId] as const;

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

/** How many interviews sit on jobs where the caller holds a panel seat ("My panels"). */
export function useMyPanelInterviewCount(company: string): UseQueryResult<number, ApiError> {
  return useQuery<number, ApiError>({
    queryKey: [...keys.all(company), "my-panels-count"],
    queryFn: () =>
      api
        .get<{ count: number }>(cpath(company, INTERVIEWS_ENDPOINT), {
          params: { mine: "panel", pageSize: "25" },
        })
        .then((r) => r.data.count),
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
  return `${API_BASE}/public/applications/${encodeURIComponent(token)}/${icsUrl}`;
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
  /** The written-test state, only for someone who may enter scores. */
  test?: "marks" | "did_not_take" | null;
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

// --- the interview packet (U25 C2) -------------------------------------------------------------

export interface PersonRef {
  id: string;
  name: string;
}

export interface DecisionRow {
  id: string;
  interviewId: string;
  roundNo: number;
  roundName: string;
  decision: DecisionValue;
  score: number;
  panelPresent: PersonRef[];
  /** Team-only text. */
  note: string;
  decidedBy: PersonRef | null;
  decidedAt: string;
  changeReason: string;
  supersedesId: string | null;
  /** True for the entry that counts (one per interview). */
  isLatest: boolean;
}

export interface TestScore {
  attended: boolean;
  marks: number | null;
  maxMarks: number;
  passMarks: number | null;
  passed: boolean | null;
  setLabel: string;
  remark: string;
  enteredBy: string;
  enteredAt: string;
}

export interface PacketPayload {
  applicationId: string;
  jobId: string;
  summary: {
    number: string;
    candidateName: string;
    /** Masked unless the viewer holds applications.contact.view. */
    email: string;
    phone: string;
    contactMasked: boolean;
    jobTitle: string;
    experience: { years: number; months: number } | null;
    currentEmployer: string;
    stage: string;
    stageLabel: string;
    isOpen: boolean;
  };
  interview: {
    id: string;
    roundNo: number;
    roundName: string;
    startsAt: string;
    durationMinutes: number;
    mode: InterviewMode;
    venue: string;
    state: InterviewState;
    attendance: Attendance | null;
    batchId: string | null;
  } | null;
  testScore: TestScore | null;
  /** Same shape as the applicant Answers tab; compensation answers are ids only. */
  form: {
    formVersionId: string;
    schema: Record<string, unknown>;
    answers: Record<string, unknown>;
    sensitiveQuestionIds: string[];
    canUnmask: boolean;
  };
  resume: { documentId: string; filename: string; sizeBytes: number | null } | null;
  decisions: DecisionRow[];
  scoreMax: number;
  /** Active panel members of the job (for "panel present"). */
  panel: PersonRef[];
  /** Only when and by whom: never the amount. */
  salaryForwarded: { forwardedAt: string; forwardedBy: string } | null;
  canDecide: boolean;
  canForwardSalary: boolean;
  decideBlockedReason: string;
  canAttend: boolean;
  /** The viewer holds assessments.score on this job. */
  canScore: boolean;
  /** Paper labels come only with `canScore`. */
  testSet: {
    hasTestSet: boolean;
    maxMarks: number | null;
    passMarks: number | null;
    setLabels: string[];
  };
  can: { print: boolean; salaryView: boolean };
}

const packetKey = (company: string, interviewId: string) =>
  ["interviews", company, "packet", interviewId] as const;

export function usePacket(
  company: string,
  interviewId: string,
): UseQueryResult<PacketPayload, ApiError> {
  return useQuery<PacketPayload, ApiError>({
    queryKey: packetKey(company, interviewId),
    queryFn: () =>
      api
        .get<PacketPayload>(cpath(company, `/interviews/${interviewId}/packet`))
        .then((r) => r.data),
  });
}

/** The decisions of one application (the drawer tab) come with its packet. */
export function useApplicationPacket(
  company: string,
  applicationId: string,
): UseQueryResult<PacketPayload, ApiError> {
  return useQuery<PacketPayload, ApiError>({
    queryKey: ["interviews", company, "packet-app", applicationId],
    queryFn: () =>
      api
        .get<PacketPayload>(cpath(company, `/applications/${applicationId}/packet`))
        .then((r) => r.data),
  });
}

// --- decisions (U25 C3) ------------------------------------------------------------------------

export interface DecisionInput {
  decision: DecisionValue;
  /** One decimal, 0..job score max. */
  score: number;
  panelPresentIds: string[];
  note?: string;
  /** Required once a decision exists for the interview. */
  changeReason?: string;
}

export function useRecordDecision(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string } & DecisionInput, DecisionRow>({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .post<DecisionRow>(cpath(company, `/interviews/${id}/decision`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

// --- negotiated salary (U25 C4) ----------------------------------------------------------------

export type SalaryBasis = "per_month" | "per_annum" | "ctc_per_annum";

export interface SalaryInput {
  /** Whole rupees. */
  amount: number;
  basis: SalaryBasis;
  note?: string;
  correctionReason?: string;
}

/** What the forwarder gets back: when and by whom, never the figure. */
export interface SalaryForwarded {
  forwardedAt: string;
  forwardedBy: string;
}

export function useForwardSalary(company: string) {
  const invalidate = useInvalidate(company);
  return useIdempotentMutation<{ id: string } & SalaryInput, SalaryForwarded>({
    mutationFn: ({ id, ...body }, ctx) =>
      api
        .post<SalaryForwarded>(cpath(company, `/interviews/${id}/negotiated-salary`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: invalidate,
  });
}

export interface SalaryEntry {
  id: string;
  amount: number;
  basis: SalaryBasis;
  note: string;
  interviewId: string;
  roundNo: number;
  forwardedBy: string;
  forwardedAt: string;
  correctionReason: string;
  isLatest: boolean;
}

/**
 * HR admin only. Every read is logged by the server, so this never refetches on focus or on a
 * timer and keeps nothing in the cache once the tab is closed.
 */
export function useNegotiatedSalary(
  company: string,
  applicationId: string,
  enabled = true,
): UseQueryResult<{ applicationId: string; entries: SalaryEntry[] }, ApiError> {
  return useQuery<{ applicationId: string; entries: SalaryEntry[] }, ApiError>({
    queryKey: salaryKey(company, applicationId),
    queryFn: () =>
      api
        .get<{ applicationId: string; entries: SalaryEntry[] }>(
          cpath(company, `/applications/${applicationId}/negotiated-salary`),
        )
        .then((r) => r.data),
    enabled,
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  });
}

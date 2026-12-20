import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import { saveResponse } from "@/shared/utils/download";
import type { ListResponse } from "@/shared/hooks/useListQuery";

// Offer letter templates API (U14), staff only. Lists follow AS-43: ["offer-templates", company, ...].
// There is no salary merge field and there never will be: pay is not in the letter (I04).

export interface TemplateVersion {
  id: string;
  version: number;
  isDraftSeed: boolean;
  salaryCheckPassed: boolean;
  createdAt: string;
}

export interface OfferTemplateRow {
  id: string;
  name: string;
  version: number;
  versionCount: number;
  isDraftSeed: boolean;
  salaryCheckPassed: boolean;
  mergeFields: string[];
  documentId: string;
  fileName: string;
  sizeBytes: number;
  createdAt: string;
  updatedAt: string;
  /** Only on the detail, upload and check answers. */
  versions?: TemplateVersion[];
}

export interface MergeFieldHelp {
  name: string;
  description: string;
}

export interface CheckResult {
  template: OfferTemplateRow;
  passed: boolean;
  unsafe: string | null;
  unknownFields: string[];
  /** The lines that mention pay (salary-word check, I04). */
  lines: string[];
  fields: string[];
}

export interface PreviewResult {
  templateId: string;
  documentId: string;
  fileName: string;
  pageCount: number;
}

export interface JobOfferTemplate {
  /** What was picked in tab 6. */
  template: OfferTemplateRow | null;
  /** What letters will use: the latest version of the same name that passed its checks. */
  effective: OfferTemplateRow | null;
}

export const offerKeys = {
  all: (company: string) => ["offer-templates", company] as const,
  fields: (company: string) => ["offer-templates", company, "fields"] as const,
  options: (company: string) => ["offer-templates", company, "options"] as const,
  job: (company: string, jobId: string) => ["offer-templates", company, "job", jobId] as const,
};

export function useMergeFields(company: string) {
  return useQuery({
    queryKey: offerKeys.fields(company),
    staleTime: 60 * 60 * 1000,
    queryFn: async () =>
      (await api.get<{ fields: MergeFieldHelp[] }>(cpath(company, "/offer-templates/fields"))).data
        .fields,
  });
}

/** The latest version of every template, for pickers. */
export function useOfferTemplateOptions(company: string, enabled = true) {
  return useQuery({
    queryKey: offerKeys.options(company),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<ListResponse<OfferTemplateRow>>(cpath(company, "/offer-templates"), {
          params: { pageSize: "100", sort: "name" },
          signal,
        })
      ).data.results,
  });
}

export function useOfferTemplate(company: string, id: string | null) {
  return useQuery({
    queryKey: [...offerKeys.all(company), "detail", id] as const,
    enabled: id !== null,
    queryFn: async () =>
      (await api.get<OfferTemplateRow>(cpath(company, `/offer-templates/${id}`))).data,
  });
}

export interface TemplateUpload {
  file: File;
  name: string;
}

export function useUploadOfferTemplate(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<TemplateUpload, OfferTemplateRow>({
    mutationFn: async ({ file, name }, ctx) => {
      const body = new FormData();
      body.append("file", file);
      if (name.trim()) body.append("name", name.trim());
      return (
        await api.post<OfferTemplateRow>(cpath(company, "/offer-templates"), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: offerKeys.all(company) }),
  });
}

export function useCheckOfferTemplate(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string, CheckResult>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<CheckResult>(
          cpath(company, `/offer-templates/${id}/check`),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: offerKeys.all(company) }),
  });
}

export function usePreviewOfferTemplate(company: string) {
  return useIdempotentMutation<string, PreviewResult>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<PreviewResult>(
          cpath(company, `/offer-templates/${id}/preview`),
          {},
          // LibreOffice can take up to two minutes under load (the server stops it at 120 s).
          { idempotencyKey: ctx.idempotencyKey, timeout: 150_000 },
        )
      ).data,
  });
}

export function useJobOfferTemplate(company: string, jobId: string) {
  return useQuery({
    queryKey: offerKeys.job(company, jobId),
    queryFn: async ({ signal }) =>
      (
        await api.get<JobOfferTemplate>(cpath(company, `/jobs/${jobId}/offer-template`), {
          signal,
        })
      ).data,
  });
}

export function useSetJobOfferTemplate(company: string, jobId: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string | null, JobOfferTemplate>({
    mutationFn: async (templateId, ctx) =>
      (
        await api.put<JobOfferTemplate>(
          cpath(company, `/jobs/${jobId}/offer-template`),
          { templateId },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(offerKeys.job(company, jobId), data);
      void qc.invalidateQueries({ queryKey: ["jobs", company] });
    },
  });
}

// --- Offer letters (U27) ----------------------------------------------------------------------
// Staff: preview and release (offers.release), the letters of an application (offers.view), revise
// and withdraw (offers.release). Candidate: the `offer` status section and its answers. There is no
// salary anywhere in these types: pay is never in a letter, an email or a status page (I04).

export type LetterState = "released" | "accepted" | "declined" | "withdrawn" | "superseded";

export interface OfferLetterRow {
  id: string;
  referenceNo: string;
  state: LetterState;
  designation: string;
  /** ISO dates. */
  joiningDate: string;
  acceptBy: string;
  /** Accept-by passed and no answer (I05): a staff flag only. */
  overdue: boolean;
  releasedAt: string;
  releasedByName: string;
  documentId: string;
  templateName: string;
  templateVersion: number;
  supersedesId: string | null;
  reviseReason: string;
  withdrawReason: string;
  withdrawnAt: string | null;
  respondedAt: string | null;
  responseReason: string;
  acceptedName: string;
}

export interface HiringRecordInfo {
  available: boolean;
  documentId?: string;
  generatedAt?: string;
}

export interface OfferLetters {
  letters: OfferLetterRow[];
  canRelease: boolean;
  /** `release` for a first letter, `revise` while one is out; null when nothing can be done. */
  mode: "release" | "revise" | null;
  release: { eligible: boolean; reason: string | null; code: string | null };
  template: { name: string; version: number; isDraftSeed: boolean } | null;
  /** Only for holders of hiring_record.view (HR admin). */
  hiringRecord: HiringRecordInfo | null;
}

export interface LetterInput {
  designation: string;
  /** ISO dates. */
  joiningDate: string;
  acceptBy: string;
  senderId: string | null;
  /** A row of the Signatories master; its name and title are copied into the letter. */
  signatoryId?: string | null;
}

export interface LetterPreview {
  previewId: string;
  documentId: string;
  fileName: string;
  templateName: string;
  templateVersion: number;
  offerDate: string;
  /** `OPENINGS_EXCEEDED` (I08) and `DRAFT_TEMPLATE`. */
  warnings: string[];
}

export const letterKeys = {
  // AS-43: the domain is the first endpoint path segment, so every application mutation refreshes it.
  all: (company: string) => ["applications", company, "offer-letters"] as const,
  application: (company: string, applicationId: string) =>
    ["applications", company, "offer-letters", applicationId] as const,
};

export function useOfferLetters(company: string, applicationId: string, enabled = true) {
  return useQuery({
    queryKey: letterKeys.application(company, applicationId),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<OfferLetters>(
          cpath(company, `/applications/${applicationId}/offer-letters`),
          {
            signal,
          },
        )
      ).data,
  });
}

function useRefreshOffers(company: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: letterKeys.all(company) }),
      qc.invalidateQueries({ queryKey: ["applications", company] }),
      qc.invalidateQueries({ queryKey: ["messages", company] }),
      qc.invalidateQueries({ queryKey: ["documents", company] }),
    ]);
}

/**
 * Preview, release and revise convert the letter with LibreOffice, which can need a minute or two
 * on a cold start (the server waits up to 300 s for its turn and stops a conversion at 120 s). The
 * default 60 s request timeout would show "check your connection" while the server is still
 * working, so these three calls wait longer (BUG-U33 note).
 */
export const LETTER_REQUEST_TIMEOUT_MS = 180_000;

export function usePreviewLetter(company: string, applicationId: string) {
  return useIdempotentMutation<LetterInput, LetterPreview>({
    mutationFn: async (input, ctx) =>
      (
        await api.post<LetterPreview>(
          cpath(company, `/applications/${applicationId}/offer-letter/preview`),
          input,
          { idempotencyKey: ctx.idempotencyKey, timeout: LETTER_REQUEST_TIMEOUT_MS },
        )
      ).data,
  });
}

export interface ReleaseResult {
  letter: OfferLetterRow;
  warnings: string[];
}

export function useReleaseLetter(company: string, applicationId: string) {
  const refresh = useRefreshOffers(company);
  return useIdempotentMutation<{ previewId: string }, ReleaseResult>({
    mutationFn: async (body, ctx) =>
      (
        await api.post<ReleaseResult>(
          cpath(company, `/applications/${applicationId}/offer-letter/release`),
          body,
          { idempotencyKey: ctx.idempotencyKey, timeout: LETTER_REQUEST_TIMEOUT_MS },
        )
      ).data,
    onSettled: refresh,
  });
}

export function useReviseLetter(company: string) {
  const refresh = useRefreshOffers(company);
  return useIdempotentMutation<
    { letterId: string; previewId: string; reason: string },
    ReleaseResult
  >({
    mutationFn: async ({ letterId, ...body }, ctx) =>
      (
        await api.post<ReleaseResult>(cpath(company, `/offer-letters/${letterId}/revise`), body, {
          idempotencyKey: ctx.idempotencyKey,
          timeout: LETTER_REQUEST_TIMEOUT_MS,
        })
      ).data,
    onSettled: refresh,
  });
}

export function useWithdrawLetter(company: string) {
  const refresh = useRefreshOffers(company);
  return useIdempotentMutation<{ letterId: string; reason: string }, { letter: OfferLetterRow }>({
    mutationFn: async ({ letterId, reason }, ctx) =>
      (
        await api.post<{ letter: OfferLetterRow }>(
          cpath(company, `/offer-letters/${letterId}/withdraw`),
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSettled: refresh,
  });
}

/** The hiring record PDF (HR admin): the server logs every read. */
export function hiringRecordPath(company: string, applicationId: string): string {
  return cpath(company, `/applications/${applicationId}/hiring-record.pdf`);
}

// --- The candidate's side (status link + trusted device; no sign-in) --------------------------

export interface OfferSection {
  state: LetterState;
  referenceNo: string;
  designation: string;
  joiningDate: string;
  acceptBy: string;
  /** Always false for the candidate (I05). */
  overdue: boolean;
  /** Relative to the status API of the token; null once the letter was withdrawn. */
  documentPath: string | null;
  canRespond: boolean;
}

const PUBLIC = { skipAuthRefresh: true, silentAuthFailure: true } as const;

function publicOffer(token: string, path = ""): string {
  return `/public/applications/${encodeURIComponent(token)}/offer${path}`;
}

export function publicOfferPdfPath(token: string): string {
  return publicOffer(token, "/pdf");
}

export async function acceptOffer(
  token: string,
  body: { accept: boolean; fullName: string },
): Promise<OfferSection> {
  return (await api.post<OfferSection>(publicOffer(token, "/accept"), body, PUBLIC)).data;
}

export async function declineOffer(token: string, reason: string): Promise<OfferSection> {
  return (await api.post<OfferSection>(publicOffer(token, "/decline"), { reason }, PUBLIC)).data;
}

/** The letter as an attachment (the server logs the download). */
export async function downloadOfferLetter(token: string): Promise<void> {
  const res = await api.get<Blob>(`${publicOffer(token, "/pdf")}?download=1`, {
    responseType: "blob",
    ...PUBLIC,
  });
  saveResponse(res, "offer-letter.pdf");
}

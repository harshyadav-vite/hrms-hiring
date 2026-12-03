import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { AnswerMap, FormSchema } from "@/form-engine/schema";
import type { BulkResult } from "@/shared/components/bulk/types";
import { filenameFromDisposition, saveResponse } from "@/shared/utils/download";

// Staff file endpoints (CONTRACTS 4.12): GET /c/<co>/documents/<id>/view | download, POST …/printed.
// Nothing is public by path; access is decided and logged on the server.

export interface LoadedDocument {
  data: ArrayBuffer;
  contentType: string;
  filename: string;
}

function toLoaded(
  res: { data: ArrayBuffer; headers: Record<string, unknown> },
  fallbackName: string,
): LoadedDocument {
  const ct = res.headers["content-type"];
  return {
    data: res.data,
    contentType:
      typeof ct === "string"
        ? ct.split(";")[0]?.trim().toLowerCase() || "application/octet-stream"
        : "application/octet-stream",
    filename: filenameFromDisposition(res.headers["content-disposition"], fallbackName),
  };
}

/** Inline view of a staff document as bytes (the viewer renders them; records `document.viewed`). */
export async function fetchCompanyDocument(
  company: string,
  documentId: string,
): Promise<LoadedDocument> {
  const res = await api.get<ArrayBuffer>(
    cpath(company, `/documents/${encodeURIComponent(documentId)}/view`),
    { responseType: "arraybuffer" },
  );
  return toLoaded(res, "document");
}

/** Any public-or-staff path under /api/v1 (for example the candidate's own offer PDF). */
export async function fetchPath(path: string): Promise<LoadedDocument> {
  const res = await api.get<ArrayBuffer>(path.startsWith("/") ? path : `/${path}`, {
    responseType: "arraybuffer",
  });
  return toLoaded(res, "document");
}

/** Attachment download (records `document.downloaded`). */
export async function downloadCompanyDocument(company: string, documentId: string): Promise<void> {
  const res = await api.get<Blob>(
    cpath(company, `/documents/${encodeURIComponent(documentId)}/download`),
    { responseType: "blob" },
  );
  saveResponse(res, "document");
}

/** Tell the server a print happened (records `document.printed`). */
export async function markDocumentPrinted(company: string, documentId: string): Promise<void> {
  await api.post(cpath(company, `/documents/${encodeURIComponent(documentId)}/printed`), {});
}

// --- Document requests (U22) ---------------------------------------------------------------------
// Query keys: ["documents", company, "request" | "eligibility", applicationId]. Staff writes also
// refresh ["applications", company] (the stage moves) and ["messages", company] (sent history).

export type ItemState = "waiting" | "uploaded" | "verified" | "needs_reupload";
export type RequestState = "sent" | "submitted" | "sent_back" | "verified" | "cancelled";

export interface RequestItemFile {
  documentId: string;
  filename: string;
  contentType: string;
  sizeBytes: number;
}

export interface RequestItem {
  submissionId: string;
  itemId: string;
  label: string;
  type: string;
  required: boolean;
  state: ItemState;
  reason: string;
  files: RequestItemFile[];
  answer: unknown;
  verifiedBy: string | null;
  verifiedAt: string | null;
}

export interface DocumentRequestView {
  id: string;
  state: RequestState;
  /** ISO date (YYYY-MM-DD), the last day to upload. */
  dueDate: string;
  overdue: boolean;
  requestedBy: string;
  requestedAt: string;
  submittedAt: string | null;
  verifiedAt: string | null;
  sentBackAt: string | null;
  schema: FormSchema;
  items: RequestItem[];
}

export interface Eligibility {
  eligible: boolean;
  reason?: string;
}

export interface RequestInput {
  schema?: FormSchema;
  dueDate?: string | null;
  senderId?: string | null;
  cc?: string[];
  bcc?: string[];
}

export const documentKeys = {
  all: (company: string) => ["documents", company] as const,
  request: (company: string, applicationId: string) =>
    ["documents", company, "request", applicationId] as const,
  eligibility: (company: string, applicationId: string) =>
    ["documents", company, "eligibility", applicationId] as const,
};

export function useDocumentRequest(company: string, applicationId: string, enabled = true) {
  return useQuery<DocumentRequestView | null, ApiError>({
    queryKey: documentKeys.request(company, applicationId),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<{ request: DocumentRequestView | null }>(
          cpath(company, `/applications/${applicationId}/document-request`),
          { signal },
        )
      ).data.request,
  });
}

export function useDocumentEligibility(company: string, applicationId: string, enabled = true) {
  return useQuery<Eligibility, ApiError>({
    queryKey: documentKeys.eligibility(company, applicationId),
    enabled,
    staleTime: 0,
    queryFn: async ({ signal }) =>
      (
        await api.get<Eligibility>(
          cpath(company, `/applications/${applicationId}/document-request/eligibility`),
          { signal },
        )
      ).data,
  });
}

function useRefreshStaff(company: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: documentKeys.all(company) }),
      qc.invalidateQueries({ queryKey: ["applications", company] }),
      qc.invalidateQueries({ queryKey: ["messages", company] }),
    ]);
}

export function useCreateDocumentRequest(company: string) {
  const refresh = useRefreshStaff(company);
  return useIdempotentMutation<{ applicationId: string } & RequestInput, DocumentRequestView>({
    mutationFn: ({ applicationId, ...body }, ctx) =>
      api
        .post<DocumentRequestView>(
          cpath(company, `/applications/${applicationId}/document-requests`),
          body,
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: refresh,
  });
}

export function bulkRequestDocuments(
  company: string,
  selection: { ids: string[] } | { filter: Record<string, string> },
  input: Omit<RequestInput, "schema">,
  idempotencyKey?: string,
): Promise<BulkResult> {
  return api
    .post<BulkResult>(
      cpath(company, "/applications/document-requests/bulk"),
      { ...selection, ...input },
      { idempotencyKey },
    )
    .then((r) => r.data);
}

export function useVerifyItem(company: string) {
  const refresh = useRefreshStaff(company);
  return useIdempotentMutation<{ submissionId: string }, DocumentRequestView>({
    mutationFn: ({ submissionId }, ctx) =>
      api
        .post<DocumentRequestView>(
          cpath(company, `/document-submissions/${submissionId}/verify`),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: refresh,
  });
}

export function useSendBackItem(company: string) {
  const refresh = useRefreshStaff(company);
  return useIdempotentMutation<{ submissionId: string; reason: string }, DocumentRequestView>({
    mutationFn: ({ submissionId, reason }, ctx) =>
      api
        .post<DocumentRequestView>(
          cpath(company, `/document-submissions/${submissionId}/send-back`),
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: refresh,
  });
}

export function useReturnRequest(company: string) {
  const refresh = useRefreshStaff(company);
  return useIdempotentMutation<
    { requestId: string; senderId?: string | null; cc?: string[]; bcc?: string[] },
    DocumentRequestView
  >({
    mutationFn: ({ requestId, ...body }, ctx) =>
      api
        .post<DocumentRequestView>(cpath(company, `/document-requests/${requestId}/return`), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
        .then((r) => r.data),
    onSettled: refresh,
  });
}

export function useCancelRequest(company: string) {
  const refresh = useRefreshStaff(company);
  return useIdempotentMutation<{ requestId: string; reason: string }, DocumentRequestView>({
    mutationFn: ({ requestId, reason }, ctx) =>
      api
        .post<DocumentRequestView>(
          cpath(company, `/document-requests/${requestId}/cancel`),
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSettled: refresh,
  });
}

// --- The candidate's side (status link + trusted device; no sign-in) ------------------------------

export type ItemStatusMap = Record<string, { state: ItemState; reason?: string }>;

/** What the status page's `documents` section carries (no staff names, no internal ids). */
export interface DocumentsSection {
  requestId: string;
  state: "sent" | "submitted" | "sent_back" | "verified";
  /** ISO date, the last day to upload. */
  dueDate: string;
  overdue: boolean;
  canEdit: boolean;
  canSubmit: boolean;
  schema: FormSchema;
  answers: AnswerMap;
  itemStatus: ItemStatusMap;
}

const PUBLIC = { skipAuthRefresh: true, silentAuthFailure: true } as const;

function publicPath(token: string, path: string): string {
  return `/public/applications/${encodeURIComponent(token)}/documents${path}`;
}

export function publicFilePath(token: string, documentId: string): string {
  return publicPath(token, `/files/${encodeURIComponent(documentId)}`);
}

export async function uploadPublicDocument(
  token: string,
  itemId: string,
  file: File,
): Promise<DocumentsSection> {
  const body = new FormData();
  body.append("itemId", itemId);
  body.append("file", file);
  return (await api.post<DocumentsSection>(publicPath(token, "/uploads"), body, PUBLIC)).data;
}

export async function savePublicAnswer(
  token: string,
  itemId: string,
  value: unknown,
): Promise<DocumentsSection> {
  return (
    await api.post<DocumentsSection>(
      publicPath(token, `/items/${encodeURIComponent(itemId)}/answer`),
      { value },
      PUBLIC,
    )
  ).data;
}

export async function removePublicFile(
  token: string,
  itemId: string,
  documentId: string,
): Promise<DocumentsSection> {
  return (
    await api.post<DocumentsSection>(
      publicPath(token, `/items/${encodeURIComponent(itemId)}/remove-file`),
      { documentId },
      PUBLIC,
    )
  ).data;
}

export async function submitPublicDocuments(token: string): Promise<DocumentsSection> {
  return (await api.post<DocumentsSection>(publicPath(token, "/submit"), {}, PUBLIC)).data;
}

/** The candidate's own file as an attachment (the server logs the download). */
export async function downloadPublicDocument(token: string, documentId: string): Promise<void> {
  const res = await api.get<Blob>(publicFilePath(token, documentId), {
    responseType: "blob",
    ...PUBLIC,
  });
  saveResponse(res, "document");
}

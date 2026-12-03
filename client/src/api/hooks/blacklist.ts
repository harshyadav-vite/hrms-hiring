import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";

// Blacklist API (U19). Entries are global (K01); the endpoints are mounted under the company only for
// the permission (AS-10). Values arrive masked: the browser never holds a plain email or phone from here.
// Keys follow AS-43: lists ["blacklist", company, "list", endpoint, params] (the DataTable owns them);
// every write invalidates ["blacklist", company].

export type BlacklistReason = "misconduct" | "fraudulent_documents" | "no_show_twice" | "other";

export interface BlacklistPerson {
  id: string;
  name: string;
}

export interface BlacklistEntry {
  id: string;
  /** "" when the entry blocks only a phone number. */
  emailMasked: string;
  /** "" when the entry blocks only an email. */
  phoneMasked: string;
  reason: BlacklistReason;
  reasonLabel: string;
  note: string;
  addedInCompany: { id: string; name: string };
  addedBy: BlacklistPerson | null;
  /** ISO-8601 UTC. */
  addedAt: string;
  removedAt: string | null;
  removedBy: BlacklistPerson | null;
  removeReason: string;
  active: boolean;
}

/** An entry returned for `?applicationId=`: which of that candidate's contacts it matches. */
export interface BlacklistMatch extends BlacklistEntry {
  matchedBy: { email: boolean; phone: boolean };
}

/** The add response: the entry plus what is still open for that contact. */
export interface BlacklistAdded extends BlacklistEntry {
  /** Open applications the viewer can see in this company. */
  openApplications: number;
  /** Open applications in other companies (a number only). */
  otherCompanyOpenApplications: number;
}

export interface OpenApplication {
  applicationId: string;
  number: string;
  jobTitle: string;
  stageLabel: string;
  /** ISO-8601 UTC. */
  submittedAt: string | null;
  companySlug: string;
}

export interface OpenApplications {
  results: OpenApplication[];
  otherCompanyCount: number;
}

export const BLACKLIST_ENDPOINT = "/blacklist";

export const blacklistKeys = {
  all: (company: string) => ["blacklist", company] as const,
  entry: (company: string, id: string) => ["blacklist", company, "detail", id, "entry"] as const,
  open: (company: string, id: string) => ["blacklist", company, "detail", id, "open"] as const,
  forApplication: (company: string, applicationId: string) =>
    ["blacklist", company, "detail", applicationId, "application"] as const,
};

/** Body of add: a contact typed by HR, or an application whose contact the server reads. */
export type BlacklistInput =
  | { email?: string; phone?: string; reason: BlacklistReason; note: string }
  | { applicationId: string; reason: BlacklistReason; note: string };

export function useAddBlacklistEntry(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<BlacklistInput, BlacklistAdded>({
    mutationFn: async (body, ctx) =>
      (
        await api.post<BlacklistAdded>(cpath(company, BLACKLIST_ENDPOINT), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: blacklistKeys.all(company) }),
  });
}

export function useRemoveBlacklistEntry(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ id: string; reason: string }, BlacklistEntry>({
    mutationFn: async ({ id, reason }, ctx) =>
      (
        await api.post<BlacklistEntry>(
          cpath(company, `${BLACKLIST_ENDPOINT}/${id}/remove`),
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: blacklistKeys.all(company) }),
  });
}

type SelectionBody = { ids: string[] } | { filter: Record<string, string> };

export async function bulkRemoveBlacklist(
  company: string,
  body: SelectionBody,
  reason: string,
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `${BLACKLIST_ENDPOINT}/bulk/remove`),
    { ...body, reason },
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}

/** Open applications of one entry's contact (this company's, and a count for the others). */
export function useOpenApplications(
  company: string,
  entryId: string | undefined,
): UseQueryResult<OpenApplications, ApiError> {
  return useQuery<OpenApplications, ApiError>({
    queryKey: blacklistKeys.open(company, entryId ?? ""),
    queryFn: ({ signal }) =>
      api
        .get<OpenApplications>(
          cpath(company, `${BLACKLIST_ENDPOINT}/${entryId}/open-applications`),
          {
            signal,
          },
        )
        .then((r) => r.data),
    enabled: Boolean(entryId),
  });
}

/** Entries that match an application's candidate (by hash, resolved on the server). */
export function useEntriesForApplication(
  company: string,
  applicationId: string,
): UseQueryResult<BlacklistMatch[], ApiError> {
  return useQuery<BlacklistMatch[], ApiError>({
    queryKey: blacklistKeys.forApplication(company, applicationId),
    queryFn: ({ signal }) =>
      api
        .get<{ results: BlacklistMatch[] }>(cpath(company, BLACKLIST_ENDPOINT), {
          params: { applicationId, active: "true" },
          signal,
        })
        .then((r) => r.data.results),
    staleTime: 0,
  });
}

/** One entry by id (the link in the "open applications" notification). Null when it does not exist. */
export function useBlacklistEntry(
  company: string,
  entryId: string | null,
): UseQueryResult<BlacklistEntry | null, ApiError> {
  return useQuery<BlacklistEntry | null, ApiError>({
    queryKey: blacklistKeys.entry(company, entryId ?? ""),
    queryFn: ({ signal }) =>
      api
        .get<{ results: BlacklistEntry[] }>(cpath(company, BLACKLIST_ENDPOINT), {
          params: { id: entryId },
          signal,
        })
        .then((r) => r.data.results[0] ?? null),
    enabled: Boolean(entryId),
  });
}

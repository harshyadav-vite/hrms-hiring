import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import { fetchMe } from "@/api/hooks/me";
import { pageSizeFor } from "@/api/pageSize";
import { useAuthStore } from "@/shared/auth/authStore";
import type { ListResponse } from "@/shared/hooks/useListQuery";

// Admin > Companies (U41 server, U42 client). Global scope: `/admin/companies`, technical admin only
// (key `companies.create`). Query keys follow AS-43 with the domain of the endpoint ("admin") and no
// company: `["admin", null, ...]`, so one invalidation refreshes the grid and every picker.

export interface CompanySetupSummary {
  smtpOk: boolean;
  domainsOk: boolean;
  senderOk: boolean;
  complete: boolean;
}

export interface BrandTokenSet {
  primary?: string;
  accent?: string;
  headingFont?: string;
  bodyFont?: string;
}

/** One row of `GET /admin/companies`. No secret and no mail-server detail: only the three ticks. */
export interface AdminCompany {
  id: string;
  name: string;
  legalName: string;
  code: string;
  slug: string;
  status: "active" | "inactive";
  setup: CompanySetupSummary;
  peopleCount: number | null;
  openJobs: number | null;
  createdAt: string;
  updatedAt: string;
  deactivatedAt: string | null;
  deactivationReason: string;
  logoUrl: string | null;
  brandTokens: BrandTokenSet;
  allowedEmailDomains: string[];
  allowedOrigins: string[];
}

export const adminCompanyKeys = {
  all: ["admin", null] as const,
  options: ["admin", null, "options", "/admin/companies"] as const,
  check: (slug: string, code: string) => ["admin", null, "check", slug, code] as const,
  users: (search: string) => ["admin", null, "wizard-users", search] as const,
};

/** The DataTable lists under `["admin", null, "list", ...]`: this prefix refreshes it. */
export function useRefreshAdminCompanies() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: adminCompanyKeys.all });
}

const PAGE = 100;
const MAX_PAGES = 20;

/** Every company (any status), for "copy from" pickers. Pages through the list. */
export function useAdminCompanyOptions(enabled = true) {
  return useQuery<AdminCompany[]>({
    queryKey: adminCompanyKeys.options,
    enabled,
    staleTime: 30_000,
    queryFn: async ({ signal }) => {
      const rows: AdminCompany[] = [];
      let cursor: string | null = null;
      for (let page = 0; page < MAX_PAGES; page += 1) {
        const res: ListResponse<AdminCompany> = (
          await api.get<ListResponse<AdminCompany>>("/admin/companies", {
            params: { pageSize: PAGE, sort: "name", ...(cursor ? { cursor } : {}) },
            signal,
          })
        ).data;
        rows.push(...res.results);
        if (!res.nextCursor) break;
        cursor = res.nextCursor;
      }
      return rows;
    },
  });
}

export interface AvailabilityEntry {
  value: string;
  valid: boolean;
  available: boolean;
  reason?: "invalid" | "reserved" | "taken";
  message?: string;
}

export interface Availability {
  slug?: AvailabilityEntry;
  code?: AvailabilityEntry;
}

/** `GET /admin/companies/check?slug=&code=`: the live check behind the wizard's first step. */
export async function checkAvailability(
  params: { slug?: string; code?: string },
  signal?: AbortSignal,
): Promise<Availability> {
  const query: Record<string, string> = {};
  if (params.slug) query.slug = params.slug;
  if (params.code) query.code = params.code;
  return (
    await api.get<Availability>("/admin/companies/check", {
      params: query,
      ...(signal ? { signal } : {}),
    })
  ).data;
}

export function useAvailability(slug: string, code: string, enabled: boolean) {
  return useQuery<Availability>({
    queryKey: adminCompanyKeys.check(slug, code),
    enabled: enabled && (slug !== "" || code !== ""),
    staleTime: 0,
    gcTime: 60_000,
    queryFn: ({ signal }) => checkAvailability({ slug, code }, signal),
  });
}

/** A person the wizard can give a role in the new company (a row of `GET /users`). */
export interface PickablePerson {
  id: string;
  fullName: string;
  email: string;
  employeeId: string;
  status: "active" | "inactive";
}

/** People shown in the wizard picker; the request asks for the next accepted page size. */
const WIZARD_USERS_SHOWN = 20;

export function useWizardUsers(search: string, enabled: boolean) {
  return useQuery<PickablePerson[]>({
    queryKey: adminCompanyKeys.users(search),
    enabled,
    queryFn: async ({ signal }) =>
      (
        await api.get<ListResponse<PickablePerson>>("/users", {
          params: {
            search,
            status: "active",
            pageSize: pageSizeFor(WIZARD_USERS_SHOWN),
            sort: "fullName",
          },
          signal,
        })
      ).data.results.slice(0, WIZARD_USERS_SHOWN),
  });
}

// ---- create ----

export type MasterMode = "empty" | "copy" | "standard";
export type CopyMode = "none" | "copy" | "standard";

export interface CreateCompanyInput {
  name: string;
  legalName: string;
  slug: string;
  code: string;
  address: string;
  declarationText: string;
  allowedEmailDomains: string[];
  allowedOrigins: string[];
  branding: { source?: string; brandTokens: BrandTokenSet };
  masters: { kind: string; mode: MasterMode; source?: string }[];
  stages: { mode: "none" | "copy"; source?: string };
  emailTemplates: { mode: CopyMode; source?: string };
  offerTemplates: { mode: CopyMode; source?: string };
  members: { userId: string; roles: string[] }[];
}

export interface CreateCompanyResult extends AdminCompany {
  initialised: Record<string, Record<string, unknown>>;
  members: number;
  warnings: string[];
  /**
   * Client-side flag: the profile was re-read and now lists the new company, so its routes can be
   * opened at once. False when `/me` kept failing (the company exists; open it from the list).
   */
  profileRefreshed?: boolean;
}

/**
 * Re-read `/me` into the auth store, trying twice. True only when it worked and (when `slug` is
 * given) the profile lists that company. Never throws: the callers decide what a miss means.
 */
export async function refreshProfile(slug?: string): Promise<boolean> {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const me = await fetchMe();
      useAuthStore.getState().setMe(me);
      if (slug === undefined || me.companies.some((c) => c.slug === slug)) return true;
    } catch {
      /* try once more */
    }
  }
  return false;
}

export function useCreateCompany() {
  const refresh = useRefreshAdminCompanies();
  return useIdempotentMutation<CreateCompanyInput, CreateCompanyResult>({
    mutationFn: async (input, ctx) => {
      const created = (
        await api.post<CreateCompanyResult>("/admin/companies", input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data;
      // The technical admin sees a new company at once: re-read the profile so the switcher and the
      // company routes know it before we navigate into it. The company exists whatever happens here.
      const profileRefreshed = await refreshProfile(created.slug);
      return { ...created, profileRefreshed };
    },
    onSuccess: () => refresh(),
  });
}

// ---- deactivate / reactivate ----

export function useDeactivateCompany() {
  const refresh = useRefreshAdminCompanies();
  return useIdempotentMutation<{ id: string; reason: string }, AdminCompany>({
    mutationFn: async ({ id, reason }, ctx) =>
      (
        await api.post<AdminCompany>(
          `/admin/companies/${encodeURIComponent(id)}/deactivate`,
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: async () => {
      await refresh();
      await refreshProfile();
    },
  });
}

export function useReactivateCompany() {
  const refresh = useRefreshAdminCompanies();
  return useIdempotentMutation<{ id: string }, AdminCompany>({
    mutationFn: async ({ id }, ctx) =>
      (
        await api.post<AdminCompany>(
          `/admin/companies/${encodeURIComponent(id)}/reactivate`,
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: async () => {
      await refresh();
      await refreshProfile();
    },
  });
}

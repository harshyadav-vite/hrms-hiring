import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Public careers API and candidate OTP (U15). No sign-in. Query keys: ["careers", company, ...].
// Wire shapes are CONTRACTS section 6 / the U15 brief; salary is only present when the job shows it.

export interface PublicBranding {
  primary: string | null;
  accent: string | null;
  headingFont: string | null;
  bodyFont: string | null;
  logoUrl: string | null;
}

export interface PublicCompany {
  slug: string;
  name: string;
  branding: PublicBranding;
  careersUrl: string;
}

export interface NamedOption {
  id: string;
  name: string;
}

export interface JobExperience {
  min: { years: number; months: number };
  max: { years: number; months: number } | null;
}

export interface SalaryRange {
  min: number | null;
  max: number | null;
  period: "per_annum";
}

export interface PublicJobSummary {
  id: string;
  slug: string;
  title: string;
  department: NamedOption | null;
  locations: NamedOption[];
  employmentType: NamedOption | null;
  experience: JobExperience;
  openings: number;
  salaryRange: SalaryRange | null;
  summary: string;
  publishedAt: string | null;
  closingAt: string | null;
  acceptingApplications: boolean;
  jobUrl: string;
}

export interface PublicJob extends PublicJobSummary {
  description: string;
  responsibilities: string;
  requirements: string;
  skills: string[];
  company: PublicCompany;
  applyUrl: string;
  notAcceptingMessage: string | null;
  /** The published form (verbatim, CONTRACTS 7); null when the job is not accepting applications. */
  formSchema: unknown;
  formVersionId: string | null;
  /** Signed token for the 8-second rule (G07); U20 sends it back on submit. */
  formToken: string | null;
}

export interface JobFacets {
  departments: NamedOption[];
  locations: NamedOption[];
  employmentTypes: NamedOption[];
}

export interface JobsPage {
  results: PublicJobSummary[];
  nextCursor: string | null;
  prevCursor: string | null;
  count: number;
  facets: JobFacets;
}

export interface JobFilters {
  search?: string;
  department?: string;
  location?: string;
  employmentType?: string;
}

export const careersKeys = {
  company: (slug: string) => ["careers", slug, "company"] as const,
  jobs: (slug: string, filters: JobFilters) => ["careers", slug, "jobs", filters] as const,
  job: (slug: string, jobSlug: string) => ["careers", slug, "job", jobSlug] as const,
};

const base = (slug: string) => `/public/companies/${encodeURIComponent(slug)}`;

export function usePublicCompany(slug: string) {
  return useQuery({
    queryKey: careersKeys.company(slug),
    queryFn: async () => (await api.get<PublicCompany>(base(slug))).data,
    retry: false,
    staleTime: 5 * 60_000,
  });
}

function filterParams(filters: JobFilters): Record<string, string> {
  const params: Record<string, string> = {};
  for (const [key, value] of Object.entries(filters)) {
    if (typeof value === "string" && value.trim()) params[key] = value.trim();
  }
  return params;
}

/** The listing, loaded a page at a time (cursor). Facets come with every page. */
export function usePublicJobs(slug: string, filters: JobFilters) {
  return useInfiniteQuery({
    queryKey: careersKeys.jobs(slug, filters),
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      (
        await api.get<JobsPage>(`${base(slug)}/jobs`, {
          params: { ...filterParams(filters), ...(pageParam ? { cursor: pageParam } : {}) },
        })
      ).data,
    getNextPageParam: (last) => last.nextCursor,
    retry: false,
  });
}

export function usePublicJob(slug: string, jobSlug: string) {
  return useQuery({
    queryKey: careersKeys.job(slug, jobSlug),
    queryFn: async () =>
      (await api.get<PublicJob>(`${base(slug)}/jobs/${encodeURIComponent(jobSlug)}`)).data,
    retry: false,
  });
}

// --- candidate OTP ---------------------------------------------------------------------------

export type OtpPurpose = "apply" | "status";

export interface OtpTarget {
  purpose: OtpPurpose;
  /** purpose "apply": the typed email and the job. */
  email?: string;
  jobId?: string;
  /** purpose "status": the raw status token from the link (the code goes to the application's email). */
  token?: string;
}

export interface OtpSendResult {
  sent?: boolean;
  trusted?: boolean;
  maskedEmail?: string;
  resendAfterSeconds?: number;
  expiresInMinutes?: number;
  applyToken?: string;
}

export interface OtpVerifyResult {
  verified: boolean;
  maskedEmail: string;
  applyToken?: string;
}

export function useSendOtp() {
  return useIdempotentMutation<OtpTarget, OtpSendResult>({
    mutationFn: async (target, ctx) =>
      (
        await api.post<OtpSendResult>("/public/otp/send", target, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
  });
}

export function useVerifyOtp() {
  return useIdempotentMutation<OtpTarget & { code: string }, OtpVerifyResult>({
    mutationFn: async (vars, ctx) =>
      (
        await api.post<OtpVerifyResult>("/public/otp/verify", vars, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
  });
}

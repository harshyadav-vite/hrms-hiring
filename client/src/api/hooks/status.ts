import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { PublicReasonOptions } from "@/app/registry-types";

// Candidate status page API (U20, CONTRACTS 8.2). The status token is in the path and nowhere else;
// it is never stored by the page. A browser that is not trusted for the candidate's email gets
// 401 OTP_REQUIRED, which the page answers with the email code (OtpStep, purpose "status").

export interface StatusBranding {
  primary: string | null;
  accent: string | null;
  headingFont: string | null;
  bodyFont: string | null;
  logoUrl: string | null;
}

export interface StatusApplication {
  number: string;
  jobTitle: string;
  companyName: string;
  companySlug: string;
  submittedAt: string;
  /** A candidate label (Received, Under review, Interview, Hired, Not selected, Withdrawn ...). */
  status: string;
  canWithdraw: boolean;
  isClosed: boolean;
}

/** 409 from every candidate write when the company has been deactivated (AS-281). */
export const COMPANY_INACTIVE_CODE = "COMPANY_INACTIVE";
export const COMPANY_INACTIVE_MESSAGE =
  "This company is no longer accepting changes through this page.";

export interface TimelineEntry {
  label: string;
  at: string;
}

export interface StatusPayload {
  application: StatusApplication;
  timeline: TimelineEntry[];
  /** Section data by id, from the registered providers (interviews, documents, offer). */
  sections: Record<string, unknown>;
  /** Labels of the candidate-facing reason lists (U54). Empty lists mean a plain text box. */
  reasonOptions?: PublicReasonOptions;
  branding: StatusBranding;
}

export const statusKeys = {
  page: (token: string) => ["status", token] as const,
};

const path = (token: string) => `/public/applications/${encodeURIComponent(token)}`;

export function useStatus(token: string) {
  return useQuery({
    queryKey: statusKeys.page(token),
    queryFn: async () => (await api.get<StatusPayload>(path(token))).data,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

export function useWithdraw(token: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ reason?: string }, StatusPayload>({
    mutationFn: async (vars, ctx) =>
      (
        await api.post<StatusPayload>(`${path(token)}/withdraw`, vars, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(statusKeys.page(token), data);
    },
  });
}

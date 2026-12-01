import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import { meKeys } from "@/api/hooks/me";

// Company setup (U05). Query keys follow AS-43: [domain, company, kind, ...] where the domain is the
// first path segment of the endpoint. Secrets are write-only: no response type here has a password.

export interface BrandTokens {
  primary: string;
  accent: string;
  headingFont: string;
  bodyFont: string;
}

export interface CompanySettings {
  id: string;
  slug: string;
  name: string;
  legalName: string;
  code: string;
  address: string;
  brandTokens: BrandTokens;
  declarationText: string;
  logoUrl: string | null;
  setupComplete: boolean;
  updatedAt: string;
}

export interface SettingsChange {
  name?: string;
  legalName?: string;
  address?: string;
  code?: string;
  brandTokens?: Partial<BrandTokens>;
  declarationText?: string;
  expectedUpdatedAt?: string;
}

export interface AllowedDomains {
  domains: string[];
  devExceptionDomains: string[];
  updatedAt: string;
}

export interface AllowedOrigins {
  origins: string[];
  updatedAt: string;
}

export type MailSecurity = "starttls" | "ssl";

export interface ServerBlock {
  host: string;
  port: number;
  security: MailSecurity;
  username: string;
  passwordSet: boolean;
}

export interface TestPart {
  ok: boolean;
  detail: string;
}

export interface SmtpConfigView {
  configured: boolean;
  smtp: ServerBlock | null;
  imap: (ServerBlock & { sentFolder: string }) | null;
  lastTest: { ok: boolean; testedAt: string; smtp: TestPart | null; imap: TestPart | null } | null;
  updatedAt: string | null;
}

/** What the form sends. A password that is empty or left out keeps the stored one. */
export interface SmtpInput {
  smtp: { host: string; port: number; security: MailSecurity; username: string; password?: string };
  imap: {
    host: string;
    port: number;
    security: MailSecurity;
    username: string;
    password?: string;
    sentFolder: string;
  };
  expectedUpdatedAt?: string | null;
}

export interface SmtpTestResult {
  ok: boolean;
  testedAt: string;
  smtp: TestPart;
  imap: TestPart;
}

export interface SenderRow {
  id: string;
  fromName: string;
  fromEmail: string;
  loginUsername: string;
  passwordSet: boolean;
  isDefault: boolean;
  status: "active" | "inactive";
  lastTestOk: boolean | null;
  lastTestedAt: string | null;
  lastTestDetail: string;
  createdAt: string;
  updatedAt: string;
}

export interface SenderInput {
  fromName: string;
  fromEmail: string;
  loginUsername?: string;
  loginPassword?: string;
  expectedUpdatedAt?: string;
}

/** The From dropdown entry (CONTRACTS 12.1). */
export interface SenderOption {
  id: string;
  fromName: string;
  fromEmail: string;
  isDefault: boolean;
  lastTestOk: boolean | null;
}

export interface SetupStatus {
  smtpOk: boolean;
  domainsOk: boolean;
  senderOk: boolean;
  complete: boolean;
  missing: Array<"SMTP" | "DOMAINS" | "SENDER">;
}

export interface SenderTestResult {
  ok: boolean;
  testedAt: string;
  detail: string;
  messageId: string;
  redirected: boolean;
}

export const companyKeys = {
  settings: (c: string) => ["settings", c, "detail", "/settings"] as const,
  domains: (c: string) => ["allowed-domains", c, "detail", "/allowed-domains"] as const,
  origins: (c: string) => ["allowed-origins", c, "detail", "/allowed-origins"] as const,
  smtp: (c: string) => ["smtp", c, "detail", "/smtp"] as const,
  senderOptions: (c: string) => ["senders", c, "options", "/senders/options"] as const,
  setup: (c: string) => ["setup-status", c, "detail", "/setup-status"] as const,
};

/** A change to any step can move the checklist, the dropdown and `/me` (setupComplete, branding). */
function refreshSetup(qc: QueryClient, company: string): void {
  void qc.invalidateQueries({ queryKey: ["setup-status", company] });
  void qc.invalidateQueries({ queryKey: ["senders", company] });
  void qc.invalidateQueries({ queryKey: meKeys.all });
}

export function useCompanySettings(company: string) {
  return useQuery({
    queryKey: companyKeys.settings(company),
    queryFn: async () => (await api.get<CompanySettings>(cpath(company, "/settings"))).data,
  });
}

export function useUpdateSettings(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<SettingsChange, CompanySettings>({
    mutationFn: async (change, ctx) =>
      (
        await api.patch<CompanySettings>(cpath(company, "/settings"), change, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(companyKeys.settings(company), data);
      void qc.invalidateQueries({ queryKey: meKeys.all });
    },
  });
}

export function useUploadLogo(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<File, CompanySettings>({
    mutationFn: async (file, ctx) => {
      const body = new FormData();
      body.append("file", file);
      return (
        await api.post<CompanySettings>(cpath(company, "/settings/logo"), body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data;
    },
    onSuccess: (data) => {
      qc.setQueryData(companyKeys.settings(company), data);
      void qc.invalidateQueries({ queryKey: meKeys.all });
    },
  });
}

export function useRemoveLogo(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<void, CompanySettings>({
    mutationFn: async (_vars, ctx) =>
      (
        await api.delete<CompanySettings>(cpath(company, "/settings/logo"), {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(companyKeys.settings(company), data);
      void qc.invalidateQueries({ queryKey: meKeys.all });
    },
  });
}

export function useAllowedDomains(company: string) {
  return useQuery({
    queryKey: companyKeys.domains(company),
    queryFn: async () => (await api.get<AllowedDomains>(cpath(company, "/allowed-domains"))).data,
  });
}

export function useSaveAllowedDomains(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string[], AllowedDomains>({
    mutationFn: async (domains, ctx) =>
      (
        await api.put<AllowedDomains>(
          cpath(company, "/allowed-domains"),
          { domains },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(companyKeys.domains(company), data);
      refreshSetup(qc, company);
    },
  });
}

export function useAllowedOrigins(company: string) {
  return useQuery({
    queryKey: companyKeys.origins(company),
    queryFn: async () => (await api.get<AllowedOrigins>(cpath(company, "/allowed-origins"))).data,
  });
}

export function useSaveAllowedOrigins(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string[], AllowedOrigins>({
    mutationFn: async (origins, ctx) =>
      (
        await api.put<AllowedOrigins>(
          cpath(company, "/allowed-origins"),
          { origins },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data) => qc.setQueryData(companyKeys.origins(company), data),
  });
}

export function useSmtpConfig(company: string) {
  return useQuery({
    queryKey: companyKeys.smtp(company),
    queryFn: async () => (await api.get<SmtpConfigView>(cpath(company, "/smtp"))).data,
  });
}

export function useSaveSmtp(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<SmtpInput, SmtpConfigView>({
    mutationFn: async (input, ctx) =>
      (
        await api.put<SmtpConfigView>(cpath(company, "/smtp"), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => {
      qc.setQueryData(companyKeys.smtp(company), data);
      refreshSetup(qc, company);
    },
  });
}

/** A failed test is a 400 `SMTP_TEST_FAILED`; either way the stored result is re-read. */
export function useTestSmtp(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<void, SmtpTestResult>({
    mutationFn: async (_vars, ctx) =>
      (
        await api.post<SmtpTestResult>(cpath(company, "/smtp/test"), undefined, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: companyKeys.smtp(company) });
      refreshSetup(qc, company);
    },
  });
}

/** The sender dropdown every send dialog uses (no free-text From): "Name <email>", default first. */
export function useSenders(company: string) {
  return useQuery({
    queryKey: companyKeys.senderOptions(company),
    queryFn: async () =>
      (await api.get<{ results: SenderOption[] }>(cpath(company, "/senders/options"))).data.results,
  });
}

export function senderLabel(s: Pick<SenderOption, "fromName" | "fromEmail">): string {
  return `${s.fromName} <${s.fromEmail}>`;
}

export function useSetupStatus(company: string, enabled = true) {
  return useQuery({
    queryKey: companyKeys.setup(company),
    queryFn: async () => (await api.get<SetupStatus>(cpath(company, "/setup-status"))).data,
    enabled,
  });
}

function invalidateSenders(qc: QueryClient, company: string): void {
  void qc.invalidateQueries({ queryKey: ["senders", company] });
  refreshSetup(qc, company);
}

export function useCreateSender(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<SenderInput, SenderRow>({
    mutationFn: async (input, ctx) =>
      (
        await api.post<SenderRow>(cpath(company, "/senders"), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => invalidateSenders(qc, company),
  });
}

export function useUpdateSender(company: string, id: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<Partial<SenderInput>, SenderRow>({
    mutationFn: async (input, ctx) =>
      (
        await api.patch<SenderRow>(cpath(company, `/senders/${id}`), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => invalidateSenders(qc, company),
  });
}

export type SenderAction = "test" | "default" | "deactivate" | "activate";

/** One hook for the row actions; `id` is passed per call. */
export function useSenderAction(company: string, action: SenderAction) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ id: string; reason?: string }, SenderRow | SenderTestResult>({
    mutationFn: async ({ id, reason }, ctx) =>
      (
        await api.post<SenderRow | SenderTestResult>(
          cpath(company, `/senders/${id}/${action}`),
          reason ? { reason } : undefined,
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    // A failed test is a 400 but still stored a result, so refresh on every outcome.
    onSettled: () => invalidateSenders(qc, company),
  });
}

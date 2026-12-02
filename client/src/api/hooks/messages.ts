import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Messaging (U17): email templates, send log, WhatsApp settings. Query keys follow AS-43:
// [domain, company, kind, ...] with the domain = first path segment of the endpoint. Nothing here
// ever holds a secret: the WhatsApp token and webhook secret are write-only ("set" flags only).

// --- email templates (J01) ---------------------------------------------------------------------

export interface TemplateSummary {
  emailType: string;
  label: string;
  version: number | null;
  subject: string;
  customised: boolean;
  updatedAt: string | null;
  updatedBy: string | null;
}

export interface MergeField {
  key: string;
  label: string;
  /** "html" fields are built by the server from fixed, escaped markup; not for the subject. */
  kind: "text" | "html";
}

export interface TemplateVersion {
  version: number;
  subject: string;
  bodyHtml: string;
  active: boolean;
  savedAt: string;
  savedBy: string;
}

export interface TemplateDetail extends TemplateSummary {
  bodyHtml: string;
  mergeFields: MergeField[];
  versions: TemplateVersion[];
}

export interface TemplatePreview {
  subject: string;
  bodyHtml: string;
  unknownVariables: string[];
  warnings: Array<{ code: string; variable: string; message: string }>;
}

export const messageKeys = {
  templates: (c: string) => ["email-templates", c, "list", "/email-templates", {}] as const,
  template: (c: string, type: string) =>
    ["email-templates", c, "detail", `/email-templates/${type}`] as const,
};

export function useEmailTemplates(company: string) {
  return useQuery({
    queryKey: messageKeys.templates(company),
    queryFn: async () =>
      (await api.get<{ results: TemplateSummary[] }>(cpath(company, "/email-templates"))).data
        .results,
  });
}

export function useEmailTemplate(company: string, emailType: string | null) {
  return useQuery({
    queryKey: messageKeys.template(company, emailType ?? ""),
    queryFn: async () =>
      (await api.get<TemplateDetail>(cpath(company, `/email-templates/${emailType}`))).data,
    enabled: Boolean(emailType),
  });
}

export interface SaveTemplateInput {
  emailType: string;
  subject: string;
  bodyHtml: string;
  /** The version the editor started from (null = nothing saved yet). */
  expectedVersion: number | null;
}

/** Saving adds a version; the server answers with the new detail. One request per save. */
export function useSaveTemplate(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<SaveTemplateInput, TemplateDetail & { created: boolean }>({
    mutationFn: async ({ emailType, ...body }, ctx) =>
      (
        await api.put<TemplateDetail & { created: boolean }>(
          cpath(company, `/email-templates/${emailType}`),
          { ...body, expectedVersion: body.expectedVersion ?? 0 },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: (data, vars) => {
      qc.setQueryData(messageKeys.template(company, vars.emailType), data);
      void qc.invalidateQueries({ queryKey: ["email-templates", company, "list"] });
    },
  });
}

export function usePreviewTemplate(company: string) {
  return useIdempotentMutation<
    { emailType: string; subject: string; bodyHtml: string },
    TemplatePreview
  >({
    mutationFn: async ({ emailType, ...body }, ctx) =>
      (
        await api.post<TemplatePreview>(
          cpath(company, `/email-templates/${emailType}/preview`),
          body,
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
  });
}

export function useTestSendTemplate(company: string) {
  return useIdempotentMutation<
    { emailType: string; senderId: string | null },
    { messageId: string; state: string; to: string }
  >({
    mutationFn: async ({ emailType, senderId }, ctx) =>
      (
        await api.post<{ messageId: string; state: string; to: string }>(
          cpath(company, `/email-templates/${emailType}/test-send`),
          senderId ? { senderId } : {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
  });
}

// --- send log, message detail, resend (CONTRACTS 8.3) -------------------------------------------

export type MessageState = "queued" | "sending" | "sent" | "failed" | "channel_off";

export interface MessageRow {
  id: string;
  queuedAt: string;
  sentAt: string | null;
  emailType: string;
  typeLabel: string;
  /** Masked unless the viewer may see contact details. */
  to: string[];
  subject: string;
  fromEmail: string;
  triggeredBy: string;
  state: MessageState;
  attempts: number;
  channel: "email" | "whatsapp";
}

export interface MessageDetail extends MessageRow {
  fromName: string;
  cc: string[];
  bcc: string[];
  /** Redacted and sanitised on the server. */
  bodyHtml: string;
  /** True for messages that hold a one-time link or code: the text is not shown. */
  bodyHidden: boolean;
  attachments: Array<{ documentId: string | null; filename: string }>;
  errorCode: string;
  error: string;
  applicationId: string | null;
  canResend: boolean;
  resendBlockedReason: string | null;
}

export const logKeys = {
  detail: (c: string, id: string) =>
    ["outbound-messages", c, "detail", `/outbound-messages/${id}`] as const,
};

export function useMessage(company: string, id: string | null) {
  return useQuery({
    queryKey: logKeys.detail(company, id ?? ""),
    queryFn: async () =>
      (await api.get<MessageDetail>(cpath(company, `/outbound-messages/${id}`))).data,
    enabled: Boolean(id),
  });
}

/** Resend makes a NEW message (the server regenerates links that hold a secret). */
export function useResendMessage(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<string, MessageRow>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<MessageRow>(cpath(company, `/outbound-messages/${id}/resend`), undefined, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["outbound-messages", company] });
      void qc.invalidateQueries({ queryKey: ["messages", company] });
    },
  });
}

// --- WhatsApp settings (built, switched off) ---------------------------------------------------

export interface WhatsAppTemplateRow {
  emailType: string;
  label: string;
  providerTemplate: string;
  params: string[];
}

export interface WhatsAppSettings {
  providerName: string;
  apiBaseUrl: string;
  senderNumber: string;
  /** The secrets are never sent to the browser: only whether one is stored. */
  accessTokenSet: boolean;
  webhookSecretSet: boolean;
  active: false;
  lockedReason: string;
  templates: WhatsAppTemplateRow[];
  updatedAt: string | null;
}

export interface WhatsAppInput {
  providerName: string;
  apiBaseUrl: string;
  senderNumber: string;
  /** Left out when empty: the stored secret is kept. */
  accessToken?: string;
  webhookSecret?: string;
  templates: Array<{ emailType: string; providerTemplate: string; params: string[] }>;
  expectedUpdatedAt?: string | null;
}

const whatsappKey = (c: string) => ["whatsapp", c, "detail", "/whatsapp"] as const;

export function useWhatsAppSettings(company: string) {
  return useQuery({
    queryKey: whatsappKey(company),
    queryFn: async () => (await api.get<WhatsAppSettings>(cpath(company, "/whatsapp"))).data,
  });
}

export function useSaveWhatsApp(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<WhatsAppInput, WhatsAppSettings>({
    mutationFn: async (input, ctx) =>
      (
        await api.put<WhatsAppSettings>(cpath(company, "/whatsapp"), input, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: (data) => qc.setQueryData(whatsappKey(company), data),
  });
}

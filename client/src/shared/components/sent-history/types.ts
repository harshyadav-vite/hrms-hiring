/** CONTRACTS 4.16: the 10 candidate email types plus the built-in staff types. */
export type EmailType =
  | "otp_code"
  | "application_received"
  | "interview_invitation"
  | "interview_changed"
  | "interview_reminder"
  | "documents_requested"
  | "documents_reupload"
  | "documents_reminder"
  | "offer_letter"
  | "rejection"
  | "staff_password_reset"
  | "staff_new_device"
  | "staff_notification";

/** CONTRACTS 8.3: GET /c/<co>/applications/<id>/messages */
export interface SentMessage {
  id: string;
  queuedAt: string;
  sentAt: string | null;
  emailType: EmailType;
  typeLabel: string;
  subject: string;
  fromEmail: string;
  triggeredBy: string;
  state: "queued" | "sending" | "sent" | "failed" | "channel_off";
  channel: "email" | "whatsapp";
}

/** CONTRACTS 8.3: POST /c/<co>/messages/summary */
export interface SentSummary {
  total: number;
  byType: Array<{ emailType: EmailType; label: string; count: number }>;
  alreadySent: Array<{
    applicationId: string;
    number: string;
    candidateName: string;
    lastSentAt: string;
  }>;
  sentWithin24h: string[];
}

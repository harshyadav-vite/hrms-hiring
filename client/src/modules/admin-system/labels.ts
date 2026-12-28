import { sentenceCase } from "@/shared/status";

/** Plain names for the background jobs (the server's task names stay in "Technical details"). */
const JOB_LABELS: Record<string, string> = {
  "accounts.deactivate_dormant": "Deactivate unused accounts",
  "accounts.send_password_reset": "Send password reset email",
  "candidates.purge_pending_uploads": "Delete unsubmitted uploads",
  "core.ensure_event_partitions": "Prepare activity log storage",
  "core.messaging.deliver_message": "Send an email",
  "core.purge_idempotency": "Clear old repeat-request records",
  "core.purge_import_staging": "Clear old import files",
  "core.purge_ratecounters": "Clear old rate limit counters",
  "core.requeue_stale_messages": "Retry stuck emails",
  "core.run_bulk": "Large bulk action",
  "core.run_export": "Large Excel export",
  "documents.due_reminder": "Document due reminders",
  "interviews.evening_reminder": "Interview reminders (evening before)",
  "interviews.unconfirmed_nudge": "Chase unanswered interview invitations",
  "jobs.auto_close": "Close jobs past their closing date",
  "offers.generate_hiring_record": "Make the hiring record PDF",
  "ops.nightly_backup": "Nightly backup",
};

/** "jobs.auto_close" -> "Close jobs past their closing date"; unknown names read as words. */
export function jobLabel(name: string | null | undefined): string {
  if (!name) return "—";
  return JOB_LABELS[name] ?? sentenceCase(name.split(".").pop() ?? name);
}

/** Where an activity log event came from. */
export const SOURCE_LABELS: Record<string, string> = {
  api: "Staff screens",
  system: "System",
  public: "Careers site",
  import: "Import",
};

export function sourceLabel(source: string | null | undefined): string {
  if (!source) return "—";
  return SOURCE_LABELS[source] ?? sentenceCase(source);
}

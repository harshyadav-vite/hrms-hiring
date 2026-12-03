import { createChoiceChip } from "@/shared/components/chips";
import type { BlacklistReason } from "@/api/hooks/blacklist";

export const ReasonChip = createChoiceChip<BlacklistReason>("reason", {
  misconduct: { label: "Misconduct", tone: "danger" },
  fraudulent_documents: { label: "Fraudulent documents", tone: "danger" },
  no_show_twice: { label: "No-show twice", tone: "warning" },
  other: { label: "Other", tone: "neutral" },
});

export const REASON_OPTIONS: { value: BlacklistReason; label: string }[] = [
  { value: "misconduct", label: "Misconduct" },
  { value: "fraudulent_documents", label: "Fraudulent documents" },
  { value: "no_show_twice", label: "No-show twice" },
  { value: "other", label: "Other" },
];

/** Status is always words plus a tone, never colour alone. */
export const StatusChip = createChoiceChip("status", {
  active: { label: "Blocked", tone: "danger" },
  removed: { label: "Removed", tone: "neutral" },
});

import { createChoiceChip } from "@/shared/components/chips";
import { REASON_OPTIONS } from "./schemas";

export const StateChip = createChoiceChip("state", {
  draft: { label: "Draft", tone: "neutral" },
  submitted: { label: "Submitted", tone: "info" },
  approved: { label: "Approved", tone: "success" },
  returned: { label: "Returned", tone: "warning" },
  closed: { label: "Closed", tone: "neutral" },
});

export const STATE_OPTIONS = [
  { value: "draft", label: "Draft" },
  { value: "submitted", label: "Submitted" },
  { value: "approved", label: "Approved" },
  { value: "returned", label: "Returned" },
  { value: "closed", label: "Closed" },
];

export const REASON_LABEL: Record<string, string> = Object.fromEntries(
  REASON_OPTIONS.map((o) => [o.value, o.label]),
);

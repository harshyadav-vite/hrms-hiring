import { sentenceCase, statusOptions } from "@/shared/status";
import { REASON_OPTIONS } from "./schemas";

/** Status filter options, in the shared requisition map's order and wording. */
export const STATE_OPTIONS = statusOptions("requisition");

export const REASON_LABEL: Record<string, string> = Object.fromEntries(
  REASON_OPTIONS.map((o) => [o.value, o.label]),
);

/** Reason in plain words; an unknown code is shown in sentence case, never raw. */
export function reasonLabel(reason: string): string {
  return REASON_LABEL[reason] ?? sentenceCase(reason);
}

import { ToneChip } from "@/shared/components/chips";
import { statusLook } from "./lookup";
import type { StatusKind } from "./maps";

export interface StatusBadgeProps {
  kind: StatusKind;
  /** The raw value from the API (`"published"`). */
  value: string;
  /** Overrides the label (custom stages, candidate-side wording). The tone still comes from the map. */
  label?: string;
}

/** `<StatusBadge kind="job" value="published" />`: a word and a colour, never colour alone. */
export function StatusBadge({ kind, value, label }: StatusBadgeProps) {
  const found = statusLook(kind, value, { label });
  return <ToneChip tone={found.tone} label={found.label} />;
}

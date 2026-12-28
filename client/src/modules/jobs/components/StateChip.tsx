import { StatusBadge, statusOptions } from "@/shared/status";

/** The job post state as a chip: a word and a colour, never colour alone. */
export function JobStateChip({ value }: { value: string }) {
  return <StatusBadge kind="job" value={value} />;
}

export const STATE_OPTIONS = statusOptions("job");

import { formatDateTime } from "@/shared/utils/format";
import { DetailList, type DetailItem } from "./DetailList";
import { SectionCard } from "./SectionCard";

export interface RecordSectionProps {
  /** Label for the number, e.g. "Application no." (default "Reference no."). */
  referenceLabel?: string;
  referenceNo?: string | null;
  createdBy?: string | null;
  /** ISO date-time from the API; shown as DD-MM-YYYY hh:mm A. */
  createdAt?: string | null;
  updatedBy?: string | null;
  updatedAt?: string | null;
  decidedBy?: string | null;
  decidedAt?: string | null;
  /** Other read-only system fields the API already returns. */
  extra?: DetailItem[];
  headingLevel?: 2 | 3 | 4;
}

const has = (v: string | null | undefined): v is string => typeof v === "string" && v.trim() !== "";

/**
 * The collapsed "Record" block at the end of a detail page: system fields nobody edits.
 * Only fields with a value are listed; with none, nothing is rendered.
 */
export function RecordSection({
  referenceLabel = "Reference no.",
  referenceNo,
  createdBy,
  createdAt,
  updatedBy,
  updatedAt,
  decidedBy,
  decidedAt,
  extra = [],
  headingLevel = 2,
}: RecordSectionProps) {
  const items: DetailItem[] = [];
  if (has(referenceNo)) items.push({ label: referenceLabel, value: referenceNo });
  if (has(createdBy)) items.push({ label: "Created by", value: createdBy });
  if (has(createdAt)) items.push({ label: "Created at", value: formatDateTime(createdAt) });
  if (has(updatedBy)) items.push({ label: "Updated by", value: updatedBy });
  if (has(updatedAt)) items.push({ label: "Updated at", value: formatDateTime(updatedAt) });
  if (has(decidedBy)) items.push({ label: "Decided by", value: decidedBy });
  if (has(decidedAt)) items.push({ label: "Decided at", value: formatDateTime(decidedAt) });
  for (const e of extra)
    if (e.value !== null && e.value !== undefined && e.value !== "") items.push(e);
  if (items.length === 0) return null;
  return (
    <SectionCard title="Record" collapsible defaultOpen={false} headingLevel={headingLevel}>
      <DetailList items={items} />
    </SectionCard>
  );
}

import type { JobExperience, PublicJobSummary, SalaryRange } from "@/api/hooks/careers";
import { formatExperience, formatINR } from "@/shared/utils/format";

/** "₹ 6,00,000 – ₹ 8,00,000 per annum"; one-sided ranges read "From ..." / "Up to ...". */
export function salaryText(range: SalaryRange | null): string | null {
  if (!range || (range.min === null && range.max === null)) return null;
  if (range.min !== null && range.max !== null) {
    return range.min === range.max
      ? `${formatINR(range.min)} per annum`
      : `${formatINR(range.min)} – ${formatINR(range.max)} per annum`;
  }
  return range.min !== null
    ? `From ${formatINR(range.min)} per annum`
    : `Up to ${formatINR(range.max)} per annum`;
}

/** "2 yrs – 5 yrs", "2 yrs 6 mos or more" (D09: years and months), or null for "any experience". */
export function experienceText(experience: JobExperience): string | null {
  const { min, max } = experience;
  const lower = min.years > 0 || min.months > 0 ? formatExperience(min.years, min.months) : null;
  if (max) {
    const upper = formatExperience(max.years, max.months);
    return lower ? `${lower} – ${upper}` : `Up to ${upper}`;
  }
  return lower ? `${lower} or more` : null;
}

export function locationsText(job: Pick<PublicJobSummary, "locations">): string | null {
  return job.locations.length > 0 ? job.locations.map((l) => l.name).join(", ") : null;
}

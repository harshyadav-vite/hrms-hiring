import type { ApplicationRow as RegistryRow } from "@/app/registry-types";
import type { ApplicationDetail, ApplicationRow } from "@/api/hooks/applications";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { Icon } from "@/shared/components/feedback";
import { formatDate } from "@/shared/utils/format";

/** The registry's placeholder row type -> the real one (CONTRACT-REQUEST: registry-types should re-export ours). */
export function asRow(row: RegistryRow | ApplicationRow): ApplicationRow {
  return row as unknown as ApplicationRow;
}
export function asDetail(row: RegistryRow | ApplicationDetail): ApplicationDetail {
  return row as unknown as ApplicationDetail;
}

const STAGE_TONES: Record<string, Tone> = {
  applied: "neutral",
  screening: "info",
  shortlisted: "info",
  interview: "accent",
  documents: "warning",
  offer: "accent",
  hired: "success",
  rejected: "danger",
  withdrawn: "neutral",
  offer_declined: "warning",
};

/** A stage chip always carries its text; colour is never the only signal. */
export function StageChip({ stage, label }: { stage: string; label: string }) {
  return <ToneChip tone={STAGE_TONES[stage] ?? "info"} label={label} />;
}

/** Knockout (F11) is a flag only: an icon plus the words, never colour alone. */
export function KnockoutFlags({ flags }: { flags: ApplicationRow["knockoutFlags"] }) {
  if (flags.length === 0) return null;
  return (
    <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
      {flags.map((f) => (
        <li key={`${f.questionId}-${f.label}`} className="flex items-center gap-1 text-xs">
          <Icon name="CircleAlert" size={13} decorative />
          <span>Knockout: {f.label}</span>
        </li>
      ))}
    </ul>
  );
}

export function appliedOn(row: Pick<ApplicationRow, "appliedAt">): string {
  return formatDate(row.appliedAt);
}

/** Moves by hand happen only among these (H02); custom sub-stages join them (U23). */
export function isPreInterview(stage: string): boolean {
  return (
    stage === "applied" ||
    stage === "screening" ||
    stage === "shortlisted" ||
    stage.startsWith("custom:")
  );
}

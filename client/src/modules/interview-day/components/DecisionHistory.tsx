import type { DecisionRow, DecisionValue } from "@/api/hooks/interviews";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { formatDate, formatScore, formatTime } from "@/shared/utils/format";

export const DECISION_CHIP: Record<DecisionValue, { tone: Tone; label: string }> = {
  qualified: { tone: "success", label: "Qualified" },
  not_qualified: { tone: "danger", label: "Not qualified" },
  on_hold: { tone: "warning", label: "On hold" },
};

/**
 * Every decision entry, newest first. The entry that counts is marked "Current"; earlier entries
 * stay as history with the reason for each change. Notes are team-only.
 */
export function DecisionHistory({
  decisions,
  scoreMax,
}: {
  decisions: DecisionRow[];
  scoreMax: number;
}) {
  if (decisions.length === 0) {
    return <p className="m-0 text-sm text-ink-3">No decision has been recorded yet.</p>;
  }
  const rows = [...decisions].reverse();
  return (
    <ol className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Decision history">
      {rows.map((d) => (
        <li
          key={d.id}
          className={`rounded border p-2 text-sm ${d.isLatest ? "border-brand" : "border-line"}`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <ToneChip
              tone={DECISION_CHIP[d.decision].tone}
              label={DECISION_CHIP[d.decision].label}
            />
            <span className="font-semibold tabular-nums">
              {formatScore(d.score)} out of {formatScore(scoreMax)}
            </span>
            <span className="text-ink-3">{d.roundName}</span>
            {d.isLatest ? <ToneChip tone="info" label="Current" /> : null}
          </div>
          <p className="m-0 mt-1 text-xs text-ink-3">
            {d.decidedBy?.name ?? "—"} on {formatDate(d.decidedAt)} {formatTime(d.decidedAt)}
          </p>
          <p className="m-0 mt-1 text-xs text-ink-2">
            Present: {d.panelPresent.map((p) => p.name).join(", ") || "—"}
          </p>
          {d.changeReason ? (
            <p className="m-0 mt-1 text-xs text-ink-2">Reason for change: {d.changeReason}</p>
          ) : null}
          {d.note ? <p className="m-0 mt-1 whitespace-pre-wrap text-sm">{d.note}</p> : null}
        </li>
      ))}
    </ol>
  );
}

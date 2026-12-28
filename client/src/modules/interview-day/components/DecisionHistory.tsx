import type { DecisionRow } from "@/api/hooks/interviews";
import { ToneChip } from "@/shared/components/chips";
import { StatusBadge } from "@/shared/status";
import { EMPTY, formatDate, formatScore, formatTime } from "@/shared/utils/format";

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
            <StatusBadge kind="decision" value={d.decision} />
            <span className="font-semibold tabular-nums">
              {formatScore(d.score)} out of {formatScore(scoreMax)}
            </span>
            <span className="text-ink-3">{d.roundName}</span>
            {d.isLatest ? <ToneChip tone="info" label="Current" /> : null}
          </div>
          <p className="m-0 mt-1 text-xs text-ink-3">
            {d.decidedBy?.name ?? EMPTY} on {formatDate(d.decidedAt)} {formatTime(d.decidedAt)}
          </p>
          <p className="m-0 mt-1 text-xs text-ink-2">
            Present: {d.panelPresent.map((p) => p.name).join(", ") || EMPTY}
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

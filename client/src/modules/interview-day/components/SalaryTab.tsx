import { Button } from "@mui/material";
import { useState } from "react";
import { normalizeError } from "@/api/errors";
import { useNegotiatedSalary, type SalaryBasis, type SalaryEntry } from "@/api/hooks/interviews";
import { ToneChip } from "@/shared/components/chips";
import { formatDate, formatINR, formatTime } from "@/shared/utils/format";
import { SALARY_BASIS_OPTIONS } from "../schemas";

const MASK = "₹ ••,••,•••";

function basisLabel(basis: SalaryBasis): string {
  return SALARY_BASIS_OPTIONS.find((o) => o.value === basis)?.label ?? basis;
}

/**
 * The applicant drawer's salary tab (HR admin only, `salary.view`). The figure stays masked until
 * the person presses Reveal; every reveal is read from the server and logged there, so nothing is
 * fetched on opening the tab, on focus or on a timer, and nothing is kept once the tab closes.
 */
export function SalaryTab({ company, applicationId }: { company: string; applicationId: string }) {
  const [revealed, setRevealed] = useState(false);
  const q = useNegotiatedSalary(company, applicationId, revealed);
  const entries: SalaryEntry[] = revealed ? (q.data?.entries ?? []) : [];
  const rows = entries; // newest first, as the server sends them

  return (
    <div className="flex flex-col gap-3 p-3">
      <div className="flex flex-wrap items-center gap-3">
        <p className="m-0 text-sm text-ink-2">
          Negotiated salary, as forwarded by the interview panel.
        </p>
        <Button
          size="small"
          variant="outlined"
          aria-pressed={revealed}
          onClick={() => setRevealed((r) => !r)}
        >
          {revealed ? "Hide salary" : "Reveal salary"}
        </Button>
      </div>
      {!revealed ? (
        <p className="m-0 text-lg font-semibold tabular-nums text-ink-3" aria-label="Salary hidden">
          {MASK}
        </p>
      ) : q.isLoading || q.isFetching ? (
        <p className="m-0 text-sm text-ink-3" role="status">
          Loading the salary…
        </p>
      ) : q.isError ? (
        <p role="alert" className="m-0 text-sm text-danger">
          {normalizeError(q.error).detail || "The salary could not be loaded."}
        </p>
      ) : rows.length === 0 ? (
        <p className="m-0 text-sm text-ink-3">No salary has been forwarded yet.</p>
      ) : (
        <ol className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Forwarded salaries">
          {rows.map((e) => (
            <li
              key={e.id}
              className={`rounded border p-2 text-sm ${e.isLatest ? "border-brand" : "border-line"}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-base font-semibold tabular-nums">{formatINR(e.amount)}</span>
                <span className="text-ink-2">{basisLabel(e.basis)}</span>
                {e.isLatest ? <ToneChip tone="info" label="Current" /> : null}
              </div>
              <p className="m-0 mt-1 text-xs text-ink-3">
                Round {e.roundNo}, forwarded by {e.forwardedBy || "—"} on{" "}
                {formatDate(e.forwardedAt)} {formatTime(e.forwardedAt)}
              </p>
              {e.correctionReason ? (
                <p className="m-0 mt-1 text-xs text-ink-2">
                  Reason for the correction: {e.correctionReason}
                </p>
              ) : null}
              {e.note ? <p className="m-0 mt-1 whitespace-pre-wrap text-sm">{e.note}</p> : null}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

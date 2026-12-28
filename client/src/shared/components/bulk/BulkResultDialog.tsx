import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import { useCallback, useId, type ReactNode } from "react";
import { writeSheet } from "@/shared/utils/sheet";
import "../data-table/data-table.css";
import type { BulkResult } from "./types";

interface Props {
  result: BulkResult;
  /** Past-tense or noun label of the action, e.g. "Reject applications". */
  actionLabel: string;
  onClose(): void;
  /** Optional: show a readable name for a row id (e.g. the application number). */
  labelFor?(id: string): string | undefined;
  /** Optional extra buttons beside Close, for example a link to what the action created. */
  extraActions?: ReactNode;
  /**
   * Plain-words wording. With all three, the heading reads "4 applications moved. 1 skipped." and
   * the skipped rows are listed with their reasons (no codes). Without them the older wording
   * ("Move: 4 succeeded, 1 failed.") is kept until the screen switches over.
   */
  nounSingular?: string;
  nounPlural?: string;
  /** Past tense of the action: "moved", "tagged", "rejected". */
  pastVerb?: string;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * Partial success is the normal case: always say how many worked and how many did not, and why
 * (frontend guide "Bulk actions"). Receives focus on open so the outcome is announced.
 */
export function BulkResultDialog({
  result,
  actionLabel,
  onClose,
  labelFor,
  extraActions,
  nounSingular,
  nounPlural,
  pastVerb,
}: Props) {
  const titleId = useId();
  const descId = useId();
  // Focus the heading as soon as it mounts so the outcome is announced (a11y guide 10).
  const focusTitle = useCallback((el: HTMLHeadingElement | null) => el?.focus(), []);
  const failures = result.results.filter((r) => !r.ok);

  const queued = Boolean(result.jobRunId) && result.succeeded === 0 && result.failed === 0;
  const plain = Boolean(nounSingular && nounPlural && pastVerb) && !queued;

  const summary = queued
    ? "Queued as a background job. You'll get a notification when it finishes."
    : `${result.succeeded} succeeded, ${result.failed} failed.`;
  const heading = plain
    ? `${result.succeeded} ${result.succeeded === 1 ? nounSingular : nounPlural} ${pastVerb}.${
        result.failed > 0 ? ` ${result.failed} skipped.` : ""
      }`
    : `${actionLabel}: ${summary}`;

  const downloadFailures = () =>
    writeSheet(
      failures.map((f) => ({
        id: f.id,
        name: labelFor?.(f.id) ?? "",
        code: f.code ?? "",
        detail: f.detail ?? "",
      })),
      [
        { key: "id", header: "Row id" },
        { key: "name", header: "Row" },
        { key: "code", header: "Code" },
        { key: "detail", header: "Reason" },
      ],
      `${actionLabel.replace(/[^\w-]+/g, "_")}_failures.csv`,
    );

  return (
    <Dialog
      open
      disableAutoFocus
      onClose={onClose}
      aria-labelledby={titleId}
      aria-describedby={descId}
      maxWidth="sm"
      fullWidth
    >
      <DialogTitle component="div" id={`${titleId}-wrap`} sx={{ fontSize: 16, pb: 0.5 }}>
        <h2
          id={titleId}
          ref={focusTitle}
          tabIndex={-1}
          style={{ margin: 0, fontSize: "inherit", outline: "none" }}
        >
          {heading}
        </h2>
      </DialogTitle>
      <DialogContent sx={{ fontSize: 14 }}>
        <p id={descId} style={{ margin: "4px 0 8px" }}>
          {plain
            ? result.failed === 0
              ? `Nothing was skipped.`
              : `Nothing was changed for the skipped ${result.failed === 1 ? nounSingular : nounPlural}. Fix the reason and try again.`
            : result.failed === 0
              ? `All ${plural(result.succeeded, "row was", "rows were")} processed.`
              : `${plural(result.failed, "row was", "rows were")} not processed. Nothing was changed for those rows; fix the reason and try again.`}
        </p>
        {failures.length > 0 && (
          <div className="dt-scroll" style={{ maxHeight: 280 }}>
            <table className="dt-table">
              <caption className="sr-only">{plain ? "Skipped rows" : "Rows that failed"}</caption>
              <thead>
                <tr>
                  <th scope="col">{plain ? "Skipped" : "Row"}</th>
                  {plain ? null : <th scope="col">Code</th>}
                  <th scope="col">Reason</th>
                </tr>
              </thead>
              <tbody>
                {failures.map((f) => (
                  <tr key={f.id}>
                    <td>{labelFor?.(f.id) ?? f.id}</td>
                    {plain ? null : <td>{f.code ?? "—"}</td>}
                    <td style={{ whiteSpace: "normal" }}>{f.detail ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DialogContent>
      <DialogActions>
        {failures.length > 0 && (
          <Button variant="outlined" onClick={downloadFailures}>
            {plain ? "Download skipped rows as CSV" : "Download failures as CSV"}
          </Button>
        )}
        {extraActions}
        <Button variant="contained" onClick={onClose}>
          Close
        </Button>
      </DialogActions>
    </Dialog>
  );
}

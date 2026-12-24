import { Alert, Button, Checkbox } from "@mui/material";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import {
  useSaveScoreGrid,
  useScoreGrid,
  type ScoreGrid,
  type ScoreGridRow,
  type ScoreGridRowInput,
} from "@/api/hooks/assessments";
import { useCompany } from "@/shared/auth";
import { ToneChip } from "@/shared/components/chips";
import { ForbiddenPage, Icon, LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate, formatScore, formatTime } from "@/shared/utils/format";
import { DayPrintActions } from "@/modules/printing/components/DayPrintActions";
import { REASON_MAX, REMARK_MAX, marksProblem, marksToNumber } from "../schemas";

/** What the person has typed for one candidate (marks as text, exactly as typed). */
interface Draft {
  attended: boolean;
  marks: string;
  setLabel: string;
  remark: string;
  correctionReason: string;
}

type Field = "marks" | "setLabel" | "remark" | "correctionReason";
type RowErrors = Partial<Record<Field | "row", string>>;

function baseline(row: ScoreGridRow, labels: string[]): Draft {
  const r = row.result;
  if (r) {
    return {
      attended: r.attended,
      marks: r.marks === null ? "" : formatScore(r.marks),
      setLabel: r.setLabel,
      remark: r.remark,
      correctionReason: "",
    };
  }
  return {
    attended: true,
    marks: "",
    setLabel: labels.length === 1 ? (labels[0] ?? "") : "",
    remark: "",
    correctionReason: "",
  };
}

function isDirty(row: ScoreGridRow, draft: Draft, labels: string[]): boolean {
  const base = baseline(row, labels);
  if (!row.result) {
    // An untouched empty row is not a change (a lone set choice or default is not a score).
    return draft.marks.trim() !== "" || !draft.attended || draft.remark.trim() !== "";
  }
  return (
    draft.attended !== base.attended ||
    draft.marks.trim() !== base.marks ||
    draft.setLabel !== base.setLabel ||
    draft.remark.trim() !== base.remark.trim()
  );
}

/** Client-side check of one dirty row; the server repeats every rule. */
function checkRow(row: ScoreGridRow, draft: Draft, grid: ScoreGrid): RowErrors {
  const errors: RowErrors = {};
  if (draft.attended) {
    const problem = marksProblem(draft.marks, grid.maxMarks);
    if (problem) errors.marks = problem;
    if (grid.setLabels.length > 0 && draft.setLabel === "") {
      errors.setLabel = "Choose the test set used";
    }
  }
  if (draft.remark.length > REMARK_MAX) errors.remark = `Use ${REMARK_MAX} characters or fewer`;
  if (row.result) {
    if (draft.correctionReason.trim() === "") {
      errors.correctionReason = "Give a reason for the correction";
    } else if (draft.correctionReason.length > REASON_MAX) {
      errors.correctionReason = `Use ${REASON_MAX} characters or fewer`;
    }
  }
  return errors;
}

function toInput(row: ScoreGridRow, draft: Draft): ScoreGridRowInput {
  return {
    applicationId: row.applicationId,
    attended: draft.attended,
    marks: draft.attended ? marksToNumber(draft.marks) : null,
    setLabel: draft.attended ? draft.setLabel : "",
    remark: draft.remark.trim(),
    ...(row.result
      ? {
          correctionReason: draft.correctionReason.trim(),
          expectedRevision: row.result.revision,
        }
      : {}),
  };
}

const cell = "px-2 py-1 align-top";
const input =
  "h-8 w-full rounded border border-line bg-surface px-2 text-sm text-ink-1 focus:outline-2 focus:outline-offset-1 focus:outline-[var(--focus)]";

function ErrorText({ id, text }: { id: string; text?: string }) {
  return text ? (
    <p id={id} role="alert" className="m-0 mt-0.5 text-xs text-danger">
      {text}
    </p>
  ) : null;
}

function GridBody({
  company,
  batchId,
  grid,
}: {
  company: string;
  batchId: string;
  grid: ScoreGrid;
}) {
  const save = useSaveScoreGrid(company, batchId);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [unlocked, setUnlocked] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, RowErrors>>({});
  const tableRef = useRef<HTMLTableElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const labels = grid.setLabels;

  const draftOf = useCallback(
    (row: ScoreGridRow): Draft => drafts[row.applicationId] ?? baseline(row, labels),
    [drafts, labels],
  );
  const dirtyRows = useMemo(
    () => grid.rows.filter((r) => drafts[r.applicationId] && isDirty(r, draftOf(r), labels)),
    [grid.rows, drafts, draftOf, labels],
  );

  // Leaving with typed-but-unsaved scores asks first.
  useEffect(() => {
    if (dirtyRows.length === 0) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirtyRows.length]);

  const change = (row: ScoreGridRow, patch: Partial<Draft>, field?: Field) => {
    setDrafts((d) => ({ ...d, [row.applicationId]: { ...draftOf(row), ...patch } }));
    if (field) {
      setErrors((all) => {
        const mine = { ...all[row.applicationId] };
        delete mine[field];
        delete mine.row;
        return { ...all, [row.applicationId]: mine };
      });
    }
  };

  const clearRow = (id: string) => {
    setDrafts((d) => {
      const next = { ...d };
      delete next[id];
      return next;
    });
    setUnlocked((u) => {
      const next = new Set(u);
      next.delete(id);
      return next;
    });
    setErrors((all) => {
      const next = { ...all };
      delete next[id];
      return next;
    });
  };

  const submit = async () => {
    if (save.isPending || dirtyRows.length === 0) return;
    const valid: ScoreGridRow[] = [];
    const found: Record<string, RowErrors> = {};
    for (const row of dirtyRows) {
      const problems = checkRow(row, draftOf(row), grid);
      if (Object.keys(problems).length > 0) found[row.applicationId] = problems;
      else valid.push(row);
    }
    setErrors(found);
    if (valid.length === 0) {
      toast.error("Fix the highlighted cells, then save again.");
      const first = Object.keys(found)[0];
      tableRef.current
        ?.querySelector<HTMLElement>(`[data-row="${first}"] [aria-invalid="true"]`)
        ?.focus();
      return;
    }
    try {
      const result = await save.mutateAsync(valid.map((r) => toInput(r, draftOf(r))));
      const failedRows: Record<string, RowErrors> = { ...found };
      for (const item of result.results) {
        if (item.ok) {
          clearRow(item.id);
          continue;
        }
        const mine: RowErrors = {};
        for (const [field, messages] of Object.entries(item.fieldErrors ?? {})) {
          mine[field as Field] = messages.join(" ");
        }
        if (Object.keys(mine).length === 0) {
          mine.row =
            item.code === "CONFLICT"
              ? "This score was already saved. The sheet has been refreshed."
              : item.code === "STALE_WRITE"
                ? "Someone else changed this score. The sheet has been refreshed; check it and try again."
                : item.detail || "This row could not be saved.";
        }
        failedRows[item.id] = mine;
      }
      setErrors(failedRows);
      if (result.succeeded > 0) {
        toast.success(
          `${result.succeeded} ${result.succeeded === 1 ? "score" : "scores"} saved` +
            (result.failed + Object.keys(found).length > 0 ? ", the rest need attention" : ""),
        );
      } else {
        toast.error("No scores were saved. Check the highlighted rows.");
      }
    } catch (e) {
      toast.error(normalizeError(e).detail || "The scores could not be saved. Try again.");
    }
  };

  // Ctrl+Enter saves from anywhere in the sheet (D13).
  const submitRef = useRef(submit);
  submitRef.current = submit;
  useEffect(() => {
    const el = formRef.current;
    if (!el) return undefined;
    const handler = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
        event.preventDefault();
        void submitRef.current();
      }
    };
    el.addEventListener("keydown", handler);
    return () => el.removeEventListener("keydown", handler);
  }, []);

  // Enter moves to the same column in the next row (Tab moves along the row).
  const onMarksKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== "Enter" || event.ctrlKey || event.metaKey || event.nativeEvent.isComposing)
      return;
    event.preventDefault();
    const all = Array.from(
      tableRef.current?.querySelectorAll<HTMLInputElement>("input[data-marks]:not(:disabled)") ??
        [],
    );
    const at = all.indexOf(event.currentTarget);
    all[at + 1]?.focus();
    all[at + 1]?.select();
  };

  const max = grid.maxMarks;
  return (
    <form
      className="flex flex-col gap-3"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      ref={formRef}
    >
      {!grid.hasTestSet ? (
        <Alert severity="warning">
          This job has no test set yet, so scores cannot be entered. Set the maximum marks in the
          job&apos;s Test set tab first.
        </Alert>
      ) : null}
      {grid.rows.length === 0 ? (
        <p className="text-sm text-ink-3">There are no candidates on this interview day.</p>
      ) : (
        <div className="overflow-x-auto rounded border border-line">
          <table ref={tableRef} className="w-full min-w-[820px] border-collapse text-sm">
            <caption className="sr-only">
              Test scores for {grid.batch.jobTitle}, {formatDate(grid.batch.date)}. Press Enter in
              the marks column to move to the next candidate. Press Control and Enter to save.
            </caption>
            <thead className="bg-surface-2 text-left text-xs uppercase text-ink-3">
              <tr>
                <th scope="col" className={cell}>
                  Slot
                </th>
                <th scope="col" className={cell}>
                  Candidate
                </th>
                <th scope="col" className={cell}>
                  Did not take the test
                </th>
                <th scope="col" className={`${cell} text-right`}>
                  Marks{max !== null ? ` (max ${formatScore(max)})` : ""}
                </th>
                <th scope="col" className={cell}>
                  Test set
                </th>
                <th scope="col" className={cell}>
                  Remark
                </th>
                <th scope="col" className={cell}>
                  Status
                </th>
              </tr>
            </thead>
            <tbody>
              {grid.rows.map((row, index) => {
                const id = row.applicationId;
                const draft = draftOf(row);
                const scored = row.result !== null;
                const locked = scored && !unlocked.has(id);
                const readOnly = locked || !grid.canScore || !grid.hasTestSet;
                const mine = errors[id] ?? {};
                const dirty = dirtyRows.some((r) => r.applicationId === id);
                const base = `${id}`;
                return (
                  <tr
                    key={id}
                    data-row={id}
                    className={`border-t border-line ${dirty ? "bg-surface-2" : ""}`}
                  >
                    <td className={`${cell} whitespace-nowrap tabular-nums`}>
                      {row.startsAt ? formatTime(row.startsAt) : "—"}
                    </td>
                    <th scope="row" className={`${cell} text-left font-medium`}>
                      <span className="block">{row.candidateName}</span>
                      <span className="block font-mono text-xs font-normal text-ink-3">
                        {row.number}
                      </span>
                      {row.attendance ? (
                        <span className="text-xs font-normal text-ink-3">
                          Desk: {row.attendance === "present" ? "present" : "absent"}
                        </span>
                      ) : null}
                    </th>
                    <td className={cell}>
                      <Checkbox
                        size="small"
                        checked={!draft.attended}
                        disabled={readOnly}
                        onChange={(e) =>
                          change(
                            row,
                            {
                              attended: !e.target.checked,
                              ...(e.target.checked ? { marks: "" } : {}),
                            },
                            "marks",
                          )
                        }
                        slotProps={{
                          input: { "aria-label": `${row.candidateName} did not take the test` },
                        }}
                      />
                    </td>
                    <td className={`${cell} text-right`}>
                      {draft.attended ? (
                        <div className="flex flex-col items-end">
                          <div className="flex items-center justify-end gap-1">
                            <input
                              data-marks
                              className={`${input} w-20 text-right tabular-nums`}
                              inputMode="decimal"
                              autoComplete="off"
                              value={draft.marks}
                              disabled={readOnly}
                              maxLength={7}
                              aria-label={`Marks for ${row.candidateName}`}
                              aria-invalid={mine.marks ? true : undefined}
                              aria-describedby={mine.marks ? `${base}-marks-err` : undefined}
                              onChange={(e) => change(row, { marks: e.target.value }, "marks")}
                              onKeyDown={onMarksKey}
                            />
                            {max !== null ? (
                              <span className="whitespace-nowrap text-xs text-ink-3">
                                / {formatScore(max)}
                              </span>
                            ) : null}
                          </div>
                          <ErrorText id={`${base}-marks-err`} text={mine.marks} />
                        </div>
                      ) : (
                        <span className="text-ink-3">—</span>
                      )}
                    </td>
                    <td className={cell}>
                      {draft.attended && labels.length > 0 ? (
                        <>
                          <select
                            className={input}
                            value={draft.setLabel}
                            disabled={readOnly}
                            aria-label={`Test set for ${row.candidateName}`}
                            aria-invalid={mine.setLabel ? true : undefined}
                            aria-describedby={mine.setLabel ? `${base}-set-err` : undefined}
                            onChange={(e) => change(row, { setLabel: e.target.value }, "setLabel")}
                          >
                            <option value="">Select…</option>
                            {labels.map((l) => (
                              <option key={l} value={l}>
                                {l}
                              </option>
                            ))}
                          </select>
                          <ErrorText id={`${base}-set-err`} text={mine.setLabel} />
                        </>
                      ) : (
                        <span className="text-ink-3">—</span>
                      )}
                    </td>
                    <td className={cell}>
                      <input
                        className={input}
                        value={draft.remark}
                        disabled={readOnly}
                        maxLength={REMARK_MAX}
                        autoComplete="off"
                        aria-label={`Remark for ${row.candidateName}`}
                        aria-invalid={mine.remark ? true : undefined}
                        aria-describedby={mine.remark ? `${base}-remark-err` : undefined}
                        onChange={(e) => change(row, { remark: e.target.value }, "remark")}
                      />
                      <ErrorText id={`${base}-remark-err`} text={mine.remark} />
                      {scored && unlocked.has(id) ? (
                        <>
                          <input
                            className={`${input} mt-1`}
                            value={draft.correctionReason}
                            maxLength={REASON_MAX}
                            autoComplete="off"
                            placeholder="Reason for the correction"
                            aria-label={`Reason for correcting ${row.candidateName}`}
                            aria-invalid={mine.correctionReason ? true : undefined}
                            aria-describedby={
                              mine.correctionReason ? `${base}-reason-err` : undefined
                            }
                            onChange={(e) =>
                              change(row, { correctionReason: e.target.value }, "correctionReason")
                            }
                          />
                          <ErrorText id={`${base}-reason-err`} text={mine.correctionReason} />
                        </>
                      ) : null}
                      <ErrorText id={`${base}-row-err`} text={mine.row} />
                    </td>
                    <td className={`${cell} whitespace-nowrap`}>
                      {scored ? (
                        <div className="flex flex-col items-start gap-1">
                          <ToneChip
                            tone={
                              row.result?.revision && row.result.revision > 1 ? "info" : "success"
                            }
                            label={
                              row.result?.revision && row.result.revision > 1
                                ? "Corrected"
                                : "Saved"
                            }
                          />
                          {grid.canScore && locked ? (
                            <Button
                              size="small"
                              variant="text"
                              onClick={() => setUnlocked((u) => new Set(u).add(id))}
                              aria-label={`Correct the score of ${row.candidateName}`}
                            >
                              Correct
                            </Button>
                          ) : null}
                        </div>
                      ) : dirty ? (
                        <ToneChip tone="warning" label="Unsaved" />
                      ) : (
                        <span className="text-xs text-ink-3">
                          {index + 1} of {grid.rows.length}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {grid.canScore && grid.hasTestSet ? (
        <div className="flex items-center justify-between gap-3">
          <p className="m-0 text-xs text-ink-3">
            Enter moves down the marks column. Ctrl+Enter saves. A saved score stays in the history
            when corrected.
          </p>
          <Button
            variant="contained"
            onClick={() => void submit()}
            disabled={save.isPending || dirtyRows.length === 0}
            startIcon={<Icon name="Check" size={15} decorative />}
          >
            {save.isPending
              ? "Saving…"
              : dirtyRows.length > 0
                ? `Save ${dirtyRows.length} ${dirtyRows.length === 1 ? "row" : "rows"}`
                : "Save scores"}
          </Button>
        </div>
      ) : null}
    </form>
  );
}

/** `/c/:company/interviews/day/:batchId/scores`: the whole day's test scores in one keyboard-first grid. */
export default function ScoreGridPage() {
  const { slug: company } = useCompany();
  const { batchId = "" } = useParams();
  const grid = useScoreGrid(company, batchId);

  if (grid.isPending) return <LoadingScreen label="Loading the day sheet…" />;
  if (grid.isError) {
    const status = normalizeError(grid.error).status;
    return status === 403 ? <ForbiddenPage /> : <NotFoundPage />;
  }
  const g = grid.data;
  return (
    <div>
      <PageHeader
        title="Test scores"
        subtitle={`${g.batch.jobTitle} · ${g.batch.roundName} · ${formatDate(g.batch.date)}${
          g.maxMarks !== null ? ` · out of ${formatScore(g.maxMarks)}` : ""
        }`}
        breadcrumbs={[
          { label: "Interviews", to: `/c/${company}/interviews` },
          { label: "Interview day" },
          { label: "Test scores" },
        ]}
        actions={<DayPrintActions company={company} batchId={batchId} />}
      />
      <GridBody company={company} batchId={batchId} grid={g} />
    </div>
  );
}

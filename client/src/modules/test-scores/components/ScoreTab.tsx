import { Button } from "@mui/material";
import { useState } from "react";
import { normalizeError } from "@/api/errors";
import {
  useApplicationScore,
  type ScoreResult,
  type ScoreTab as ScoreTabData,
} from "@/api/hooks/assessments";
import { Icon } from "@/shared/components/feedback";
import { formatDateTime, formatScore } from "@/shared/utils/format";
import { ScoreDialog } from "./ScoreDialog";

function ScoreFigure({ result, passMarks }: { result: ScoreResult; passMarks: number | null }) {
  if (!result.attended) {
    return <p className="m-0 text-base font-medium text-ink-1">Did not take the test</p>;
  }
  const below = passMarks !== null && result.marks !== null && result.marks < passMarks;
  return (
    <div>
      <p className="m-0 text-2xl font-semibold tabular-nums text-ink-1">
        {formatScore(result.marks)}
        <span className="text-base font-normal text-ink-3"> / {formatScore(result.maxMarks)}</span>
      </p>
      {passMarks !== null ? (
        <p className="m-0 text-sm text-ink-2">
          Pass mark {formatScore(passMarks)}
          {below ? " · below the pass mark (for reference only)" : ""}
        </p>
      ) : null}
    </div>
  );
}

function HistoryList({ history }: { history: ScoreResult[] }) {
  return (
    <section aria-label="Score history" className="mt-2">
      <h3 className="mb-1 mt-0 text-sm font-semibold text-ink-1">History</h3>
      <ol className="m-0 flex list-none flex-col gap-2 p-0">
        {history.map((h) => (
          <li key={h.id} className="rounded border border-line p-2 text-sm">
            <p className="m-0 text-ink-1">
              {h.attended
                ? `${formatScore(h.marks)} / ${formatScore(h.maxMarks)}`
                : "Did not take the test"}
              {h.setLabel ? ` · ${h.setLabel}` : ""}
              {h.isCurrent ? <span className="ml-2 text-xs text-ink-3">(current)</span> : null}
            </p>
            <p className="m-0 text-xs text-ink-3">
              {h.enteredBy} · {formatDateTime(h.enteredAt)} · test set version {h.version}
            </p>
            {h.remark ? <p className="m-0 mt-1 text-ink-2">{h.remark}</p> : null}
            {h.correctionReason ? (
              <p className="m-0 mt-1 text-ink-2">Correction: {h.correctionReason}</p>
            ) : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Body({
  company,
  applicationId,
  candidateName,
  tab,
}: {
  company: string;
  applicationId: string;
  candidateName: string;
  tab: ScoreTabData;
}) {
  const [open, setOpen] = useState(false);
  if (!tab.hasTestSet) {
    return <p className="text-sm text-ink-3">This job has no test set, so there is no score.</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      {tab.result ? (
        <>
          <ScoreFigure result={tab.result} passMarks={tab.passMarks} />
          <p className="m-0 text-sm text-ink-2">
            {tab.result.setLabel ? `Test set ${tab.result.setLabel} · ` : ""}
            entered by {tab.result.enteredBy} on {formatDateTime(tab.result.enteredAt)}
          </p>
          {tab.result.remark ? <p className="m-0 text-sm">{tab.result.remark}</p> : null}
        </>
      ) : (
        <p className="m-0 text-sm text-ink-2">
          No score yet{tab.maxMarks !== null ? ` (out of ${formatScore(tab.maxMarks)})` : ""}.
        </p>
      )}
      {tab.canScore ? (
        <div>
          <Button
            variant="outlined"
            size="small"
            startIcon={<Icon name="Pencil" size={14} decorative />}
            onClick={() => setOpen(true)}
          >
            {tab.result ? "Correct score" : "Enter score"}
          </Button>
        </div>
      ) : null}
      {tab.history.length > 1 || (tab.history[0]?.correctionReason ?? "") !== "" ? (
        <HistoryList history={tab.history} />
      ) : null}
      {open ? (
        <ScoreDialog
          company={company}
          applicationId={applicationId}
          candidateName={candidateName}
          tab={tab}
          onDone={() => setOpen(false)}
          onClose={() => setOpen(false)}
        />
      ) : null}
    </div>
  );
}

/** The `assessment` applicant tab: the test score against the maximum and pass mark, and its history. */
export function ScoreTab({
  company,
  applicationId,
  candidateName,
}: {
  company: string;
  applicationId: string;
  candidateName: string;
}) {
  const score = useApplicationScore(company, applicationId);
  if (score.isPending) return <p className="text-sm text-ink-3">Loading the score…</p>;
  if (score.isError) {
    const error = normalizeError(score.error);
    return (
      <p role="alert" className="text-sm text-ink-2">
        {error.status === 403 || error.status === 404
          ? "You do not have access to this candidate's test score."
          : "The score could not be loaded. Try again."}
      </p>
    );
  }
  return (
    <Body
      company={company}
      applicationId={applicationId}
      candidateName={candidateName}
      tab={score.data}
    />
  );
}

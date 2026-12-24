import { Button } from "@mui/material";
import { useState } from "react";
import type { ScoreTab } from "@/api/hooks/assessments";
import type { PacketPayload } from "@/api/hooks/interviews";
import { ToneChip } from "@/shared/components/chips";
import { formatScore } from "@/shared/utils/format";
import { ScoreDialogFor } from "../../test-scores/components/ScoreDialog";
import { ScoreForm } from "../../test-scores/components/ScoreForm";

/**
 * The written test on the packet. Marked Absent: nothing is said about the test. Present, and the
 * viewer may score: the marks are entered right here, or "Did not take the test" with a reason for
 * the rare candidate whose test is waived. Attendance and the test result are separate records.
 */
export function TestScoreCard({ packet, company }: { packet: PacketPayload; company: string }) {
  const [correcting, setCorrecting] = useState(false);
  const attendance = packet.interview?.attendance ?? null;
  if (attendance === "absent") return null;
  const score = packet.testScore;
  const { testSet } = packet;
  const canEnter =
    packet.canScore && testSet.hasTestSet && attendance === "present" && packet.summary.isOpen;
  const entryTab: ScoreTab = {
    hasTestSet: true,
    maxMarks: testSet.maxMarks,
    passMarks: testSet.passMarks,
    versionNo: null,
    setLabels: testSet.setLabels,
    result: null,
    history: [],
    canScore: true,
  };
  return (
    <section aria-label="Test score" className="rounded border border-line bg-surface p-3">
      <h2 className="m-0 text-sm font-semibold">Written test</h2>
      {score === null ? (
        canEnter ? (
          <div className="mt-2">
            <ScoreForm
              company={company}
              applicationId={packet.applicationId}
              tab={entryTab}
              layout="inline"
              requireWaiverReason
              onDone={() => undefined}
            />
          </div>
        ) : (
          <p className="m-0 mt-1 text-sm text-ink-3">
            {!testSet.hasTestSet
              ? "This job has no written test."
              : packet.canScore && attendance === null
                ? "Mark the candidate Present to enter the test marks."
                : "No test score has been entered yet."}
          </p>
        )
      ) : !score.attended ? (
        <div className="mt-1">
          <p className="m-0 text-sm font-medium">Did not take the test</p>
          {score.remark ? <p className="m-0 text-sm text-ink-2">{score.remark}</p> : null}
        </div>
      ) : (
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <span className="text-lg font-semibold tabular-nums">
            {formatScore(score.marks)} out of {formatScore(score.maxMarks)}
          </span>
          {score.passMarks !== null ? (
            <span className="text-sm text-ink-2">Pass mark {formatScore(score.passMarks)}</span>
          ) : null}
          {score.passed === null ? null : (
            <ToneChip
              tone={score.passed ? "success" : "danger"}
              label={score.passed ? "Passed" : "Below pass mark"}
            />
          )}
          {score.setLabel ? <span className="text-sm text-ink-2">{score.setLabel}</span> : null}
          {score.remark ? <span className="text-sm text-ink-2">{score.remark}</span> : null}
        </div>
      )}
      {score !== null && packet.canScore && attendance === "present" ? (
        <div className="mt-2">
          <Button variant="outlined" size="small" onClick={() => setCorrecting(true)}>
            Correct score
          </Button>
        </div>
      ) : null}
      {correcting ? (
        <ScoreDialogFor
          company={company}
          applicationId={packet.applicationId}
          candidateName={packet.summary.candidateName}
          onDone={() => setCorrecting(false)}
          onClose={() => setCorrecting(false)}
        />
      ) : null}
    </section>
  );
}

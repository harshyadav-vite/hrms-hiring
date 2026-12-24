import { Button } from "@mui/material";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { useBatchDay, type BatchSlot, type DecisionValue } from "@/api/hooks/interviews";
import { useCompany } from "@/shared/auth";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate, formatTime } from "@/shared/utils/format";
import { ScoreDialogFor } from "../../test-scores/components/ScoreDialog";
import { AttendanceToggle } from "../components/AttendanceToggle";

const RESPONSE: Record<BatchSlot["response"], { tone: Tone; label: string }> = {
  awaiting: { tone: "warning", label: "Awaiting" },
  confirmed: { tone: "success", label: "Confirmed" },
  declined: { tone: "danger", label: "Declined" },
};
const DECISION: Record<DecisionValue, { tone: Tone; label: string }> = {
  qualified: { tone: "success", label: "Qualified" },
  not_qualified: { tone: "danger", label: "Not qualified" },
  on_hold: { tone: "warning", label: "On hold" },
};

/**
 * The interview day list (M04: phone-first). Candidates are in slot order; the desk marks each one
 * Present or Absent with the large buttons. A panel member sees the same list and opens any
 * candidate's packet, but only roles holding interviews.attendance can mark.
 */
export default function InterviewDayPage() {
  const { slug: company } = useCompany();
  const { batchId = "" } = useParams();
  const day = useBatchDay(company, batchId);
  const [scoring, setScoring] = useState<BatchSlot | null>(null);

  if (day.isLoading) return <LoadingScreen label="Loading the interview day…" />;
  if (day.isError || !day.data) {
    return (
      <MessageScreen title="This interview day could not be opened">
        It may not exist, or it may belong to a job you do not sit on.
      </MessageScreen>
    );
  }
  const data = day.data;
  const { counts } = data;
  return (
    <div className="flex flex-col">
      <PageHeader
        title="Interview day"
        subtitle={`${data.jobTitle} · ${data.roundName} · ${formatDate(data.date)}`}
        breadcrumbs={[
          { label: "Interviews", to: `/c/${company}/interviews` },
          { label: "Interview day" },
        ]}
        actions={
          data.can.scores ? (
            <Button
              component={Link}
              to={`/c/${company}/interviews/day/${data.id}/scores`}
              variant="outlined"
            >
              Test scores
            </Button>
          ) : undefined
        }
      />
      <p className="m-0 mb-3 text-sm text-ink-2" aria-live="polite">
        {counts.total} candidates · {counts.present} present · {counts.absent} absent ·{" "}
        {counts.unmarked} not marked yet
      </p>
      {data.slots.length === 0 ? (
        <p className="text-sm text-ink-3">No candidates are scheduled on this day.</p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Candidates in slot order">
          {data.slots.map((slot) => (
            <li
              key={slot.interviewId}
              className="flex flex-col gap-3 rounded border border-line bg-surface p-3 md:flex-row md:items-center md:justify-between"
            >
              <div className="flex min-w-0 flex-col gap-1">
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <span className="text-lg font-semibold tabular-nums">
                    {formatTime(slot.startsAt)}
                  </span>
                  <span className="text-base font-medium">{slot.candidateName}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-3">
                  <span className="font-mono">{slot.number}</span>
                  {slot.state === "postponed" ? (
                    <ToneChip tone="warning" label="Postponed" />
                  ) : (
                    <ToneChip
                      tone={RESPONSE[slot.response].tone}
                      label={`Candidate: ${RESPONSE[slot.response].label}`}
                    />
                  )}
                  {slot.attendance === "absent" ? <ToneChip tone="danger" label="Absent" /> : null}
                  {slot.test === "marks" ? <ToneChip tone="info" label="Marks entered" /> : null}
                  {slot.test === "did_not_take" ? (
                    <ToneChip tone="neutral" label="Did not take the test" />
                  ) : null}
                  {slot.decision ? (
                    <ToneChip
                      tone={DECISION[slot.decision].tone}
                      label={DECISION[slot.decision].label}
                    />
                  ) : null}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <AttendanceToggle company={company} slot={slot} canMark={data.can.attendance} />
                {data.can.scores && slot.attendance === "present" && slot.isOpen ? (
                  <Button
                    variant="outlined"
                    sx={{ minHeight: 48 }}
                    aria-label={`${slot.test ? "Edit test score of" : "Enter marks for"} ${slot.candidateName}`}
                    onClick={() => setScoring(slot)}
                  >
                    {slot.test ? "Edit score" : "Enter marks"}
                  </Button>
                ) : null}
                {data.can.packet ? (
                  <Button
                    component={Link}
                    to={`/c/${company}/interviews/${slot.interviewId}/packet`}
                    variant="text"
                    sx={{ minHeight: 48 }}
                    aria-label={`Open packet of ${slot.candidateName}`}
                  >
                    Open packet
                  </Button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}
      {scoring ? (
        <ScoreDialogFor
          company={company}
          applicationId={scoring.applicationId}
          candidateName={scoring.candidateName}
          requireWaiverReason
          onDone={() => setScoring(null)}
          onClose={() => setScoring(null)}
        />
      ) : null}
    </div>
  );
}

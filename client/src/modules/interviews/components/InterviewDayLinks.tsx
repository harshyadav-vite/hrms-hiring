import { Button } from "@mui/material";
import { Link } from "react-router";
import type { DecisionValue, InterviewRow } from "@/api/hooks/interviews";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { AttendanceControl } from "../../interview-day/components/AttendanceToggle";

const DECISION: Record<DecisionValue, { tone: Tone; label: string }> = {
  qualified: { tone: "success", label: "Qualified" },
  not_qualified: { tone: "danger", label: "Not qualified" },
  on_hold: { tone: "warning", label: "On hold" },
};

export function DecisionChip({ decision }: { decision: DecisionValue | null | undefined }) {
  if (!decision) return <span className="text-ink-3">—</span>;
  const d = DECISION[decision];
  return <ToneChip tone={d.tone} label={d.label} />;
}

/**
 * Open packet (when the server says this viewer may: the packet key by role or a panel seat on
 * that job) and Open day sheet (when the interview belongs to an interview day).
 */
export function InterviewOpenLinks({
  company,
  interview,
}: {
  company: string;
  interview: InterviewRow;
}) {
  const canPacket = interview.can?.packet === true && interview.state !== "cancelled";
  if (!canPacket && !interview.batchId) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {canPacket ? (
        <Button
          size="small"
          variant="outlined"
          component={Link}
          to={`/c/${company}/interviews/${interview.id}/packet`}
          aria-label={`Open packet of ${interview.candidateName}`}
          sx={{ whiteSpace: "nowrap" }}
        >
          Open packet
        </Button>
      ) : null}
      {interview.batchId ? (
        <Button
          size="small"
          variant="text"
          component={Link}
          to={`/c/${company}/interviews/day/${interview.batchId}`}
          aria-label={`Open day sheet for ${interview.candidateName}`}
          sx={{ whiteSpace: "nowrap" }}
        >
          Open day sheet
        </Button>
      ) : null}
    </span>
  );
}

/** Present / Absent on the row for whoever may mark it; everyone else reads the value. */
export function AttendanceCell({
  company,
  interview,
}: {
  company: string;
  interview: InterviewRow;
}) {
  const attendance = interview.attendance ?? null;
  if (interview.can?.attendance === true && interview.state === "scheduled") {
    return (
      <AttendanceControl
        company={company}
        interviewId={interview.id}
        candidateName={interview.candidateName}
        attendance={attendance}
        isOpen={interview.isOpen !== false}
        state={interview.state}
        canMark
        size="small"
      />
    );
  }
  if (attendance === "present") return <ToneChip tone="success" label="Present" />;
  if (attendance === "absent") return <ToneChip tone="danger" label="Absent" />;
  return <span className="text-ink-3">—</span>;
}

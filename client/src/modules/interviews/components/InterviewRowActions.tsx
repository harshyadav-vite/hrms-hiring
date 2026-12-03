import { Button } from "@mui/material";
import { useState } from "react";
import type { InterviewRow } from "@/api/hooks/interviews";
import { usePermission } from "@/shared/auth";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { RescheduleDialog, ReasonDialog, ResponseDialog } from "./InterviewActionDialogs";

const RESPONSE: Record<InterviewRow["response"], { tone: Tone; label: string }> = {
  awaiting: { tone: "warning", label: "Awaiting" },
  confirmed: { tone: "success", label: "Confirmed" },
  declined: { tone: "danger", label: "Declined" },
};
const STATE: Record<InterviewRow["state"], { tone: Tone; label: string }> = {
  scheduled: { tone: "info", label: "Scheduled" },
  postponed: { tone: "warning", label: "Postponed" },
  cancelled: { tone: "neutral", label: "Cancelled" },
  completed: { tone: "success", label: "Completed" },
};

export function StateChip({ state }: { state: InterviewRow["state"] }) {
  const s = STATE[state];
  return <ToneChip tone={s.tone} label={s.label} />;
}

/** A state with nothing to answer shows a dash; otherwise the answer, in words. */
export function ResponseChip({ row }: { row: Pick<InterviewRow, "response" | "state"> }) {
  if (row.state === "cancelled" || row.state === "postponed") {
    return <span className="text-ink-3">—</span>;
  }
  const r = RESPONSE[row.response];
  return <ToneChip tone={r.tone} label={r.label} />;
}

type Open = "reschedule" | "postpone" | "cancel" | "response" | null;

/**
 * Reschedule, Postpone, Cancel and Set response for one interview, each only when the interview
 * is in a state that allows it and the user holds interviews.manage. The three that email the
 * candidate show the (i) history icon beside the button (J09).
 */
export function InterviewRowActions({
  company,
  interview,
  onDone,
}: {
  company: string;
  interview: InterviewRow;
  onDone?: () => void;
}) {
  const canManage = usePermission("interviews.manage");
  const canHistory = usePermission("messages.history.view");
  const [open, setOpen] = useState<Open>(null);
  if (!canManage) return null;
  const live = interview.state === "scheduled";
  const reschedulable = live || interview.state === "postponed";
  if (!reschedulable) return null;
  const close = () => setOpen(null);
  const done = () => {
    setOpen(null);
    onDone?.();
  };
  const history = (
    <SentHistoryIcon
      company={company}
      applicationId={interview.applicationId}
      emailType="interview_changed"
      canView={canHistory}
    />
  );
  const label = (verb: string) => `${verb} ${interview.number}`;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <Button
        size="small"
        variant="text"
        aria-label={label("Reschedule")}
        onClick={() => setOpen("reschedule")}
      >
        Reschedule
      </Button>
      {history}
      {live ? (
        <>
          <Button
            size="small"
            variant="text"
            aria-label={label("Postpone")}
            onClick={() => setOpen("postpone")}
          >
            Postpone
          </Button>
          <Button
            size="small"
            variant="text"
            aria-label={label("Set response for")}
            onClick={() => setOpen("response")}
          >
            Set response
          </Button>
        </>
      ) : null}
      <Button
        size="small"
        variant="text"
        color="error"
        aria-label={label("Cancel interview of")}
        onClick={() => setOpen("cancel")}
      >
        Cancel
      </Button>
      {open === "reschedule" ? (
        <RescheduleDialog company={company} interview={interview} onDone={done} onClose={close} />
      ) : null}
      {open === "postpone" ? (
        <ReasonDialog
          company={company}
          interview={interview}
          kind="postpone"
          onDone={done}
          onClose={close}
        />
      ) : null}
      {open === "cancel" ? (
        <ReasonDialog
          company={company}
          interview={interview}
          kind="cancel"
          onDone={done}
          onClose={close}
        />
      ) : null}
      {open === "response" ? (
        <ResponseDialog company={company} interview={interview} onDone={done} onClose={close} />
      ) : null}
    </span>
  );
}

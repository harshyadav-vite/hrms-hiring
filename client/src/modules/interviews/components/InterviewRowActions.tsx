import { useState } from "react";
import type { InterviewRow } from "@/api/hooks/interviews";
import { usePermission } from "@/shared/auth";
import { RowActions, type RowAction } from "@/shared/components/layout-kit";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { StatusBadge } from "@/shared/status";
import { EMPTY } from "@/shared/utils/format";
import { RescheduleDialog, ReasonDialog, ResponseDialog } from "./InterviewActionDialogs";

export function StateChip({ state }: { state: InterviewRow["state"] }) {
  return <StatusBadge kind="interview" value={state} />;
}

/** A state with nothing to answer shows a dash; otherwise the answer, in words. */
export function ResponseChip({ row }: { row: Pick<InterviewRow, "response" | "state"> }) {
  if (row.state === "cancelled" || row.state === "postponed") {
    return <span className="text-ink-3">{EMPTY}</span>;
  }
  return <StatusBadge kind="answer" value={row.response} />;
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
  const actions: RowAction[] = [
    { label: "Reschedule", onClick: () => setOpen("reschedule") },
    ...(live
      ? [
          { label: "Postpone", onClick: () => setOpen("postpone") },
          { label: "Set response", onClick: () => setOpen("response") },
        ]
      : []),
    { label: "Cancel interview", danger: true, onClick: () => setOpen("cancel") },
  ];
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      <RowActions name={interview.number} actions={actions} maxVisible={1} />
      {history}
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

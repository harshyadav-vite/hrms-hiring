import { Dialog, DialogTitle } from "@mui/material";
import { useId } from "react";
import { useApplicationScore, type ScoreTab } from "@/api/hooks/assessments";
import { LoadingScreen } from "@/shared/components/feedback";
import { ScoreForm } from "./ScoreForm";

interface Props {
  company: string;
  applicationId: string;
  candidateName?: string;
  tab: ScoreTab;
  /** Set it for a candidate marked Present: "Did not take the test" then needs a reason. */
  requireWaiverReason?: boolean;
  onDone(): void;
  onClose(): void;
}

/** Enter the first score, or correct it. A correction needs a reason and keeps the old value. */
export function ScoreDialog({
  company,
  applicationId,
  candidateName,
  tab,
  requireWaiverReason,
  onDone,
  onClose,
}: Props) {
  const titleId = useId();
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" aria-labelledby={titleId}>
      <DialogTitle id={titleId}>
        {tab.result !== null ? "Correct test score" : "Enter test score"}
      </DialogTitle>
      <ScoreForm
        company={company}
        applicationId={applicationId}
        {...(candidateName ? { candidateName } : {})}
        tab={tab}
        layout="dialog"
        {...(requireWaiverReason ? { requireWaiverReason } : {})}
        onDone={onDone}
        onClose={onClose}
      />
    </Dialog>
  );
}

/**
 * The dialog for a place that has no score tab data yet (the day sheet): it reads the score of the
 * application first.
 */
export function ScoreDialogFor(props: Omit<Props, "tab">) {
  const score = useApplicationScore(props.company, props.applicationId);
  if (!score.data) {
    return (
      <Dialog open onClose={props.onClose} fullWidth maxWidth="sm" aria-label="Enter test score">
        {score.isError ? (
          <p className="m-4">The test score could not be loaded.</p>
        ) : (
          <LoadingScreen label="Loading the test score…" />
        )}
      </Dialog>
    );
  }
  if (!score.data.hasTestSet) {
    return (
      <Dialog open onClose={props.onClose} fullWidth maxWidth="sm" aria-label="Enter test score">
        <p className="m-4">This job has no test set, so there is no score to enter.</p>
      </Dialog>
    );
  }
  return <ScoreDialog {...props} tab={score.data} />;
}

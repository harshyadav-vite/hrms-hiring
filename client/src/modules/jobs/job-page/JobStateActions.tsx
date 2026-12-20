import { Button } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { useJobAction, type JobDetail } from "@/api/hooks/jobs";
import { useConfirm } from "@/shared/components/confirm";
import { ACTION_UI, DONE, confirmFor, type StateAction } from "../builder/ReviewBar";
import { ReopenDialog } from "../components/ReopenDialog";

/** The actions of a post that is already live. Review and publish steps stay in the builder. */
const LIVE_ACTIONS: readonly StateAction[] = ["resume", "pause", "reopen", "close"];

export function liveActionsFor(job: Pick<JobDetail, "actions" | "panelOnly">): StateAction[] {
  if (job.panelOnly) return [];
  // The server lists only what the viewer's keys allow right now; the UI adds no permission of its own.
  return LIVE_ACTIONS.filter((a) => job.actions.includes(a));
}

/**
 * Pause / Resume / Close / Reopen on the job page, with the same confirm dialogs as the builder.
 * Hiding the buttons is a convenience: each call is checked again by the server (jobs.publish).
 */
export function JobStateActions({ company, job }: { company: string; job: JobDetail }) {
  const confirm = useConfirm();
  const act = useJobAction(company, job.id);
  const [reopening, setReopening] = useState(false);
  const actions = liveActionsFor(job);

  const run = async (action: StateAction, extra: { closingDate?: string } = {}) => {
    try {
      await act.mutateAsync({ action, ...extra });
      toast.success(`${DONE[action]}: ${job.title}`);
    } catch (e) {
      toastApiError(e, `Could not do that to "${job.title}"`);
      throw e;
    }
  };

  const onAction = async (action: StateAction) => {
    if (action === "reopen") {
      setReopening(true);
      return;
    }
    const ok = await confirm(confirmFor(action, job));
    if (!ok) return;
    try {
      await run(action);
    } catch {
      /* already reported */
    }
  };

  if (actions.length === 0) return null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Post actions">
        {actions.map((action) => {
          const ui = ACTION_UI[action];
          return (
            <Button
              key={action}
              size="small"
              variant={ui.primary ? "contained" : "outlined"}
              color={ui.danger ? "error" : "primary"}
              disabled={act.isPending}
              onClick={() => void onAction(action)}
            >
              {ui.label}
            </Button>
          );
        })}
      </div>
      <ReopenDialog
        open={reopening}
        jobTitle={job.title}
        onClose={() => setReopening(false)}
        onConfirm={async (closingDate) => {
          // A refusal is rethrown to the dialog, which shows the server's message under the date.
          await run("reopen", { closingDate });
          setReopening(false);
        }}
      />
    </>
  );
}

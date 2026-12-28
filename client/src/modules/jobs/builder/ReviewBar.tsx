import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import { useCloneJob, useJobAction, type JobAction, type JobDetail } from "@/api/hooks/jobs";
import { useConfirm, type ConfirmOptions } from "@/shared/components/confirm";
import { sentenceCase } from "@/shared/status";
import { formatDateLong, formatDateTime } from "@/shared/utils/format";
import { JobStateChip } from "../components/StateChip";
import { ReopenDialog } from "../components/ReopenDialog";
import { READINESS_LABEL, READINESS_TAB } from "../schemas";
import { BUILDER_TABS } from "./sectionRegistry";

export type StateAction = Exclude<JobAction, "clone">;

export interface ActionUi {
  label: string;
  primary?: boolean;
  danger?: boolean;
}

export const ACTION_UI: Record<StateAction, ActionUi> = {
  submit_review: { label: "Submit for review", primary: true },
  approve: { label: "Approve", primary: true },
  send_back: { label: "Send back" },
  publish: { label: "Publish", primary: true },
  pause: { label: "Pause" },
  resume: { label: "Resume", primary: true },
  close: { label: "Close", danger: true },
  reopen: { label: "Reopen", primary: true },
  archive: { label: "Archive", danger: true },
};

// Buttons in the order a person works through them.
const ORDER: JobAction[] = [
  "submit_review",
  "approve",
  "send_back",
  "publish",
  "resume",
  "pause",
  "reopen",
  "close",
  "archive",
  "clone",
];

export function confirmFor(action: StateAction, job: JobDetail): ConfirmOptions {
  const name = `"${job.title}"`;
  switch (action) {
    case "submit_review":
      return {
        title: `Submit ${name} for review?`,
        body: "An HR admin will approve it or send it back with comments. You cannot edit it while it is in review.",
        confirmLabel: "Submit for review",
      };
    case "approve":
      return {
        title: `Approve ${name}?`,
        body: "It can then be published and given its public link.",
        confirmLabel: "Approve",
      };
    case "send_back":
      return {
        title: `Send ${name} back to its author?`,
        body: "It returns to draft so the author can make changes.",
        confirmLabel: "Send back",
        reason: { label: "What should change?", required: true, minLength: 3 },
      };
    case "publish":
      return {
        title: `Publish ${name}?`,
        body: `It goes live at ${job.publicUrl}${job.closingDate ? ` and closes on ${formatDateLong(job.closingDate)} at 11:59 PM IST` : ""}.`,
        confirmLabel: "Publish",
      };
    case "pause":
      return {
        title: `Pause ${name}?`,
        body: "It leaves the careers page. Anyone with the link sees that it is not accepting applications.",
        confirmLabel: "Pause",
      };
    case "resume":
      return {
        title: `Resume ${name}?`,
        body: "It returns to the careers page and accepts applications again.",
        confirmLabel: "Resume",
      };
    case "close":
      return {
        title: `Close ${name}?`,
        body: "No new applications are accepted. You can reopen it later with a new closing date.",
        confirmLabel: "Close post",
        tone: "danger",
      };
    case "archive":
      return {
        title: `Archive ${name}?`,
        body: "It is hidden from the active list. Existing applications are kept.",
        confirmLabel: "Archive",
        tone: "danger",
      };
    case "reopen":
      return { title: "", body: "", confirmLabel: "Reopen" };
  }
}

export const DONE: Record<StateAction, string> = {
  submit_review: "Submitted for review",
  approve: "Approved",
  send_back: "Sent back to the author",
  publish: "Published",
  pause: "Paused",
  resume: "Resumed",
  close: "Closed",
  reopen: "Reopened",
  archive: "Archived",
};

export interface MissingItems {
  missing: string[];
  details: string[];
}

function tabLabel(id: string | undefined): string {
  return BUILDER_TABS.find((t) => t.id === id)?.label ?? "the tab";
}

function MissingList({ items, onGo }: { items: MissingItems; onGo(tab: string): void }) {
  const codes = [...items.details, ...items.missing];
  return (
    <ul className="m-0 flex list-none flex-col gap-1 p-0">
      {codes.map((code) => (
        <li key={code} className="flex items-center justify-between gap-2 text-sm">
          <span>{READINESS_LABEL[code] ?? sentenceCase(code)}</span>
          {READINESS_TAB[code] ? (
            <Button size="small" variant="text" onClick={() => onGo(READINESS_TAB[code] ?? "details")}>
              {`Open ${tabLabel(READINESS_TAB[code])}`}
            </Button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function NotReadyDialog({
  open,
  items,
  onClose,
  onGo,
}: {
  open: boolean;
  items: MissingItems;
  onClose(): void;
  onGo(tab: string): void;
}) {
  const titleId = useId();
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs" aria-labelledby={titleId}>
      <DialogTitle id={titleId}>This post is not ready for review</DialogTitle>
      <DialogContent>
        <p className="mt-0 text-sm text-ink-2">Finish these first, then submit it again:</p>
        <MissingList
          items={items}
          onGo={(tab) => {
            onClose();
            onGo(tab);
          }}
        />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Close</Button>
      </DialogActions>
    </Dialog>
  );
}

export interface ReviewBarProps {
  company: string;
  job: JobDetail;
  onGoToTab(tab: string): void;
  onCloned(id: string): void;
}

/** Status line, readiness list and the review / publish actions of the post. Every action asks for
 * a confirmation that names the post. */
export function ReviewBar({ company, job, onGoToTab, onCloned }: ReviewBarProps) {
  const confirm = useConfirm();
  const act = useJobAction(company, job.id);
  const clone = useCloneJob(company);
  const [notReady, setNotReady] = useState<MissingItems | null>(null);
  const [reopening, setReopening] = useState(false);

  const run = async (action: StateAction, extra: { comment?: string; closingDate?: string } = {}) => {
    try {
      await act.mutateAsync({ action, ...extra });
      toast.success(`${DONE[action]}: ${job.title}`);
    } catch (e) {
      const err = normalizeError(e);
      if (err.code === "JOB_NOT_READY") {
        setNotReady({
          missing: err.fieldErrors.missing ?? [],
          details: err.fieldErrors.details ?? [],
        });
      } else {
        toastApiError(e, `Could not do that to "${job.title}"`);
      }
      throw e;
    }
  };

  const onAction = async (action: JobAction) => {
    if (action === "clone") {
      const ok = await confirm({
        title: `Clone "${job.title}"?`,
        body: "A draft copy is created with the same details, panel, scoring, form, test set, checklist and offer template. Dates and the requisition are not copied: pick an approved requisition for the copy.",
        confirmLabel: "Create copy",
      });
      if (!ok) return;
      try {
        const copy = await clone.mutateAsync({ id: job.id });
        toast.success(`Created a draft copy of ${job.title}`);
        onCloned(copy.id);
      } catch (e) {
        toastApiError(e, "Could not clone this post");
      }
      return;
    }
    if (action === "reopen") {
      setReopening(true);
      return;
    }
    if (action === "submit_review" && !job.readiness.ready) {
      setNotReady({ missing: job.readiness.missing, details: job.readiness.details });
      return;
    }
    const result = await confirm(confirmFor(action, job));
    if (!result) return;
    try {
      await run(action, result.reason ? { comment: result.reason } : {});
    } catch {
      /* already reported */
    }
  };

  const actions = ORDER.filter((a) => job.actions.includes(a));
  const sentBack =
    job.state === "draft" && job.lastReview && ["sent_back", "auto_returned"].includes(job.lastReview.action);
  const notReadyItems = { missing: job.readiness.missing, details: job.readiness.details };
  const showReadiness = job.state === "draft" && !job.readiness.ready;

  return (
    <section
      aria-label="Review and publishing"
      className="mb-4 flex flex-col gap-3 rounded-lg border border-line bg-surface p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <JobStateChip value={job.state} />
          <span className="text-sm text-ink-2">{statusText(job)}</span>
        </div>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Post actions">
          {actions.map((action) => {
            const ui = action === "clone" ? { label: "Clone" } : ACTION_UI[action];
            const busy = act.isPending || clone.isPending;
            return (
              <Button
                key={action}
                size="small"
                variant={"primary" in ui && ui.primary ? "contained" : "outlined"}
                color={"danger" in ui && ui.danger ? "error" : "primary"}
                disabled={busy}
                onClick={() => void onAction(action)}
              >
                {ui.label}
              </Button>
            );
          })}
        </div>
      </div>
      {job.actionNotes.approve ? (
        <Alert severity="info">{job.actionNotes.approve}</Alert>
      ) : null}
      {sentBack && job.lastReview ? (
        <Alert severity="warning">
          {job.lastReview.action === "sent_back"
            ? `Sent back by ${job.lastReview.actorName}`
            : "Returned to review after an edit"}
          {job.lastReview.comment ? `: ${job.lastReview.comment}` : "."}
        </Alert>
      ) : null}
      {showReadiness ? (
        <div>
          <p className="m-0 mb-1 text-sm font-medium text-ink-1">Before you can submit it for review</p>
          <MissingList items={notReadyItems} onGo={onGoToTab} />
        </div>
      ) : null}
      <NotReadyDialog
        open={notReady !== null}
        items={notReady ?? { missing: [], details: [] }}
        onClose={() => setNotReady(null)}
        onGo={onGoToTab}
      />
      <ReopenDialog
        open={reopening}
        jobTitle={job.title}
        onClose={() => setReopening(false)}
        onConfirm={async (closingDate) => {
          await run("reopen", { closingDate });
          setReopening(false);
        }}
      />
    </section>
  );
}

function statusText(job: JobDetail): string {
  const review = job.lastReview;
  switch (job.state) {
    case "draft":
      return "Only the people on this team can see it.";
    case "in_review":
      return review
        ? `Waiting for an HR admin since ${formatDateTime(review.at)}.`
        : "Waiting for an HR admin.";
    case "approved":
      return "Approved. It is not public until it is published.";
    case "published":
      return job.closingDate
        ? `Live. Closes on ${formatDateLong(job.closingDate)} at 11:59 PM IST.`
        : "Live on the careers page.";
    case "paused":
      return "Paused. The link says it is not accepting applications.";
    case "closed":
      return "Closed to new applications.";
    case "archived":
      return "Archived.";
  }
}

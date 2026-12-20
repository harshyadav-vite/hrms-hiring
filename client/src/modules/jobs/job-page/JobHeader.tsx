import { Button } from "@mui/material";
import { Link } from "react-router";
import type { JobDetail } from "@/api/hooks/jobs";
import { ToneChip } from "@/shared/components/chips";
import { Icon } from "@/shared/components/feedback";
import { formatDate } from "@/shared/utils/format";
import { CopyLinkButton } from "../components/CopyLinkButton";
import { QrMenu } from "../components/QrMenu";
import { JobStateChip } from "../components/StateChip";
import { jobBuildPath } from "../jobPaths";
import { JobStateActions } from "./JobStateActions";

/** Buttons on the right of the page title: link, QR and Edit job. None of them for a panel-only viewer. */
export function JobHeaderButtons({
  company,
  job,
  canEdit,
}: {
  company: string;
  job: JobDetail;
  canEdit: boolean;
}) {
  if (job.panelOnly) return null;
  return (
    <>
      <QrMenu company={company} job={job} />
      <CopyLinkButton job={job} />
      {canEdit ? (
        <Button
          component={Link}
          to={jobBuildPath(company, job.id)}
          variant="contained"
          startIcon={<Icon name="Pencil" size={15} decorative />}
        >
          Edit job
        </Button>
      ) : null}
    </>
  );
}

/**
 * State, openings, closing date and the live-state actions. The chips row holds the state chip and,
 * for a job made from a rehire requisition, the Rehire chip (same rule as the builder header). A
 * panel-only viewer gets no requisition from the server, so the chip never shows for them.
 */
export function JobSummary({ company, job }: { company: string; job: JobDetail }) {
  return (
    <section
      aria-label="Job summary"
      className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface p-3"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="flex flex-wrap items-center gap-2" data-slot="job-header-chips">
          <JobStateChip value={job.state} />
          {job.requisition?.reason === "rehire" ? <ToneChip tone="accent" label="Rehire" /> : null}
        </span>
        <span className="text-sm text-ink-2">
          {`Hired ${job.hiredCount} of ${job.openings} ${job.openings === 1 ? "opening" : "openings"}`}
        </span>
        <span className="text-sm text-ink-2">
          {job.closingDate ? `Closing date ${formatDate(job.closingDate)}` : "No closing date"}
        </span>
      </div>
      <JobStateActions company={company} job={job} />
    </section>
  );
}

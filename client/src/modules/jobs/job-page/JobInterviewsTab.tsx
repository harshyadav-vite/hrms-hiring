import { useMemo } from "react";
import type { JobDetail } from "@/api/hooks/jobs";
import { InterviewsGrid } from "../../interviews/components/InterviewsGrid";
import {
  ApplicantDrawer,
  DRAWER_ROW_MIN_HEIGHT,
  useOpenApplicant,
} from "../../pipeline/components/ApplicantDrawer";
import { registeredActions, registeredTabs } from "../../pipeline/registry";

const HIDDEN_COLUMNS = ["jobId"] as const;

/**
 * Interviews of this job: the shared interview grid pinned to the job (the server scopes it too).
 * A row opens that applicant in a drawer on this page, on its Interviews tab; the drawer refuses an
 * application of another job. Panel members use the same drawer: the server limits what it shows.
 */
export function JobInterviewsTab({ company, job }: { company: string; job: JobDetail }) {
  const fixedParams = useMemo(() => ({ jobId: job.id }), [job.id]);
  const { openId, tab, setOpen, setTab } = useOpenApplicant();
  return (
    <div className={`flex min-h-0 flex-1 gap-3 ${openId ? DRAWER_ROW_MIN_HEIGHT : ""}`}>
      <section aria-label="Interview list" className="min-w-0 flex-1">
        <InterviewsGrid
          id="job-interviews"
          fixedParams={fixedParams}
          hideColumns={HIDDEN_COLUMNS}
          onRowOpen={(r) => setOpen(r.applicationId, Boolean(openId), "interviews")}
        />
      </section>
      <ApplicantDrawer
        company={company}
        openId={openId}
        tab={tab}
        setOpen={setOpen}
        setTab={setTab}
        tabs={registeredTabs}
        actions={registeredActions}
        pinnedJobId={job.id}
      />
    </div>
  );
}

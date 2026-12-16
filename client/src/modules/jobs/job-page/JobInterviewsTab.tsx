import { useMemo } from "react";
import type { JobDetail } from "@/api/hooks/jobs";
import { InterviewsGrid } from "../../interviews/components/InterviewsGrid";

const HIDDEN_COLUMNS = ["jobId"] as const;

/** Interviews of this job: the shared interview grid pinned to the job (the server scopes it too). */
export function JobInterviewsTab({ job }: { company: string; job: JobDetail }) {
  const fixedParams = useMemo(() => ({ jobId: job.id }), [job.id]);
  return (
    <div className="min-h-0 flex-1">
      <InterviewsGrid id="job-interviews" fixedParams={fixedParams} hideColumns={HIDDEN_COLUMNS} />
    </div>
  );
}

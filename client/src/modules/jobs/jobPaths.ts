import type { JobState } from "@/api/hooks/jobs";

/** Posts that have been published at some point: they open the job page, not the builder. */
const LIVE_STATES: readonly JobState[] = ["published", "paused", "closed", "archived"];

export function isLiveState(state: JobState): boolean {
  return LIVE_STATES.includes(state);
}

export const jobPagePath = (company: string, id: string): string => `/c/${company}/jobs/${id}`;
export const jobBuildPath = (company: string, id: string): string =>
  `/c/${company}/jobs/${id}/build`;

/** Where a row of the Jobs list goes: live posts to the job page, the rest to the builder. */
export function jobHomePath(company: string, job: { id: string; state: JobState }): string {
  return isLiveState(job.state) ? jobPagePath(company, job.id) : jobBuildPath(company, job.id);
}

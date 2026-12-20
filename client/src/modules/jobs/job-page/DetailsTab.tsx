import type { ReactNode } from "react";
import { useTestSet } from "@/api/hooks/assessments";
import type { JobDetail, JobVisibility } from "@/api/hooks/jobs";
import { useAllTemplates } from "@/api/hooks/stages";
import { JobDetailsPreview } from "../builder/PreviewPane";

const VISIBILITY: Record<JobVisibility, string> = {
  public: "Public: listed on the careers page",
  link_only: "Link only: not listed, anyone with the link can apply",
  internal: "Internal: staff only",
};

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-ink-3">{term}</dt>
      <dd className="m-0 text-ink-1">{children}</dd>
    </div>
  );
}

/**
 * The post as candidates read it (rich text arrives with it), then the facts only the team sees.
 * A panel-only viewer gets the post and the plain settings, none of the lookups behind other keys.
 */
export function DetailsTab({ company, job }: { company: string; job: JobDetail }) {
  const staff = !job.panelOnly;
  const templates = useAllTemplates(company, staff && Boolean(job.stageTemplateId));
  const testSet = useTestSet(company, job.id, staff);
  const template = job.stageTemplateId
    ? templates.data?.find((t) => t.id === job.stageTemplateId)?.name
    : "Standard pipeline";
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <JobDetailsPreview job={job} draft={null} />
      <section
        aria-labelledby="job-team-facts"
        className="h-fit rounded-lg border border-line bg-surface p-4"
      >
        <h2 id="job-team-facts" className="m-0 mb-3 text-base font-semibold text-ink-1">
          For the team only
        </h2>
        <dl className="m-0 grid grid-cols-[8rem_1fr] gap-x-3 gap-y-2 text-sm">
          <Row term="Visibility">{VISIBILITY[job.visibility]}</Row>
          <Row term="Applications">
            {job.oneApplicationPerEmail
              ? "One per email address"
              : "More than one per email address"}
          </Row>
          {template ? <Row term="Stage template">{template}</Row> : null}
          {staff && testSet.data ? (
            <Row term="Test set">{testSet.data.exists ? "Yes, set up" : "No test set"}</Row>
          ) : null}
        </dl>
      </section>
    </div>
  );
}

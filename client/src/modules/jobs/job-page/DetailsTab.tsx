import { useTestSet } from "@/api/hooks/assessments";
import type { JobDetail, JobVisibility } from "@/api/hooks/jobs";
import { useAllTemplates } from "@/api/hooks/stages";
import {
  CopyField,
  DetailList,
  SectionCard,
  type DetailItem,
} from "@/shared/components/layout-kit";
import { JobDetailsPreview } from "../builder/PreviewPane";

/** Candidates can open the link only while the post is live or paused. */
const LINK_STATES = ["published", "paused"];

const VISIBILITY: Record<JobVisibility, string> = {
  public: "Public: listed on the careers page",
  link_only: "Link only: not listed, anyone with the link can apply",
  internal: "Internal: staff only",
};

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
  const facts: DetailItem[] = [
    { label: "Visibility", value: VISIBILITY[job.visibility] },
    {
      label: "Applications",
      value: job.oneApplicationPerEmail
        ? "One per email address"
        : "More than one per email address",
    },
  ];
  if (template) facts.push({ label: "Stage template", value: template });
  if (staff && testSet.data) {
    facts.push({ label: "Test set", value: testSet.data.exists ? "Yes, set up" : "No test set" });
  }
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <JobDetailsPreview job={job} draft={null} />
      <SectionCard title="For the team only" className="h-fit">
        <div className="flex flex-col gap-4">
          <DetailList columns={1} items={facts} />
          {staff && LINK_STATES.includes(job.state) ? (
            <CopyField
              label="Public link"
              value={job.publicUrl}
              hint="Share it with candidates, or paste it into a job board."
            />
          ) : null}
        </div>
      </SectionCard>
    </div>
  );
}

import type { JobBuilderSection, JobBuilderSectionProps } from "@/app/registry-types";
import type { JobDetail } from "@/api/hooks/jobs";
import {
  formatDateLong,
  formatExperience,
  formatINR,
} from "@/shared/utils/format";
import { SafeHtml } from "@/modules/messaging/components/SafeHtml";
import { isBlankHtml } from "@/shared/components/rich-text/sanitize";
import type { PreviewDraft } from "./BuilderContext";

/** Tab 1 as a candidate will see it, from the post or from the unsaved edits when there are some. */
function viewOf(job: JobDetail, draft: PreviewDraft | null): PreviewDraft {
  if (draft) return draft;
  return {
    title: job.title,
    locations: job.locations.map((l) => l.name),
    employmentType: job.employmentType?.name ?? "",
    expMin: job.expMin,
    expMax: job.expMax,
    openings: job.openings,
    salaryMin: job.salaryMin,
    salaryMax: job.salaryMax,
    showSalary: job.showSalary,
    description: job.description,
    responsibilities: job.responsibilities,
    requirements: job.requirements,
    skills: job.skills,
    closingDate: job.closingDate ?? "",
  };
}

function experienceLine(v: PreviewDraft): string | null {
  if (!v.expMin && !v.expMax) return null;
  const min = v.expMin ?? { years: 0, months: 0 };
  if (!v.expMax) return `${formatExperience(min.years, min.months)} or more`;
  return `${formatExperience(min.years, min.months)} to ${formatExperience(v.expMax.years, v.expMax.months)}`;
}

function salaryLine(v: PreviewDraft): string | null {
  if (!v.showSalary) return null;
  if (v.salaryMin === null && v.salaryMax === null) return null;
  if (v.salaryMin !== null && v.salaryMax !== null) {
    return `${formatINR(v.salaryMin)} to ${formatINR(v.salaryMax)} per year`;
  }
  return v.salaryMin !== null ? `From ${formatINR(v.salaryMin)} per year` : `Up to ${formatINR(v.salaryMax)} per year`;
}

function Block({ title, text }: { title: string; text: string }) {
  if (isBlankHtml(text)) return null;
  return (
    <section className="mt-3">
      <h4 className="m-0 text-sm font-semibold text-ink-1">{title}</h4>
      {/* The editor's HTML, cleaned with the job policy before it is shown (SEC-V16-01). */}
      <SafeHtml html={text} policy="job" className="rich-text mt-1 text-sm text-ink-2" />
    </section>
  );
}

export function JobDetailsPreview({ job, draft }: { job: JobDetail; draft: PreviewDraft | null }) {
  const v = viewOf(job, draft);
  const facts = [
    v.locations.join(", "),
    v.employmentType,
    experienceLine(v),
    v.openings ? `${v.openings} ${v.openings === 1 ? "opening" : "openings"}` : null,
  ].filter((x): x is string => Boolean(x));
  const salary = salaryLine(v);
  return (
    <article aria-label="Job details as candidates see them" className="rounded-lg border border-line bg-surface p-4">
      <h3 className="m-0 text-lg font-semibold text-ink-1" style={{ fontFamily: "var(--font-heading)" }}>
        {v.title || "Untitled job"}
      </h3>
      <p className="m-0 mt-1 text-sm text-ink-3">{job.department.name}</p>
      {facts.length > 0 ? <p className="m-0 mt-1 text-sm text-ink-2">{facts.join(" · ")}</p> : null}
      {salary ? <p className="m-0 mt-1 text-sm font-medium text-ink-1">{salary}</p> : null}
      <Block title="About the role" text={v.description} />
      <Block title="Responsibilities" text={v.responsibilities} />
      <Block title="Requirements" text={v.requirements} />
      {v.skills.length > 0 ? (
        <section className="mt-3">
          <h4 className="m-0 text-sm font-semibold text-ink-1">Skills</h4>
          <ul className="m-0 mt-1 flex list-none flex-wrap gap-1 p-0">
            {v.skills.map((s) => (
              <li key={s} className="rounded-full bg-surface-2 px-2 py-0.5 text-xs text-ink-2">
                {s}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {v.closingDate ? (
        <p className="m-0 mt-3 text-xs text-ink-3">
          Applications close on {formatDateLong(v.closingDate)} at 11:59 PM IST.
        </p>
      ) : null}
      <p className="m-0 mt-3 text-xs text-ink-3">
        The Apply button and the application form follow, as set up on the Application form tab.
      </p>
    </article>
  );
}

export interface PreviewPaneProps {
  job: JobDetail;
  draft: PreviewDraft | null;
  sections: JobBuilderSection[];
  sectionProps: JobBuilderSectionProps;
}

/** Right-hand pane of the builder: the job details, then every `Preview` a section registered. */
export function PreviewPane({ job, draft, sections, sectionProps }: PreviewPaneProps) {
  const previews = sections.filter((s) => s.Preview);
  return (
    <section aria-labelledby="builder-preview-title" className="flex flex-col gap-3">
      <div>
        <h2 id="builder-preview-title" className="m-0 text-base font-semibold text-ink-1">
          Candidate preview
        </h2>
        <p className="m-0 text-xs text-ink-3">
          {job.state === "published"
            ? "This is live on the careers page."
            : "Candidates see this once the post is published."}{" "}
          Only the first two tabs are ever shown to candidates.
        </p>
      </div>
      <JobDetailsPreview job={job} draft={draft} />
      {previews.map((section) => {
        const Preview = section.Preview;
        if (!Preview) return null;
        return (
          <section key={section.id} aria-label={`${section.title} preview`}>
            <Preview {...sectionProps} />
          </section>
        );
      })}
    </section>
  );
}

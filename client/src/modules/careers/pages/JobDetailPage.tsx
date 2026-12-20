import { Alert, Button } from "@mui/material";
import { Link, useParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { usePublicJob, type PublicJob } from "@/api/hooks/careers";
import { Icon } from "@/shared/components/feedback/Icon";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback/Screens";
import { SafeHtml } from "@/modules/messaging/components/SafeHtml";
import { isBlankHtml } from "@/shared/components/rich-text/sanitize";
import { useCompanyBranding } from "@/shared/public";
import { formatDate } from "@/shared/utils/format";
import { experienceText, locationsText, salaryText } from "../jobFormat";

function Section(props: { title: string; text: string }) {
  if (isBlankHtml(props.text)) return null;
  return (
    <section className="mt-6">
      <h2 className="m-0 mb-2 text-2xl">{props.title}</h2>
      {/* Sanitised HTML from the job builder, cleaned again here with the job policy (SEC-V16-01). */}
      <SafeHtml html={props.text} policy="job" className="rich-text break-words text-ink-1" />
    </section>
  );
}

function Facts({ job }: { job: PublicJob }) {
  const rows: Array<[string, string | null]> = [
    ["Department", job.department?.name ?? null],
    ["Location", locationsText(job)],
    ["Employment type", job.employmentType?.name ?? null],
    ["Experience", experienceText(job.experience)],
    ["Openings", String(job.openings)],
    ["Salary", salaryText(job.salaryRange)],
    ["Apply by", job.closingAt ? formatDate(job.closingAt) : null],
  ];
  return (
    <dl className="m-0 grid gap-x-6 gap-y-3 rounded-lg border border-line bg-surface p-4 sm:grid-cols-2">
      {rows.map(([label, value]) =>
        value ? (
          <div key={label} className="flex flex-col">
            <dt className="text-sm font-semibold text-ink-3">{label}</dt>
            <dd className="m-0 text-ink-1">{value}</dd>
          </div>
        ) : null,
      )}
    </dl>
  );
}

/** `/careers/:company/jobs/:slug`: the job, with Apply (or the "not accepting" notice). */
export default function JobDetailPage() {
  const { company = "", slug = "" } = useParams();
  const companyQuery = useCompanyBranding(company);
  const jobQuery = usePublicJob(company, slug);
  const back = (
    <Link to={`/careers/${company}`} className="inline-flex min-h-11 items-center gap-1 text-base">
      <Icon name="ChevronLeft" decorative size={16} />
      All jobs
    </Link>
  );

  if (jobQuery.isPending || companyQuery.isPending) return <LoadingScreen label="Loading job…" />;
  if (jobQuery.isError) {
    const notFound = normalizeError(jobQuery.error).status === 404;
    return (
      <MessageScreen
        title={notFound ? "This job is not available" : "We could not load this job"}
        actions={
          <Button component={Link} to={`/careers/${company}`} variant="contained" size="medium">
            See all jobs
          </Button>
        }
      >
        {notFound
          ? "It may have been removed, or the link is not correct."
          : "Please try again in a little while."}
      </MessageScreen>
    );
  }

  const job = jobQuery.data;
  return (
    <article className="text-base">
      <nav aria-label="Back to all jobs">{back}</nav>
      <h1 className="m-0 mb-3 mt-1 break-words text-3xl leading-tight sm:text-4xl">{job.title}</h1>

      {job.acceptingApplications ? (
        <div className="mb-4">
          <Button
            component={Link}
            to={`/careers/${company}/jobs/${job.slug}/apply`}
            variant="contained"
            size="large"
            className="min-h-12 px-6"
          >
            Apply for this job
          </Button>
        </div>
      ) : (
        <Alert severity="warning" role="status" className="mb-4">
          {job.notAcceptingMessage ?? "This job is not accepting applications."}
        </Alert>
      )}

      <Facts job={job} />
      <Section title="About the role" text={job.description} />
      <Section title="Responsibilities" text={job.responsibilities} />
      <Section title="Requirements" text={job.requirements} />
      {job.skills.length > 0 ? (
        <section className="mt-6">
          <h2 className="m-0 mb-2 text-2xl">Skills</h2>
          <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
            {job.skills.map((skill) => (
              <li key={skill} className="rounded-full bg-surface-3 px-3 py-1 text-ink-1">
                {skill}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {job.acceptingApplications ? (
        <div className="mt-8">
          <Button
            component={Link}
            to={`/careers/${company}/jobs/${job.slug}/apply`}
            variant="contained"
            size="large"
            className="min-h-12 px-6"
          >
            Apply for this job
          </Button>
        </div>
      ) : (
        <p className="mt-8">
          <Link to={`/careers/${company}`}>See other open jobs</Link>
        </p>
      )}
    </article>
  );
}

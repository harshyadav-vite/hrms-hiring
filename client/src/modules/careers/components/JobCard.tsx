import { Link } from "react-router";
import type { PublicJobSummary } from "@/api/hooks/careers";
import { Icon } from "@/shared/components/feedback/Icon";
import type { IconName } from "@/shared/icons";
import { formatDate } from "@/shared/utils/format";
import { experienceText, locationsText, salaryText } from "../jobFormat";

function Fact(props: { icon: IconName; label: string; children: string }) {
  return (
    <li className="flex items-center gap-1.5">
      <Icon name={props.icon} decorative size={16} />
      <span className="sr-only">{props.label}: </span>
      <span>{props.children}</span>
    </li>
  );
}

/** One job in the list. The title is the only link; it stretches over the whole card. */
export function JobCard({ company, job }: { company: string; job: PublicJobSummary }) {
  const location = locationsText(job);
  const experience = experienceText(job.experience);
  const salary = salaryText(job.salaryRange);
  return (
    <li className="relative rounded-lg border border-line bg-surface p-4 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus hover:border-line-strong">
      <h2 className="m-0 text-2xl leading-tight">
        <Link
          to={`/careers/${company}/jobs/${job.slug}`}
          className="text-ink-1 no-underline after:absolute after:inset-0 after:content-[''] focus-visible:outline-none"
        >
          {job.title}
        </Link>
      </h2>
      <ul className="m-0 mt-2 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-ink-2">
        {job.department ? (
          <Fact icon="Building2" label="Department">
            {job.department.name}
          </Fact>
        ) : null}
        {location ? (
          <Fact icon="Globe" label="Location">
            {location}
          </Fact>
        ) : null}
        {job.employmentType ? (
          <Fact icon="Briefcase" label="Employment type">
            {job.employmentType.name}
          </Fact>
        ) : null}
        {experience ? (
          <Fact icon="Clock" label="Experience">
            {experience}
          </Fact>
        ) : null}
        {salary ? (
          <Fact icon="IndianRupee" label="Salary">
            {salary}
          </Fact>
        ) : null}
      </ul>
      {job.summary ? <p className="m-0 mt-2 text-ink-2">{job.summary}</p> : null}
      {job.closingAt ? (
        <p className="m-0 mt-2 text-ink-3">
          Apply by <time dateTime={job.closingAt}>{formatDate(job.closingAt)}</time>
        </p>
      ) : null}
    </li>
  );
}

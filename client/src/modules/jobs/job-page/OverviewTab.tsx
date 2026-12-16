import type { ReactNode } from "react";
import { useStageCounts, type StageCount } from "@/api/hooks/applications";
import type { JobDetail } from "@/api/hooks/jobs";
import { usePermission } from "@/shared/auth";
import { formatDate, formatDateTime } from "@/shared/utils/format";

const REVIEW_LABEL: Record<string, string> = {
  submitted: "Submitted for review",
  approved: "Approved",
  sent_back: "Sent back",
  auto_returned: "Returned to review after an edit",
  published: "Published",
  paused: "Paused",
  closed: "Closed",
  reopened: "Reopened",
  archived: "Archived",
};

function Card({ title, children }: { title: string; children: ReactNode }) {
  const id = `ov-${title.toLowerCase().replace(/[^a-z]+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="rounded-lg border border-line bg-surface p-4">
      <h2 id={id} className="m-0 mb-3 text-base font-semibold text-ink-1">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="m-0 grid grid-cols-[10rem_1fr] gap-x-3 gap-y-2 text-sm">
      {rows.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="text-ink-3">{term}</dt>
          <dd className="m-0 text-ink-1">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Funnel as text rows with a bar: every count is written out, the bar is only a picture of it. */
function Funnel({ stages, closed }: { stages: StageCount[]; closed: StageCount[] }) {
  const max = Math.max(1, ...stages.map((s) => s.count));
  return (
    <>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {stages.map((s) => (
          <li key={s.key} className="grid grid-cols-[9rem_1fr_3rem] items-center gap-3 text-sm">
            <span className="text-ink-2">{s.label}</span>
            <span aria-hidden="true" className="h-2 rounded bg-surface-2">
              <span
                className="block h-2 rounded bg-brand"
                style={{ width: `${Math.round((s.count / max) * 100)}%` }}
              />
            </span>
            <span className="text-right font-medium text-ink-1">{s.count}</span>
          </li>
        ))}
      </ul>
      <p className="m-0 mt-3 text-sm text-ink-2">
        {`Closed: ${closed.map((c) => `${c.label} ${c.count}`).join(", ")}`}
      </p>
    </>
  );
}

function names(people: { id: string; fullName: string }[]): string {
  return people.length > 0 ? people.map((p) => p.fullName).join(", ") : "—";
}

/** Funnel, key dates and the people and rounds of the post. */
export function OverviewTab({ company, job }: { company: string; job: JobDetail }) {
  const canReadApplications = usePermission("applications.read");
  const counts = useStageCounts(company, job.id, canReadApplications);
  const review = job.lastReview;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {canReadApplications ? (
        <Card title="Applicant funnel">
          {counts.isPending ? (
            <p className="m-0 text-sm text-ink-3">Loading the counts…</p>
          ) : counts.isError ? (
            <p role="alert" className="m-0 text-sm text-danger">
              The counts are not available right now.
            </p>
          ) : (
            <>
              <p className="m-0 mb-3 text-sm text-ink-2">{`${counts.data.open} open of ${counts.data.total} applications`}</p>
              <Funnel stages={counts.data.stages} closed={counts.data.closed} />
            </>
          )}
        </Card>
      ) : null}
      <Card title="Key dates">
        <Facts
          rows={[
            ["Created", formatDate(job.createdAt)],
            ["Published", job.publishedAt ? formatDate(job.publishedAt) : "Not published yet"],
            [
              "Last review decision",
              review
                ? `${REVIEW_LABEL[review.action] ?? review.action} by ${review.actorName}, ${formatDateTime(review.at)}`
                : "—",
            ],
            ["Closing date", job.closingDate ? formatDate(job.closingDate) : "—"],
          ]}
        />
      </Card>
      <Card title="People">
        <Facts
          rows={[
            ["Hiring manager", job.hiringManager?.fullName ?? "—"],
            ["Recruiters", names(job.recruiters)],
            ["Interview panel", names(job.panel)],
          ]}
        />
      </Card>
      <Card title="Interview rounds">
        {job.rounds.length > 0 ? (
          <ol className="m-0 list-decimal pl-5 text-sm text-ink-1">
            {job.rounds.map((r) => (
              <li key={r.no}>{r.name}</li>
            ))}
          </ol>
        ) : (
          <p className="m-0 text-sm text-ink-3">No rounds set up.</p>
        )}
      </Card>
    </div>
  );
}

import { Alert } from "@mui/material";
import dayjs from "dayjs";
import { Link } from "react-router";
import { APPLICATIONS_ENDPOINT } from "@/api/hooks/applications";
import { INTERVIEWS_ENDPOINT, type InterviewRow } from "@/api/hooks/interviews";
import { useHealth, type HealthSnapshot } from "@/api/hooks/ops";
import { useAuthStore } from "@/shared/auth/authStore";
import { useCompany, usePermission } from "@/shared/auth/permissions";
import { PageHeader } from "@/shared/components/PageHeader";
import { Icon } from "@/shared/components/feedback/Icon";
import { SectionCard } from "@/shared/components/layout-kit";
import { useListQuery } from "@/shared/hooks/useListQuery";
import type { IconName } from "@/shared/icons";
import { StatusBadge, statusLook } from "@/shared/status";
import { formatDateTime, formatNumber, todayIst } from "@/shared/utils/format";
import { SetupChecklistBanner } from "@/modules/company-setup/components/SetupChecklistBanner";

const day = (iso: string, add: number) => dayjs(iso).add(add, "day").format("YYYY-MM-DD");

/** A count from an existing list endpoint (the list envelope carries `count`; one small page). */
function useCount(endpoint: string, params: Record<string, string>, enabled: boolean) {
  const q = useListQuery<unknown>(endpoint, { ...params, pageSize: "25" }, { enabled });
  return {
    enabled,
    count: enabled ? q.data?.count : undefined,
    loading: enabled && q.isLoading,
    error: enabled && q.isError,
  };
}
type Count = ReturnType<typeof useCount>;

function KpiCard({
  label,
  icon,
  count,
  to,
  attention = false,
}: {
  label: string;
  icon: IconName;
  count: Count;
  to?: string;
  attention?: boolean;
}) {
  const value = count.loading
    ? "…"
    : count.error || count.count === undefined
      ? "—"
      : formatNumber(count.count);
  const flagged = attention && (count.count ?? 0) > 0;
  const body = (
    <>
      <span className="flex items-center justify-between gap-2">
        <span className="text-ink-2">{label}</span>
        <span
          aria-hidden="true"
          className={`flex h-8 w-8 items-center justify-center rounded-ui ${flagged ? "bg-[var(--chip-warning-bg)] text-[var(--chip-warning-fg)]" : "bg-primary-50 text-primary-600"}`}
        >
          <Icon name={icon} size={18} decorative />
        </span>
      </span>
      <span className="text-2xl font-semibold text-ink-1" aria-live="polite">
        {value}
      </span>
      {count.error ? <span className="text-xs text-ink-3">Could not be counted.</span> : null}
    </>
  );
  const cls =
    "flex flex-col gap-2 rounded-card border border-line bg-surface p-4 text-ink-1 no-underline";
  return to ? (
    <Link to={to} className={`${cls} hover:border-primary-300 hover:bg-primary-50`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function failingChecks(h: HealthSnapshot | undefined): number {
  if (!h) return 0;
  return Object.values(h).filter((v) => {
    const status = (v as { status?: unknown } | null)?.status;
    return typeof status === "string" && statusLook("health", status).tone === "danger";
  }).length;
}

/**
 * Home (v1.7): today's work at a glance. Every number comes from a list endpoint that already
 * exists, so it is company-scoped and filtered by the server exactly like the list it links to.
 * Cards and rows appear only for the keys the person holds.
 */
export default function HomePage() {
  const { company } = useCompany();
  const slug = company.slug;
  const base = `/c/${slug}`;
  const today = todayIst();
  const monthStart = `${today.slice(0, 8)}01`;
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);

  const canInterviews = usePermission("interviews.view");
  const canApplications = usePermission("applications.read");
  const canApproveReqs = usePermission("requisitions.approve");
  const canApproveJobs = usePermission("jobs.approve");
  const canJobs = usePermission("jobs.view");
  const canSendLog = usePermission("messages.log.view");

  const scheduled = { state: "scheduled" };
  const todayCount = useCount(
    INTERVIEWS_ENDPOINT,
    { ...scheduled, startsAt_from: today, startsAt_to: today },
    canInterviews,
  );
  const weekCount = useCount(
    INTERVIEWS_ENDPOINT,
    { ...scheduled, startsAt_from: day(today, 1), startsAt_to: day(today, 7) },
    canInterviews,
  );
  const monthApps = useCount(
    APPLICATIONS_ENDPOINT,
    { applied_from: monthStart, applied_to: today },
    canApplications,
  );

  const attention = [
    {
      label: "Requisitions waiting for approval",
      count: useCount("/requisitions", { state: "submitted" }, canApproveReqs),
      to: `${base}/requisitions?requisitions.state=submitted`,
    },
    {
      label: "Job posts waiting for review",
      count: useCount("/jobs", { state: "in_review" }, canApproveJobs),
      to: `${base}/jobs?jobs.state=in_review`,
    },
    {
      label: "Jobs closing in the next 7 days",
      count: useCount(
        "/jobs",
        { state: "published", closing_from: today, closing_to: day(today, 7) },
        canJobs,
      ),
      to: `${base}/jobs?jobs.state=published&jobs.closing_from=${today}&jobs.closing_to=${day(today, 7)}`,
    },
    {
      label: "Applications in Applied for more than 7 days",
      count: useCount(
        APPLICATIONS_ENDPOINT,
        { stage: "applied", applied_to: day(today, -8) },
        canApplications,
      ),
      to: `${base}/applicants?applicants.stage=applied&applicants.applied_to=${day(today, -8)}`,
    },
    {
      label: "Candidates who have not answered an interview in the next 3 days",
      count: useCount(
        INTERVIEWS_ENDPOINT,
        { ...scheduled, response: "awaiting", startsAt_from: today, startsAt_to: day(today, 3) },
        canInterviews,
      ),
      to: `${base}/interviews?interviews.response=awaiting&interviews.startsAt_from=${today}&interviews.startsAt_to=${day(today, 3)}`,
    },
    {
      label: "Emails that failed in the last 7 days",
      count: useCount(
        "/outbound-messages",
        { state: "failed", queuedAt_from: day(today, -7), queuedAt_to: today },
        canSendLog,
      ),
      to: `${base}/settings/send-log?send-log.state=failed&send-log.queuedAt_from=${day(today, -7)}`,
    },
  ];
  const attentionRows = attention.filter((a) => (a.count.count ?? 0) > 0);
  const attentionTotal: Count = {
    enabled: attention.some((a) => a.count.enabled),
    loading: attention.some((a) => a.count.loading),
    error: attention.some((a) => a.count.error) && attentionRows.length === 0,
    count: attentionRows.reduce((n, a) => n + (a.count.count ?? 0), 0),
  };

  const upcoming = useListQuery<InterviewRow>(
    INTERVIEWS_ENDPOINT,
    {
      ...scheduled,
      startsAt_from: today,
      startsAt_to: day(today, 7),
      sort: "startsAt",
      pageSize: "25",
    },
    { enabled: canInterviews },
  );
  const now = Date.now();
  const nextTen = (upcoming.data?.results ?? [])
    .filter((r) => new Date(r.startsAt).getTime() >= now - 60 * 60 * 1000)
    .slice(0, 10);

  const health = useHealth(isTechnicalAdmin);
  const failing = failingChecks(health.data);

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Home"
        subtitle={`Today's hiring work at ${company.name.replace(/\.+$/, "")}.`}
      />

      {failing > 0 ? (
        <Alert severity="error" role="status">
          <strong>
            {failing === 1 ? "1 system check is failing." : `${failing} system checks are failing.`}
          </strong>{" "}
          Emails, reminders or offer letters may stop.{" "}
          <Link to="/admin/system-health">Open System health</Link>
        </Alert>
      ) : null}
      <SetupChecklistBanner company={slug} />

      <section
        aria-label="Key numbers"
        className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4"
      >
        {canInterviews ? (
          <KpiCard
            label="Interviews today"
            icon="CalendarDays"
            count={todayCount}
            to={`${base}/interviews?when=today`}
          />
        ) : null}
        {canInterviews ? (
          <KpiCard
            label="Interviews in the next 7 days"
            icon="Calendar"
            count={weekCount}
            to={`${base}/interviews?when=upcoming`}
          />
        ) : null}
        {canApplications ? (
          <KpiCard
            label="Applications this month"
            icon="Users"
            count={monthApps}
            to={`${base}/applicants?applicants.applied_from=${monthStart}&applicants.applied_to=${today}`}
          />
        ) : null}
        {attentionTotal.enabled ? (
          <KpiCard label="Needs attention" icon="Bell" count={attentionTotal} attention />
        ) : null}
      </section>

      {attentionRows.length > 0 ? (
        <SectionCard title="Needs attention" description="Open a row to see the items.">
          <ul className="m-0 flex list-none flex-col divide-y divide-line p-0">
            {attentionRows.map((a) => (
              <li key={a.label}>
                <Link
                  to={a.to}
                  className="flex items-center justify-between gap-3 rounded-ui px-2 py-2 text-ink-1 no-underline hover:bg-primary-50"
                >
                  <span>{a.label}</span>
                  <span className="flex items-center gap-2">
                    <span className="font-semibold">{formatNumber(a.count.count ?? 0)}</span>
                    <Icon name="ChevronRight" size={16} decorative />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </SectionCard>
      ) : null}

      {canInterviews ? (
        <SectionCard title="Upcoming interviews" description="The next 10 in the coming 7 days.">
          {upcoming.isLoading ? (
            <p className="m-0 text-ink-3">Loading interviews…</p>
          ) : upcoming.isError ? (
            <p className="m-0 text-ink-3">The interviews could not be loaded. Try again later.</p>
          ) : nextTen.length === 0 ? (
            <p className="m-0 text-ink-3">
              No interviews in the next 7 days.
              {canApplications ? (
                <>
                  {" "}
                  Schedule one from <Link to={`${base}/applicants`}>Applicants</Link>.
                </>
              ) : null}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <caption className="sr-only">Upcoming interviews</caption>
                <thead>
                  <tr className="border-b border-line text-xs text-ink-3">
                    <th scope="col" className="px-2 py-2 font-semibold">
                      When
                    </th>
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Application no.
                    </th>
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Candidate
                    </th>
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Job
                    </th>
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Round
                    </th>
                    <th scope="col" className="px-2 py-2 font-semibold">
                      Candidate's answer
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {nextTen.map((r) => (
                    <tr key={r.id} className="border-b border-line last:border-b-0">
                      <td className="whitespace-nowrap px-2 py-2">{formatDateTime(r.startsAt)}</td>
                      <td className="px-2 py-2 font-mono text-xs">
                        {canApplications ? (
                          <Link to={`${base}/applicants?open=${r.applicationId}&tab=interviews`}>
                            {r.number}
                          </Link>
                        ) : (
                          r.number
                        )}
                      </td>
                      <td className="px-2 py-2">{r.candidateName}</td>
                      <td className="px-2 py-2">{r.jobTitle}</td>
                      <td className="px-2 py-2">{r.roundName}</td>
                      <td className="px-2 py-2">
                        <StatusBadge kind="answer" value={r.response} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </SectionCard>
      ) : null}
    </div>
  );
}

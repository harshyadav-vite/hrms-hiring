import { Alert, Button, Tab, Tabs } from "@mui/material";
import { Navigate, useParams, useSearchParams } from "react-router";
import { normalizeError } from "@/api/errors";
import { useJob } from "@/api/hooks/jobs";
import { useCompany, usePermission } from "@/shared/auth";
import { LoadingScreen, NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { isLiveState, jobBuildPath } from "../jobPaths";
import { ApplicantsTab } from "./ApplicantsTab";
import { DetailsTab } from "./DetailsTab";
import { JobHeaderButtons, JobSummary } from "./JobHeader";
import { JobInterviewsTab } from "./JobInterviewsTab";
import { OverviewTab } from "./OverviewTab";
import { SAFE_ID, VIEW_LABEL, allowedViews, resolveView, type JobView } from "./views";

/** /c/:company/jobs/:id: one live post for the team (applicants, interviews, details). */
export default function JobPage() {
  const { slug } = useCompany();
  const { id } = useParams();
  // Route ids end up in request paths: anything that is not a plain id is simply not a job.
  if (!id || !SAFE_ID.test(id)) return <NotFoundPage />;
  return <JobPageBody key={id} company={slug} jobId={id} />;
}

function JobPageBody({ company, jobId }: { company: string; jobId: string }) {
  const query = useJob(company, jobId);
  const [params, setParams] = useSearchParams();
  const canViewJobs = usePermission("jobs.view");
  const canReadApplications = usePermission("applications.read");
  const canViewInterviews = usePermission("interviews.view");

  if (query.isPending) return <LoadingScreen label="Loading the job…" />;
  if (query.isError || !query.data) {
    const error = normalizeError(query.error);
    // A post of another company, outside the user's scope or without a seat looks the same as a
    // post that does not exist: 403 and 404 both show "not found".
    if (error.status === 404 || error.status === 403) return <NotFoundPage />;
    return (
      <Alert
        severity="error"
        role="alert"
        action={
          <Button color="inherit" size="small" onClick={() => void query.refetch()}>
            Try again
          </Button>
        }
      >
        {error.detail || "Could not load the job."}
      </Alert>
    );
  }

  const job = query.data;
  // Drafts, posts in review and approved posts open the builder (decision of 15-12-2026).
  // The server's verdict decides, not a company-wide key: `panelOnly` is true only for someone
  // who sees the post through a panel seat alone (a department-scoped user is routed like the server scopes them).
  if (!isLiveState(job.state) && !job.panelOnly) {
    return <Navigate to={jobBuildPath(company, job.id)} replace />;
  }

  const views = allowedViews({
    panelOnly: job.panelOnly,
    canReadApplications,
    canViewInterviews,
  });
  const view = resolveView(params.get("view"), views);
  // Grid filters, the drawer and the stage tab belong to the view they were set in: start clean.
  const goTo = (next: JobView) => setParams(new URLSearchParams({ view: next }));

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title={job.title}
        subtitle={`${job.department.name}${job.requisition?.number ? ` · ${job.requisition.number}` : ""}`}
        breadcrumbs={
          job.panelOnly
            ? [
                ...(canViewInterviews
                  ? [{ label: "Interviews", to: `/c/${company}/interviews` }]
                  : []),
                { label: job.title },
              ]
            : [{ label: "Jobs", to: `/c/${company}/jobs` }, { label: job.title }]
        }
        actions={<JobHeaderButtons company={company} job={job} canEdit={canViewJobs} />}
      />
      <JobSummary company={company} job={job} />
      <Tabs
        value={view}
        onChange={(_e, value: JobView) => goTo(value)}
        variant="scrollable"
        scrollButtons="auto"
        aria-label="Job sections"
      >
        {views.map((v) => (
          <Tab
            key={v}
            value={v}
            id={`job-tab-${v}`}
            label={VIEW_LABEL[v]}
            {...(v === view ? { "aria-controls": `job-panel-${v}` } : {})}
          />
        ))}
      </Tabs>
      <div
        role="tabpanel"
        id={`job-panel-${view}`}
        aria-labelledby={`job-tab-${view}`}
        className="mt-3 flex min-h-0 flex-1 flex-col"
      >
        {view === "overview" ? <OverviewTab company={company} job={job} /> : null}
        {view === "applicants" ? <ApplicantsTab company={company} job={job} /> : null}
        {view === "interviews" ? <JobInterviewsTab company={company} job={job} /> : null}
        {view === "details" ? <DetailsTab company={company} job={job} /> : null}
      </div>
    </div>
  );
}

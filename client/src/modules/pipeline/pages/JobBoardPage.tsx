import { useParams } from "react-router";
import type { ApplicantAction } from "@/app/registry-types";
import { useBoard } from "@/api/hooks/applications";
import { useCompany } from "@/shared/auth";
import { PageHeader } from "@/shared/components/PageHeader";
import { Board } from "../kanban/Board";
import { registeredActions } from "../registry";

/** `/jobs/:id/board`: the kanban of one job's applicants (H02). */
export default function JobBoardPage({
  actions = registeredActions,
}: { actions?: ApplicantAction[] } = {}) {
  const { slug: company } = useCompany();
  const { id } = useParams();
  const query = useBoard(company, id);
  const title = query.data ? `${query.data.job.title}: pipeline` : "Pipeline";
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title={title}
        subtitle="Drag a card between Applied, Screening and Shortlisted, or use the card menu. Later stages move through their own steps."
        breadcrumbs={[
          { label: "Jobs", to: `/c/${company}/jobs` },
          { label: query.data?.job.title ?? "Job" },
          { label: "Pipeline" },
        ]}
      />
      {query.isLoading ? <p className="text-sm text-ink-3">Loading the pipeline…</p> : null}
      {query.isError ? (
        <p role="alert">This job's pipeline is not available. It may be outside your access.</p>
      ) : null}
      {query.data && id ? (
        <Board company={company} jobId={id} board={query.data} actions={actions} />
      ) : null}
    </div>
  );
}

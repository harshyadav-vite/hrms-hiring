import { Navigate, useParams } from "react-router";
import { useCompany } from "@/shared/auth";
import { NotFoundPage } from "@/shared/components/feedback";
import { SAFE_ID } from "../../jobs/job-page/views";

/**
 * `/jobs/:id/board` now lives on the job page. Old links and bookmarks land on the Applicants view
 * with the Board layout; a viewer without applications.read (a panel member) gets the job page's own
 * default view, because the page ignores a layout it may not use.
 */
export default function JobBoardRedirect() {
  const { slug } = useCompany();
  const { id } = useParams();
  if (!id || !SAFE_ID.test(id)) return <NotFoundPage />;
  return <Navigate to={`/c/${slug}/jobs/${id}?view=applicants&layout=board`} replace />;
}

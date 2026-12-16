import { Navigate, useParams } from "react-router";
import { useCompany } from "@/shared/auth";
import { NotFoundPage } from "@/shared/components/feedback";

/**
 * `/jobs/:id/board` now lives on the job page. Old links and bookmarks land on the Applicants view
 * with the Board layout; a viewer without applications.read (a panel member) gets the job page's own
 * default view, because the page ignores a layout it may not use.
 */
export default function JobBoardRedirect() {
  const { slug } = useCompany();
  const { id } = useParams();
  if (!id || !/^[A-Za-z0-9_-]{1,64}$/.test(id)) return <NotFoundPage />;
  return <Navigate to={`/c/${slug}/jobs/${id}?view=applicants&layout=board`} replace />;
}

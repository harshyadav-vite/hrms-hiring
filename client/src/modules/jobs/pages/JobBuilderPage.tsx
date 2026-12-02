import { useParams } from "react-router";
import { NotFoundPage } from "@/shared/components/feedback";
import { useCompany } from "@/shared/auth";
import { JobBuilder } from "../builder/JobBuilder";

/** /c/:company/jobs/:id/build */
export default function JobBuilderPage() {
  const { slug } = useCompany();
  const { id } = useParams();
  if (!id) return <NotFoundPage />;
  return <JobBuilder company={slug} jobId={id} />;
}

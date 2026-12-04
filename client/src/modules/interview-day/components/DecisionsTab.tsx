import { Link } from "react-router";
import { useApplicationPacket } from "@/api/hooks/interviews";
import { DecisionHistory } from "./DecisionHistory";

/** The applicant drawer tab: the panel's decision history, newest first. */
export function DecisionsTab({
  company,
  applicationId,
}: {
  company: string;
  applicationId: string;
}) {
  const q = useApplicationPacket(company, applicationId);
  if (q.isLoading) return <p className="m-0 p-3 text-sm text-ink-3">Loading decisions…</p>;
  if (q.isError || !q.data) {
    return (
      <p role="alert" className="m-0 p-3 text-sm text-danger">
        The decisions could not be loaded.
      </p>
    );
  }
  const interviewId = q.data.interview?.id;
  return (
    <div className="flex flex-col gap-3 p-3">
      <DecisionHistory decisions={q.data.decisions} scoreMax={q.data.scoreMax} />
      {interviewId ? (
        <Link
          to={`/c/${company}/interviews/${interviewId}/packet`}
          className="text-sm text-brand-text"
        >
          Open the interview packet
        </Link>
      ) : null}
    </div>
  );
}

import { useApplicationInterviews } from "@/api/hooks/interviews";
import { formatDateTime } from "@/shared/utils/format";
import { InterviewOpenLinks } from "./InterviewDayLinks";
import { InterviewRowActions, ResponseChip, StateChip } from "./InterviewRowActions";

const MODE = { in_person: "In person", virtual: "Virtual" } as const;

/** The applicant drawer tab: every interview of this application and where each answer stands. */
export function InterviewsTab({
  company,
  applicationId,
}: {
  company: string;
  applicationId: string;
}) {
  const q = useApplicationInterviews(company, applicationId);
  if (q.isLoading) return <p className="m-0 p-3 text-sm text-ink-3">Loading interviews…</p>;
  if (q.isError) {
    return (
      <p role="alert" className="m-0 p-3 text-sm text-danger">
        The interviews could not be loaded. Try again in a moment.
      </p>
    );
  }
  const rows = q.data ?? [];
  if (rows.length === 0) {
    return <p className="m-0 p-3 text-sm text-ink-3">No interview has been scheduled yet.</p>;
  }
  return (
    <ul className="m-0 flex list-none flex-col gap-3 p-3">
      {rows.map((r) => (
        <li key={r.id} className="rounded border border-line p-3">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="m-0 text-sm font-semibold">{r.roundName}</h3>
            <StateChip state={r.state} />
            <ResponseChip row={r} />
          </div>
          <dl className="m-0 mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-ink-3">When</dt>
            <dd className="m-0">
              {r.state === "postponed"
                ? "Postponed, new date to follow"
                : `${formatDateTime(r.startsAt)} (${r.durationMinutes} min)`}
            </dd>
            <dt className="text-ink-3">{r.mode === "in_person" ? "Venue" : "Link"}</dt>
            <dd className="m-0 break-all">
              {MODE[r.mode]}: {(r.mode === "in_person" ? r.venue : r.meetingUrl) || "—"}
            </dd>
            {r.invitedAt ? (
              <>
                <dt className="text-ink-3">Invited</dt>
                <dd className="m-0">{formatDateTime(r.invitedAt)}</dd>
              </>
            ) : null}
            {r.respondedAt && r.response !== "awaiting" ? (
              <>
                <dt className="text-ink-3">Answered</dt>
                <dd className="m-0">
                  {formatDateTime(r.respondedAt)}
                  {r.responseSource === "staff" ? " (by phone, entered by staff)" : ""}
                  {r.responseReason ? ` — ${r.responseReason}` : ""}
                </dd>
              </>
            ) : null}
          </dl>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <InterviewOpenLinks company={company} interview={r} />
            <InterviewRowActions company={company} interview={r} />
          </div>
        </li>
      ))}
    </ul>
  );
}

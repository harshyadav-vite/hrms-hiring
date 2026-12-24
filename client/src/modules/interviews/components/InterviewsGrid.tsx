import { useMemo } from "react";
import { useNavigate } from "react-router";
import { INTERVIEWS_ENDPOINT, type InterviewRow } from "@/api/hooks/interviews";
import { useCompany } from "@/shared/auth";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { formatDate, formatDateTime, formatTime } from "@/shared/utils/format";
import { AttendanceCell, DecisionChip, InterviewOpenLinks } from "./InterviewDayLinks";
import { InterviewRowActions, ResponseChip, StateChip } from "./InterviewRowActions";

const MODE_LABEL = { in_person: "In person", virtual: "Virtual" } as const;

function where(r: InterviewRow): string {
  return (r.mode === "in_person" ? r.venue : r.meetingUrl) || "—";
}

export interface InterviewsGridProps {
  /** Names the grid: its URL state is `<id>.state=...`, its saved columns `dt:<id>`. */
  id?: string;
  /**
   * Query parameters the user cannot change (the job page pins `jobId`). Merged last by the table,
   * so a URL such as `?job-interviews.jobId=other` cannot widen the list; the export is scoped too.
   */
  fixedParams?: Record<string, string>;
  /** Columns to leave out (the job page drops Job: it is the same on every row). */
  hideColumns?: readonly string[];
  /**
   * What a row click does. Default: the company-wide Applicants page with this applicant open on its
   * Interviews tab. The job page opens its own drawer instead and stays on the job.
   */
  onRowOpen?(row: InterviewRow): void;
}

/**
 * The interview grid with the candidate's answer (Awaiting / Confirmed / Declined) kept live by the
 * grid's refetch. A declined, still-scheduled row is red and needs a call or a reschedule. Used by
 * the Interviews page and by the Interviews tab of the job page. Panel members see only the jobs
 * they sit on (the server scopes the rows).
 */
export function InterviewsGrid({
  id = "interviews",
  fixedParams,
  hideColumns,
  onRowOpen,
}: InterviewsGridProps = {}) {
  const { slug: company } = useCompany();
  const navigate = useNavigate();

  const allColumns = useMemo<ColumnDef<InterviewRow>[]>(
    () => [
      {
        key: "startsAt",
        header: "When",
        sortable: true,
        width: 170,
        filter: { type: "dateRange" },
        render: (r) => (
          <span className="whitespace-nowrap">
            {r.state === "postponed" ? "Postponed" : formatDateTime(r.startsAt)}
          </span>
        ),
      },
      {
        key: "number",
        header: "Application no.",
        sortable: true,
        searchable: true,
        width: 170,
        render: (r) => <span className="font-mono text-xs">{r.number}</span>,
      },
      {
        key: "candidateName",
        header: "Candidate",
        sortable: true,
        searchable: true,
        render: (r) => <span className="font-medium">{r.candidateName}</span>,
      },
      {
        key: "jobId",
        header: "Job",
        filter: { type: "relation", endpoint: "/applications/job-options", labelKey: "title" },
        render: (r) => r.jobTitle,
      },
      {
        key: "roundNo",
        header: "Round",
        sortable: true,
        width: 130,
        render: (r) => r.roundName,
      },
      {
        key: "mode",
        header: "Mode",
        width: 110,
        filter: {
          type: "enum",
          options: [
            { value: "in_person", label: "In person" },
            { value: "virtual", label: "Virtual" },
          ],
        },
        render: (r) => MODE_LABEL[r.mode],
      },
      {
        key: "where",
        header: "Venue or link",
        hiddenByDefault: true,
        render: (r) => <span className="break-all">{where(r)}</span>,
      },
      {
        key: "state",
        header: "State",
        sortable: true,
        width: 120,
        filter: {
          type: "enum",
          options: [
            { value: "scheduled", label: "Scheduled" },
            { value: "postponed", label: "Postponed" },
            { value: "cancelled", label: "Cancelled" },
            { value: "completed", label: "Completed" },
          ],
        },
        render: (r) => <StateChip state={r.state} />,
      },
      {
        key: "response",
        header: "Candidate's answer",
        sortable: true,
        width: 160,
        filter: {
          type: "enum",
          options: [
            { value: "awaiting", label: "Awaiting" },
            { value: "confirmed", label: "Confirmed" },
            { value: "declined", label: "Declined" },
          ],
        },
        render: (r) => (
          <span className="flex flex-col gap-0.5">
            <ResponseChip row={r} />
            {r.response === "declined" && r.responseReason ? (
              <span className="text-xs text-ink-2">{r.responseReason}</span>
            ) : null}
            {r.respondedAt && r.response !== "awaiting" ? (
              <span className="text-xs text-ink-3">
                {r.responseSource === "staff" ? "By phone, " : ""}
                {formatDate(r.respondedAt)} {formatTime(r.respondedAt)}
              </span>
            ) : null}
          </span>
        ),
      },
      {
        key: "attendance",
        header: "Attendance",
        width: 190,
        filter: {
          type: "enum",
          options: [
            { value: "present", label: "Present" },
            { value: "absent", label: "Absent" },
          ],
        },
        render: (r) => <AttendanceCell company={company} interview={r} />,
      },
      {
        key: "decision",
        header: "Decision",
        width: 130,
        render: (r) => <DecisionChip decision={r.decision} />,
      },
      {
        key: "invitedAt",
        header: "Invited",
        hiddenByDefault: true,
        render: (r) => (r.invitedAt ? formatDateTime(r.invitedAt) : "—"),
      },
      {
        key: "open",
        header: "Open",
        exportable: false,
        render: (r) => <InterviewOpenLinks company={company} interview={r} />,
      },
      {
        key: "actions",
        header: "Actions",
        exportable: false,
        render: (r) => <InterviewRowActions company={company} interview={r} />,
      },
    ],
    [company],
  );
  const columns = useMemo(
    () => allColumns.filter((c) => !hideColumns?.includes(c.key)),
    [allColumns, hideColumns],
  );

  return (
    <DataTable<InterviewRow>
      id={id}
      endpoint={INTERVIEWS_ENDPOINT}
      {...(fixedParams ? { fixedParams } : {})}
      columns={columns}
      getRowId={(r) => r.id}
      getRowLabel={(r) => `Interview of ${r.candidateName}`}
      label="Interviews"
      searchPlaceholder="Search by number, name or venue"
      defaultSort="startsAt"
      rowTone={(r) => (r.flagged ? "danger" : undefined)}
      onRowOpen={
        onRowOpen ??
        ((r) => void navigate(`/c/${company}/applicants?open=${r.applicationId}&tab=interviews`))
      }
      emptyMessage={{
        noData: "No interviews scheduled yet",
        noMatch: "No interviews match your filters",
      }}
    />
  );
}

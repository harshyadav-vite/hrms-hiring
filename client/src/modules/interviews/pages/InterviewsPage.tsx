import { useMemo } from "react";
import { useNavigate } from "react-router";
import { INTERVIEWS_ENDPOINT, type InterviewRow } from "@/api/hooks/interviews";
import { useCompany } from "@/shared/auth";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate, formatDateTime, formatTime } from "@/shared/utils/format";
import { InterviewRowActions, ResponseChip, StateChip } from "../components/InterviewRowActions";

const MODE_LABEL = { in_person: "In person", virtual: "Virtual" } as const;

function where(r: InterviewRow): string {
  return (r.mode === "in_person" ? r.venue : r.meetingUrl) || "—";
}

/**
 * Every interview the user may see, with the candidate's answer (Awaiting / Confirmed / Declined)
 * kept live by the grid's refetch. A declined, still-scheduled row is red and needs a call or a
 * reschedule. Panel members see only the jobs they sit on (the server scopes the rows).
 */
export default function InterviewsPage() {
  const { slug: company } = useCompany();
  const navigate = useNavigate();

  const columns = useMemo<ColumnDef<InterviewRow>[]>(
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
        key: "invitedAt",
        header: "Invited",
        hiddenByDefault: true,
        render: (r) => (r.invitedAt ? formatDateTime(r.invitedAt) : "—"),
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

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Interviews"
        subtitle="Scheduled interviews and whether each candidate has confirmed. Declined rows are red."
      />
      <div className="min-h-0 flex-1">
        <DataTable<InterviewRow>
          id="interviews"
          endpoint={INTERVIEWS_ENDPOINT}
          columns={columns}
          getRowId={(r) => r.id}
          getRowLabel={(r) => `Interview of ${r.candidateName}`}
          label="Interviews"
          searchPlaceholder="Search by number, name or venue"
          defaultSort="startsAt"
          rowTone={(r) => (r.flagged ? "danger" : undefined)}
          onRowOpen={(r) =>
            void navigate(`/c/${company}/applicants?open=${r.applicationId}&tab=interviews`)
          }
          emptyMessage={{
            noData: "No interviews scheduled yet",
            noMatch: "No interviews match your filters",
          }}
        />
      </div>
    </div>
  );
}

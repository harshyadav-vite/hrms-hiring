import { Button } from "@mui/material";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useResolveFailedJob,
  useRetryFailedJob,
  type FailedJobRow,
  type JobRunRow,
} from "@/api/hooks/ops";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { formatDateTime } from "@/shared/utils/format";
import { StatusChip } from "../components";
import { formatAge } from "../format";
import { jobLabel } from "../labels";
import { sentenceCase } from "@/shared/status";

function countsText(counts: Record<string, unknown>): string {
  const entries = Object.entries(counts);
  if (entries.length === 0) return "—";
  return entries
    .map(([k, v]) => `${sentenceCase(k)}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(", ");
}

const runColumns: ColumnDef<JobRunRow>[] = [
  {
    key: "name",
    header: "Job",
    sortable: true,
    searchable: true,
    filter: { type: "text" },
    render: (r) => <span title={r.name}>{jobLabel(r.name)}</span>,
  },
  {
    key: "state",
    header: "Result",
    sortable: true,
    filter: {
      type: "enum",
      options: [
        { value: "ok", label: "OK" },
        { value: "failed", label: "Failed" },
        { value: "running", label: "Running" },
      ],
    },
    render: (r) => <StatusChip status={r.state} />,
  },
  {
    key: "started",
    header: "Started",
    sortable: true,
    filter: { type: "dateRange" },
    render: (r) => formatDateTime(r.startedAt),
  },
  {
    key: "duration",
    header: "Took",
    align: "right",
    exportable: false,
    render: (r) => (r.durationSeconds != null ? formatAge(r.durationSeconds) : "—"),
  },
  { key: "counts", header: "Details", exportable: false, render: (r) => countsText(r.counts) },
  { key: "error", header: "Error", searchable: true, exportable: false, render: (r) => r.error || "—" },
];

const failedStatusOptions = [
  { value: "open", label: "Open" },
  { value: "retried", label: "Retried" },
  { value: "resolved", label: "Resolved" },
];

function FailedJobActions({ job }: { job: FailedJobRow }) {
  const retry = useRetryFailedJob();
  const resolve = useResolveFailedJob();
  const confirm = useConfirm();
  const name = jobLabel(job.taskName);
  const done = job.status === "resolved";
  const pending = job.status === "retry_pending";

  const onRetry = async () => {
    const ok = await confirm({
      title: "Retry this job?",
      body: `"${name}" will run again with the same details.`,
      confirmLabel: "Retry",
    });
    if (!ok) return;
    retry.mutate(job.id, {
      onSuccess: () => toast.success("Job queued again"),
      onError: (e) => toastApiError(e, "Could not retry the job"),
    });
  };

  const onResolve = async () => {
    const result = await confirm({
      title: "Mark as resolved?",
      body: `"${name}" will leave the open list. Say what you did about it.`,
      confirmLabel: "Mark resolved",
      reason: { label: "What was done", required: true, minLength: 5 },
    });
    if (!result || !result.reason) return;
    resolve.mutate(
      { id: job.id, reason: result.reason },
      {
        onSuccess: () => toast.success("Marked as resolved"),
        onError: (e) => toastApiError(e, "Could not mark the job as resolved"),
      },
    );
  };

  return (
    <span className="inline-flex gap-1">
      <Button
        size="small"
        variant="outlined"
        disabled={done || pending || retry.isPending}
        aria-label={`Retry ${name}`}
        onClick={() => void onRetry()}
      >
        Retry
      </Button>
      <Button
        size="small"
        variant="outlined"
        disabled={done || resolve.isPending}
        aria-label={`Mark ${name} resolved`}
        onClick={() => void onResolve()}
      >
        Mark resolved
      </Button>
    </span>
  );
}

const failedColumns: ColumnDef<FailedJobRow>[] = [
  {
    key: "task",
    header: "Job",
    sortable: true,
    searchable: true,
    filter: { type: "text" },
    render: (r) => <span title={r.taskName}>{jobLabel(r.taskName)}</span>,
  },
  {
    key: "status",
    header: "Status",
    filter: { type: "enum", options: failedStatusOptions },
    render: (r) => <StatusChip status={r.status} />,
  },
  {
    key: "failed",
    header: "Failed at",
    sortable: true,
    filter: { type: "dateRange" },
    render: (r) => formatDateTime(r.failedAt),
  },
  { key: "retried", header: "Retried at", sortable: true, render: (r) => formatDateTime(r.retriedAt) },
  { key: "error", header: "Error", searchable: true, exportable: false, render: (r) => r.error },
  {
    key: "actions",
    header: "Actions",
    exportable: false,
    render: (r) => <FailedJobActions job={r} />,
  },
];

export default function JobsRunsPage() {
  return (
    <div>
      <PageHeader
        title="Background jobs"
        subtitle="Every background job run, and the jobs that failed after their retries."
      />
      <section aria-labelledby="failed-jobs-title" className="mb-6">
        <h2 id="failed-jobs-title" className="mb-2 mt-0 text-h3 font-semibold text-ink-1">
          Failed jobs
        </h2>
        <DataTable<FailedJobRow>
          id="failedjobs"
          endpoint="/admin/failed-jobs"
          scope="global"
          columns={failedColumns}
          getRowId={(r) => r.id}
          searchPlaceholder="Search by job or error"
          defaultSort="-failed"
          label="Failed jobs"
          emptyMessage={{
            noData: "No job has failed after its retries",
            noMatch: "No failed jobs match your filters",
          }}
        />
      </section>
      <section aria-labelledby="job-runs-title">
        <h2 id="job-runs-title" className="mb-2 mt-0 text-h3 font-semibold text-ink-1">
          All runs
        </h2>
        <DataTable<JobRunRow>
          id="jobruns"
          endpoint="/admin/job-runs"
          scope="global"
          columns={runColumns}
          getRowId={(r) => r.id}
          searchPlaceholder="Search by job or error"
          defaultSort="-started"
          label="Background jobs"
          emptyMessage={{ noData: "No job has run yet", noMatch: "No runs match your filters" }}
        />
      </section>
    </div>
  );
}

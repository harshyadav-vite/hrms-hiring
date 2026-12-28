import { Button } from "@mui/material";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { bulkJobs, useCloneJob, type JobRow } from "@/api/hooks/jobs";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { selectionBody } from "@/shared/components/bulk/types";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, IconAction } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { EMPTY, formatDate, formatNumber } from "@/shared/utils/format";
import { NewJobDialog } from "../components/NewJobDialog";
import { copyJobLink } from "../components/copyJobLink";
import { JobStateChip, STATE_OPTIONS } from "../components/StateChip";
import { jobBuildPath, jobHomePath } from "../jobPaths";

const CLOSABLE = ["published", "paused"];

/** The job grid: every post in the user's scope, with new, copy link (published posts), clone and
 * bulk close / pause. */
export default function JobsPage() {
  const company = useCurrentCompany();
  const slug = company?.slug ?? "";
  const navigate = useNavigate();
  const confirm = useConfirm();
  const canCreate = usePermission("jobs.create");
  const canPublish = usePermission("jobs.publish");
  const clone = useCloneJob(slug);
  const [creating, setCreating] = useState(false);

  const openBuilder = (id: string) => navigate(jobBuildPath(slug, id));

  const cloneRow = async (row: JobRow) => {
    const ok = await confirm({
      title: `Clone "${row.title}"?`,
      body: "A draft copy is created with the same details, panel and scoring. Dates and the requisition are not copied.",
      confirmLabel: "Create copy",
    });
    if (!ok) return;
    try {
      const copy = await clone.mutateAsync({ id: row.id });
      toast.success(`Created a draft copy of ${row.title}`);
      openBuilder(copy.id);
    } catch (e) {
      toastApiError(e, "Could not clone this post");
    }
  };

  const columns = useMemo<ColumnDef<JobRow>[]>(
    () => [
      { key: "title", header: "Title", sortable: true, searchable: true, render: (r) => r.title },
      {
        key: "state",
        header: "Status",
        sortable: true,
        width: 120,
        filter: { type: "enum", options: STATE_OPTIONS },
        render: (r) => <JobStateChip value={r.state} />,
      },
      {
        key: "department",
        header: "Department",
        sortable: true,
        searchable: true,
        filter: { type: "relation", endpoint: "/masters/departments" },
        render: (r) => r.departmentName,
      },
      {
        key: "location",
        header: "Locations",
        filter: { type: "relation", endpoint: "/masters/locations" },
        render: (r) => (r.locations.length > 0 ? r.locations.join(", ") : EMPTY),
      },
      {
        key: "openings",
        header: "Openings",
        sortable: true,
        align: "right",
        width: 100,
        filter: { type: "numberRange" },
        render: (r) => formatNumber(r.openings),
      },
      {
        key: "hiredCount",
        header: "Hired",
        sortable: true,
        align: "right",
        width: 80,
        render: (r) => formatNumber(r.hiredCount),
      },
      {
        key: "hiringManager",
        header: "Hiring manager",
        render: (r) => r.hiringManagerName ?? EMPTY,
      },
      {
        key: "closing",
        header: "Closing date",
        sortable: true,
        width: 130,
        filter: { type: "dateRange" },
        render: (r) => (r.closingDate ? formatDate(r.closingDate) : EMPTY),
      },
      {
        key: "applicationsCount",
        header: "Applications",
        sortable: true,
        align: "right",
        width: 120,
        render: (r) => formatNumber(r.applicationsCount),
      },
      {
        key: "updatedAt",
        header: "Last updated",
        sortable: true,
        hiddenByDefault: true,
        width: 160,
        render: (r) => formatDate(r.updatedAt),
      },
      {
        key: "actions",
        header: "Actions",
        exportable: false,
        width: canCreate ? 100 : 80,
        align: "center" as const,
        render: (r: JobRow) => (
          <span className="inline-flex items-center">
            {r.state === "published" ? (
              <IconAction
                icon="Link"
                label={`Copy the public link of ${r.title}`}
                onClick={() => void copyJobLink(r.publicUrl)}
              />
            ) : null}
            {canCreate ? (
              <IconAction icon="Copy" label={`Clone ${r.title}`} onClick={() => void cloneRow(r)} />
            ) : null}
          </span>
        ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps -- cloneRow only reads stable hooks
    [canCreate],
  );

  const bulkActions: BulkAction<JobRow>[] = canPublish
    ? [
        {
          id: "pause",
          label: "Pause",
          permission: "jobs.publish",
          confirm: (n) => `Pause ${n} job post${n === 1 ? "" : "s"}? They leave the careers page.`,
          disabledReason: (rows) =>
            rows.length > 0 && rows.every((r) => r.state !== "published")
              ? "Only published posts can be paused"
              : null,
          run: (sel, opts) => bulkJobs(slug, "pause", selectionBody(sel), opts?.idempotencyKey),
        },
        {
          id: "close",
          label: "Close",
          permission: "jobs.publish",
          tone: "danger",
          confirm: (n) =>
            `Close ${n} job post${n === 1 ? "" : "s"}? They stop accepting applications.`,
          disabledReason: (rows) =>
            rows.length > 0 && rows.every((r) => !CLOSABLE.includes(r.state))
              ? "Only published or paused posts can be closed"
              : null,
          run: (sel, opts) => bulkJobs(slug, "close", selectionBody(sel), opts?.idempotencyKey),
        },
      ]
    : [];

  return (
    <>
      <PageHeader
        title="Jobs"
        subtitle="Job posts from draft to published. Open a live post to see its applicants, or a draft to build it."
        actions={
          canCreate ? (
            <Button
              variant="contained"
              startIcon={<Icon name="Plus" size={15} decorative />}
              onClick={() => setCreating(true)}
            >
              New job
            </Button>
          ) : null
        }
      />
      <DataTable<JobRow>
        id="jobs"
        endpoint="/jobs"
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search by title or department"
        defaultSort="-updatedAt"
        emptyMessage={{
          noData: "No job posts yet.",
          noMatch: "No job posts match your filters",
          ...(canCreate
            ? {
                hint: "Create one from an approved requisition.",
                action: { label: "New job", onClick: () => setCreating(true) },
              }
            : { hint: "Job posts in this company will appear here." }),
        }}
        onRowOpen={(r) => navigate(jobHomePath(slug, r))}
        exportScreen="Jobs"
        selectable={bulkActions.length > 0}
        getRowLabel={(r) => `Select job post ${r.title}`}
        bulkActions={bulkActions}
      />
      <NewJobDialog
        company={slug}
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(id) => {
          setCreating(false);
          toast.success("Draft created");
          openBuilder(id);
        }}
      />
    </>
  );
}

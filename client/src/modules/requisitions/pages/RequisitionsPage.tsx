import { Button } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import {
  bulkApproveRequisitions,
  REQUISITIONS_ENDPOINT,
  requisitionKeys,
  type Requisition,
} from "@/api/hooks/requisitions";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { selectionBody } from "@/shared/components/bulk/types";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, NotFoundPage } from "@/shared/components/feedback";
import { ImportButton, TemplateDownloadLink } from "@/shared/components/import";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate, formatDateTime, formatINR, formatNumber } from "@/shared/utils/format";
import { REASON_LABEL, STATE_OPTIONS, StateChip } from "../chips";
import { RequisitionFormDialog } from "../components/RequisitionFormDialog";
import { ReturnBulkDialog } from "../components/ReturnBulkDialog";

function budgetText(r: Requisition): string {
  if (r.budgetMin === null && r.budgetMax === null) return "—";
  if (r.budgetMin === null || r.budgetMax === null) return formatINR(r.budgetMax ?? r.budgetMin);
  return `${formatINR(r.budgetMin)} – ${formatINR(r.budgetMax)}`;
}

const columns: ColumnDef<Requisition>[] = [
  {
    key: "number",
    header: "Number",
    sortable: true,
    searchable: true,
    width: 190,
    render: (r) =>
      r.number ? (
        <span className="font-mono">{r.number}</span>
      ) : (
        <span className="text-ink-3">Not numbered yet</span>
      ),
  },
  {
    key: "roleTitle",
    header: "Role",
    sortable: true,
    searchable: true,
    render: (r) => r.roleTitle,
  },
  {
    key: "department",
    header: "Department",
    sortable: true,
    filter: { type: "relation", endpoint: "/masters/departments", labelKey: "name" },
    render: (r) => r.departmentName,
  },
  {
    key: "openings",
    header: "Openings",
    sortable: true,
    align: "right",
    width: 100,
    render: (r) => formatNumber(r.openings),
  },
  {
    key: "budgetMax",
    header: "Budget (per year)",
    sortable: true,
    align: "right",
    width: 220,
    render: budgetText,
  },
  {
    key: "targetJoining",
    header: "Target joining",
    sortable: true,
    width: 130,
    filter: { type: "dateRange" },
    render: (r) => formatDate(r.targetJoining),
  },
  {
    key: "state",
    header: "Status",
    sortable: true,
    width: 120,
    filter: { type: "enum", options: STATE_OPTIONS },
    render: (r) => (
      <span className="inline-flex items-center gap-1">
        <StateChip value={r.state} />
        {r.locked ? <Icon name="Lock" size={13} label="Locked" /> : null}
      </span>
    ),
  },
  {
    key: "reason",
    header: "Reason",
    width: 120,
    hiddenByDefault: true,
    filter: {
      type: "enum",
      options: [
        { value: "new_role", label: "New role" },
        { value: "replacement", label: "Replacement" },
      ],
    },
    render: (r) => REASON_LABEL[r.reason] ?? r.reason,
  },
  { key: "raisedBy", header: "Raised by", sortable: true, render: (r) => r.raisedByName },
  {
    key: "createdAt",
    header: "Created",
    sortable: true,
    width: 170,
    filter: { type: "dateRange" },
    render: (r) => formatDateTime(r.createdAt),
  },
];

/** Route `requisitions`: the grid of requisitions the user may see, with raise, import and bulk decide. */
export default function RequisitionsPage() {
  const company = useCurrentCompany()?.slug;
  const navigate = useNavigate();
  const canCreate = usePermission("requisitions.create");
  const canApprove = usePermission("requisitions.approve");
  const [creating, setCreating] = useState(false);
  const qc = useQueryClient();
  const refresh = useCallback(
    () => void qc.invalidateQueries({ queryKey: requisitionKeys.all(company ?? "") }),
    [qc, company],
  );

  const bulkActions = useMemo<BulkAction<Requisition>[]>(() => {
    if (!canApprove || !company) return [];
    const onlySubmitted = (verb: string) => (rows: Requisition[]) =>
      rows.length > 0 && rows.every((r) => r.state !== "submitted")
        ? `Only submitted requisitions can be ${verb}`
        : null;
    return [
      {
        id: "approve",
        label: "Approve",
        permission: "requisitions.approve",
        confirm: (n) =>
          `Approve ${n} ${n === 1 ? "requisition" : "requisitions"}? Approved requisitions are locked.`,
        disabledReason: onlySubmitted("approved"),
        run: (sel, opts) =>
          bulkApproveRequisitions(company, selectionBody(sel), opts?.idempotencyKey),
      },
      {
        id: "return",
        label: "Return…",
        permission: "requisitions.approve",
        confirm: (n) => `Return ${n} ${n === 1 ? "requisition" : "requisitions"}?`,
        disabledReason: onlySubmitted("returned"),
        Dialog: (props) => <ReturnBulkDialog company={company} {...props} />,
      },
    ];
  }, [canApprove, company]);

  if (!company) return <NotFoundPage />;
  return (
    <>
      <PageHeader
        title="Requisitions"
        subtitle="Raise a requisition for a role; the HR admin approves it or returns it with a comment."
        actions={
          canCreate ? (
            <div className="flex flex-wrap items-center gap-2">
              <TemplateDownloadLink entity="requisitions" />
              <ImportButton
                entity="requisitions"
                title="Import requisitions"
                onCommitted={refresh}
              />
              <Button
                variant="contained"
                startIcon={<Icon name="Plus" size={15} decorative />}
                onClick={() => setCreating(true)}
              >
                New requisition
              </Button>
            </div>
          ) : undefined
        }
      />
      <DataTable<Requisition>
        id="requisitions"
        label="Requisitions"
        endpoint={REQUISITIONS_ENDPOINT}
        columns={columns}
        getRowId={(r) => r.id}
        getRowLabel={(r) => `Select requisition ${r.number ?? r.roleTitle}`}
        searchPlaceholder="Search by number or role"
        defaultSort="-createdAt"
        density="compact"
        exportScreen="Requisitions"
        selectable={canApprove}
        bulkActions={bulkActions}
        onRowOpen={(r) => void navigate(`/c/${company}/requisitions/${r.id}`)}
        emptyMessage={{
          noData: `No requisitions yet${canCreate ? " — raise one to start hiring" : ""}`,
          noMatch: "No requisitions match your filters",
        }}
      />
      {canCreate ? (
        <RequisitionFormDialog
          company={company}
          open={creating}
          onClose={() => setCreating(false)}
          onSaved={(saved) => void navigate(`/c/${company}/requisitions/${saved.id}`)}
        />
      ) : null}
    </>
  );
}

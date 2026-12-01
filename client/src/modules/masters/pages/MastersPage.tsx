import { Button, Tab, Tabs } from "@mui/material";
import { useCallback, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import {
  bulkActivateMasters,
  masterEndpoint,
  masterKindConfig,
  masterText,
  MASTER_KINDS,
  type MasterKindConfig,
  type MasterRow,
} from "@/api/hooks/masters";
import { useQueryClient } from "@tanstack/react-query";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { selectionBody } from "@/shared/components/bulk/types";
import { createChoiceChip } from "@/shared/components/chips";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, NotFoundPage } from "@/shared/components/feedback";
import { ImportButton, TemplateDownloadLink } from "@/shared/components/import";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { DeactivateDialog } from "../components/DeactivateDialog";
import { MasterFormDialog } from "../components/MasterFormDialog";

const StatusChip = createChoiceChip("status", {
  active: { label: "Active", tone: "success" },
  inactive: { label: "Inactive", tone: "neutral" },
});

function columnsFor(config: MasterKindConfig): ColumnDef<MasterRow>[] {
  const cols: ColumnDef<MasterRow>[] = [
    {
      key: config.labelKey,
      header: config.labelHeader,
      sortable: true,
      searchable: true,
      render: (r) => masterText(r, config),
    },
  ];
  if (config.hasCode) {
    cols.push({
      key: "code",
      header: "Code",
      sortable: true,
      searchable: true,
      width: 120,
      render: (r) => (r.code ? <span className="font-mono">{r.code}</span> : "—"),
    });
  }
  cols.push(
    {
      key: "status",
      header: "Status",
      sortable: true,
      width: 120,
      filter: {
        type: "enum",
        options: [
          { value: "active", label: "Active" },
          { value: "inactive", label: "Inactive" },
        ],
      },
      render: (r) => <StatusChip value={r.status} />,
    },
    {
      key: "createdAt",
      header: "Created",
      sortable: true,
      width: 170,
      render: (r) => formatDateTime(r.createdAt),
    },
    {
      key: "deactivationReason",
      header: "Deactivation reason",
      hiddenByDefault: true,
      render: (r) => r.deactivationReason || "—",
    },
  );
  return cols;
}

function MasterGrid({ config, company }: { config: MasterKindConfig; company: string }) {
  const canManage = usePermission("masters.manage");
  const qc = useQueryClient();
  const [editing, setEditing] = useState<MasterRow | null>(null);
  const [creating, setCreating] = useState(false);
  const columns = useMemo(() => columnsFor(config), [config]);
  const lower = config.title.toLowerCase();

  const refresh = useCallback(
    () => void qc.invalidateQueries({ queryKey: ["masters", company] }),
    [qc, company],
  );

  const bulkActions: BulkAction<MasterRow>[] = canManage
    ? [
        {
          id: "deactivate",
          label: "Deactivate",
          permission: "masters.manage",
          tone: "danger",
          // Required by BulkAction; the reason dialog below does the confirming.
          confirm: (n) => `Deactivate ${n} ${lower}?`,
          disabledReason: (rows) =>
            rows.length > 0 && rows.every((r) => r.status === "inactive")
              ? "Already inactive"
              : null,
          Dialog: (props) => <DeactivateDialog company={company} config={config} {...props} />,
        },
        {
          id: "activate",
          label: "Activate",
          permission: "masters.manage",
          confirm: (n) => `Activate ${n} ${lower}?`,
          disabledReason: (rows) =>
            rows.length > 0 && rows.every((r) => r.status === "active") ? "Already active" : null,
          run: (sel, opts) =>
            bulkActivateMasters(company, config.kind, selectionBody(sel), opts?.idempotencyKey),
        },
      ]
    : [];

  return (
    <>
      <PageHeader
        title="Masters"
        subtitle="Lists used across requisitions, jobs and applications."
        actions={
          canManage ? (
            <div className="flex flex-wrap items-center gap-2">
              <TemplateDownloadLink entity={config.kind} />
              <ImportButton entity={config.kind} title={`Import ${lower}`} onCommitted={refresh} />
              <Button
                variant="contained"
                startIcon={<Icon name="Plus" size={15} decorative />}
                onClick={() => setCreating(true)}
              >
                New {config.singular}
              </Button>
            </div>
          ) : undefined
        }
      />
      <Tabs
        value={config.kind}
        aria-label="Master lists"
        variant="scrollable"
        sx={{ mb: 2, minHeight: 40 }}
      >
        {MASTER_KINDS.map((k) => (
          <Tab
            key={k.kind}
            value={k.kind}
            label={k.title}
            component={Link}
            to={`../${k.kind}`}
            relative="path"
          />
        ))}
      </Tabs>
      <DataTable<MasterRow>
        key={config.kind}
        id={`masters-${config.kind}`}
        label={config.title}
        endpoint={masterEndpoint(config.kind)}
        columns={columns}
        getRowId={(r) => r.id}
        getRowLabel={(r) => `Select ${config.singular} ${masterText(r, config)}`}
        searchPlaceholder={config.hasCode ? "Search by name or code" : `Search ${lower}`}
        defaultSort={config.labelKey}
        density="compact"
        exportScreen={config.title}
        selectable={canManage}
        bulkActions={bulkActions}
        {...(canManage ? { onRowOpen: (r: MasterRow) => setEditing(r) } : {})}
        emptyMessage={{
          noData: `No ${lower} yet${canManage ? " — add one or import from Excel" : ""}`,
          noMatch: `No ${lower} match your filters`,
        }}
      />
      {canManage ? (
        <>
          <MasterFormDialog
            company={company}
            config={config}
            open={creating}
            onClose={() => setCreating(false)}
          />
          <MasterFormDialog
            company={company}
            config={config}
            row={editing ?? undefined}
            open={editing !== null}
            onClose={() => setEditing(null)}
          />
        </>
      ) : null}
    </>
  );
}

/** Route `settings/masters/:kind`: one tab per master list, each a DataTable. */
export default function MastersPage() {
  const { kind } = useParams();
  const company = useCurrentCompany()?.slug;
  const config = masterKindConfig(kind);
  if (!config || !company) return <NotFoundPage />;
  return <MasterGrid config={config} company={company} />;
}

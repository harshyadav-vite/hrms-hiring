import { Button } from "@mui/material";
import { useCallback, useMemo, useState, type ComponentProps } from "react";
import { NavLink, useParams } from "react-router";
import { reasonCategoryLabel, REASON_CATEGORIES, useUnlistedSkills } from "@/api/hooks/masterLists";
import {
  bulkActivateMasters,
  masterEndpoint,
  masterKindConfig,
  masterText,
  MASTER_GROUPS,
  MASTER_KINDS,
  type MasterKindConfig,
  type MasterRow,
} from "@/api/hooks/masters";
import { useQueryClient } from "@tanstack/react-query";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { selectionBody } from "@/shared/components/bulk/types";
import { StatusBadge } from "@/shared/status";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, NotFoundPage } from "@/shared/components/feedback";
import { ImportButton, TemplateDownloadLink } from "@/shared/components/import";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { DeactivateDialog } from "../components/DeactivateDialog";
import { AnswerListDialog } from "../components/AnswerListDialog";
import { MasterFormDialog } from "../components/MasterFormDialog";
import { UnlistedSkillsBanner, UnlistedSkillsTable } from "../components/UnlistedSkills";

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
  for (const f of config.fields) {
    if (f.key === "category") {
      cols.push({
        key: "category",
        header: "Used for",
        sortable: true,
        filter: {
          type: "enum",
          options: REASON_CATEGORIES.map((c) => ({ value: c.value, label: c.label })),
        },
        render: (r) => reasonCategoryLabel(r.category ?? ""),
      });
    } else if (f.key === "position") {
      cols.push({
        key: "position",
        header: "Position",
        sortable: true,
        width: 110,
        align: "right",
        render: (r) => r.position ?? 0,
      });
    } else {
      cols.push({
        key: f.key,
        header: f.label,
        sortable: true,
        render: (r) => (r[f.key] ? String(r[f.key]) : "—"),
      });
    }
  }
  if (config.kind === "answer-lists") {
    cols.push({
      key: "itemCount",
      header: "Items",
      width: 90,
      align: "right",
      render: (r) => r.itemCount ?? 0,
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
      render: (r) => <StatusBadge kind="active" value={r.status} />,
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

function MastersNav({ active, badge }: { active: string; badge: number }) {
  return (
    <nav aria-label="Master lists" className="shrink-0 md:w-56">
      {MASTER_GROUPS.map((group) => (
        <section
          key={group}
          aria-labelledby={`masters-group-${group.replace(/\s/g, "-")}`}
          className="mb-3"
        >
          <h2
            id={`masters-group-${group.replace(/\s/g, "-")}`}
            className="m-0 mb-1 px-2 text-xs font-semibold uppercase tracking-wide text-ink-3"
          >
            {group}
          </h2>
          <ul className="m-0 flex list-none flex-row flex-wrap gap-1 p-0 md:flex-col">
            {MASTER_KINDS.filter((k) => k.group === group).map((k) => (
              <li key={k.kind}>
                <NavLink
                  to={`../${k.kind}`}
                  relative="path"
                  aria-current={active === k.kind ? "page" : undefined}
                  className={`flex items-center justify-between gap-2 rounded-ui px-2 py-1.5 no-underline focus-visible:outline-2 focus-visible:outline-focus ${
                    active === k.kind
                      ? "bg-surface-3 font-semibold text-ink"
                      : "text-ink-2 hover:bg-surface-2"
                  }`}
                >
                  {k.title}
                  {k.kind === "skills" && badge > 0 ? (
                    <span
                      className="rounded-full px-1.5 text-xs font-semibold"
                      style={{
                        background: "var(--chip-warning-bg)",
                        color: "var(--chip-warning-fg)",
                      }}
                      title="Skills used on jobs that are not in the list yet"
                    >
                      {badge}
                      <span className="sr-only"> not in the list yet</span>
                    </span>
                  ) : null}
                </NavLink>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </nav>
  );
}

/** The create / edit dialog of a kind: answer lists have the items editor, the rest one plain form. */
function FormDialog(props: ComponentProps<typeof MasterFormDialog>) {
  return props.config.kind === "answer-lists" ? (
    <AnswerListDialog {...props} />
  ) : (
    <MasterFormDialog {...props} />
  );
}

function MasterGrid({ config, company }: { config: MasterKindConfig; company: string }) {
  const canManage = usePermission("masters.manage");
  const qc = useQueryClient();
  const [editing, setEditing] = useState<MasterRow | null>(null);
  const [creating, setCreating] = useState(false);
  const columns = useMemo(() => columnsFor(config), [config]);
  const lower = config.title.toLowerCase();
  const [showUnlisted, setShowUnlisted] = useState(false);
  // The unlisted count reads job rows on the server, so load it only where it is shown: the badge
  // (HR admins, on this screen) and the Skills tab (everyone who can see it).
  const unlisted = useUnlistedSkills(company, {
    enabled: canManage || config.kind === "skills",
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
  // Once the last unlisted skill is added the banner (and its switch) go away, so the table must too.
  const unlistedShown = showUnlisted && canManage && (unlisted.data?.count ?? 0) > 0;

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
        title={`Masters · ${config.title}`}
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
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <MastersNav active={config.kind} badge={canManage ? (unlisted.data?.count ?? 0) : 0} />
        <div className="min-w-0 flex-1">
          {config.kind === "skills" ? (
            <UnlistedSkillsBanner
              data={unlisted.data}
              canManage={canManage}
              showing={unlistedShown}
              onToggle={(on) => {
                setShowUnlisted(on);
                // The list may have changed since the count was read (bulk switch-offs, other users).
                if (on) void unlisted.refetch();
              }}
            />
          ) : null}
          {config.kind === "skills" && unlistedShown && unlisted.data ? (
            <UnlistedSkillsTable company={company} data={unlisted.data} />
          ) : (
            <DataTable<MasterRow>
              key={config.kind}
              id={`masters-${config.kind}`}
              label={config.title}
              endpoint={masterEndpoint(config.kind)}
              columns={columns}
              getRowId={(r) => r.id}
              getRowLabel={(r) => `Select ${config.singular} ${masterText(r, config)}`}
              searchPlaceholder={config.hasCode ? "Search by name or code" : `Search ${lower}`}
              {...(config.kind === "reasons" ? {} : { defaultSort: config.labelKey })}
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
          )}
        </div>
      </div>
      {canManage ? (
        <>
          <FormDialog
            company={company}
            config={config}
            open={creating}
            onClose={() => setCreating(false)}
          />
          <FormDialog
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

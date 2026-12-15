import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import type {
  ApplicantAction,
  ApplicantTab,
  ApplicationRow as RegistryRow,
} from "@/app/registry-types";
import {
  APPLICATIONS_ENDPOINT,
  useStageOptions,
  type ApplicationRow,
} from "@/api/hooks/applications";
import { useCompany, usePermission } from "@/shared/auth";
import { ToneChip } from "@/shared/components/chips";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate } from "@/shared/utils/format";
import { ApplicantPanel } from "../components/ApplicantPanel";
import { useAllowedActions } from "../components/ActionButtons";
import { KnockoutFlags, StageChip } from "../components/bits";
import { useApplicantKeys } from "../hooks/useApplicantKeys";
import { registeredActions, registeredTabs } from "../registry";

function buildBulkActions(
  company: string,
  allowed: ApplicantAction[],
): BulkAction<ApplicationRow>[] {
  return allowed.map<BulkAction<ApplicationRow>>((action) => ({
    id: action.id,
    label: action.label,
    permission: Array.isArray(action.permission) ? action.permission[0] : action.permission,
    ...(action.id === "reject" ? { tone: "danger" as const } : {}),
    confirm: (n) => `${action.label} ${n} applications?`,
    ...(action.sendsEmailType ? { sendsEmailType: action.sendsEmailType } : {}),
    disabledReason: (rows) => {
      if (rows.length === 0) return null;
      const verdicts = rows.map((r) => action.eligible(r as unknown as RegistryRow));
      return verdicts.every((v) => v !== true) ? String(verdicts[0]) : null;
    },
    Dialog: ({ selection, rows, onDone, onClose }) =>
      action.Bulk ? (
        <action.Bulk
          company={company}
          selection={selection}
          rows={rows as unknown as RegistryRow[]}
          onDone={onDone}
          onClose={onClose}
        />
      ) : null,
  }));
}

/** The company-wide applicant grid (every job the user may see) with the drawer beside it (M02). */
export default function ApplicantsPage({
  tabs = registeredTabs,
  actions = registeredActions,
}: {
  tabs?: ApplicantTab[];
  actions?: ApplicantAction[];
} = {}) {
  const { slug: company } = useCompany();
  const [params, setParams] = useSearchParams();
  const openId = params.get("open") ?? undefined;
  const tab = params.get("tab") ?? undefined;
  const stages = useStageOptions(company);
  const bulkAllowed = useAllowedActions(actions, "Bulk");
  // The server searches the stored email only for holders of contact.view (C12).
  const canSearchEmail = usePermission("applications.contact.view");

  const setOpen = useCallback(
    (id: string | undefined, replace = false) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id) next.set("open", id);
          else {
            next.delete("open");
            next.delete("tab");
          }
          return next;
        },
        { replace },
      ),
    [setParams],
  );
  const setTab = useCallback(
    (id: string) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set("tab", id);
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );

  const { onNext, onPrevious } = useApplicantKeys({
    company,
    currentId: openId,
    go: (id) => setOpen(id, true),
    close: () => setOpen(undefined),
  });

  const columns = useMemo<ColumnDef<ApplicationRow>[]>(
    () => [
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
        key: "email",
        header: "Email",
        hiddenByDefault: true,
        render: (r) => <span className="break-all">{r.email}</span>,
      },
      { key: "phone", header: "Phone", hiddenByDefault: true, render: (r) => r.phone || "—" },
      {
        key: "job",
        header: "Job",
        sortable: true,
        filter: { type: "relation", endpoint: "/applications/job-options", labelKey: "title" },
        render: (r) => r.jobTitle,
      },
      {
        key: "department",
        header: "Department",
        sortable: true,
        hiddenByDefault: true,
        filter: { type: "relation", endpoint: "/masters/departments", labelKey: "name" },
        render: (r) => r.departmentName,
      },
      {
        key: "stage",
        header: "Stage",
        sortable: true,
        width: 140,
        filter: { type: "enum", options: stages.data ?? [] },
        render: (r) => <StageChip stage={r.stage} label={r.stageLabel} />,
      },
      {
        key: "applied",
        header: "Applied",
        sortable: true,
        width: 110,
        filter: { type: "dateRange" },
        render: (r) => formatDate(r.appliedAt),
      },
      {
        key: "knockout",
        header: "Knockout",
        filter: { type: "boolean" },
        render: (r) => <KnockoutFlags flags={r.knockoutFlags} />,
      },
      {
        key: "tags",
        header: "Tags",
        filter: { type: "relation", endpoint: "/tags?include=switched-off", labelKey: "label" },
        render: (r) => (
          <span className="flex flex-wrap gap-1">
            {r.tags.map((t) => (
              <ToneChip
                key={t.id}
                tone="neutral"
                label={t.active === false ? `${t.name} (switched off)` : t.name}
              />
            ))}
          </span>
        ),
      },
      {
        key: "rejectionReason",
        header: "Rejection reason",
        hiddenByDefault: true,
        render: (r) => r.rejectionReason?.label ?? "—",
      },
    ],
    [stages.data],
  );

  const bulkActions = useMemo(() => buildBulkActions(company, bulkAllowed), [company, bulkAllowed]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Applicants"
        subtitle="Everyone who applied to the jobs you can see. Open a row to review, move or reject."
      />
      <div className="flex min-h-0 flex-1 gap-3">
        <section aria-label="Applicant list" className="min-w-0 flex-1">
          <DataTable<ApplicationRow>
            id="applicants"
            endpoint={APPLICATIONS_ENDPOINT}
            columns={columns}
            getRowId={(r) => r.id}
            getRowLabel={(r) => `Select application ${r.number}`}
            label="Applicants"
            searchPlaceholder={
              canSearchEmail ? "Search by number, name or email" : "Search by number or name"
            }
            defaultSort="-applied"
            exportScreen="Applicants"
            selectable={bulkActions.length > 0}
            bulkActions={bulkActions}
            onRowOpen={(r) => setOpen(r.id, Boolean(openId))}
            emptyMessage={{
              noData: "No applications yet",
              noMatch: "No applications match your filters",
            }}
          />
        </section>
        {openId ? (
          <aside
            aria-label="Applicant details"
            className="fixed inset-y-0 right-0 z-30 w-full border-l border-line bg-surface shadow-lg lg:static lg:z-auto lg:w-[60%] lg:max-w-[60%] lg:shrink-0 lg:rounded lg:border lg:shadow-none"
          >
            <ApplicantPanel
              key={openId}
              company={company}
              applicationId={openId}
              variant="drawer"
              {...(tab ? { tab } : {})}
              onTabChange={setTab}
              onClose={() => setOpen(undefined)}
              onPrevious={onPrevious}
              onNext={onNext}
              tabs={tabs}
              actions={actions}
            />
          </aside>
        ) : null}
      </div>
    </div>
  );
}

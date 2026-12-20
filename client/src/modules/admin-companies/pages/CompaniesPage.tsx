import { Button } from "@mui/material";
import { lazy, Suspense, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { useReactivateCompany, type AdminCompany } from "@/api/hooks/adminCompanies";
import { useGlobalPermission } from "@/shared/auth/permissions";
import { createChoiceChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { Icon, IconAction } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { formatDate } from "@/shared/utils/format";
import { DeactivateDialog } from "../DeactivateDialog";

const NewCompanyWizard = lazy(() => import("../wizard/NewCompanyWizard"));

const StatusChip = createChoiceChip("company status", {
  active: { label: "Active", tone: "success" },
  inactive: { label: "Inactive", tone: "neutral" },
});

function SetupProgress({ company }: { company: AdminCompany }) {
  const steps: Array<[string, boolean]> = [
    ["Mail server", company.setup.smtpOk],
    ["Domain", company.setup.domainsOk],
    ["Sender", company.setup.senderOk],
  ];
  return (
    <ul className="m-0 flex list-none flex-wrap gap-x-3 gap-y-0.5 p-0 text-xs">
      {steps.map(([label, ok]) => (
        <li key={label} className={ok ? "text-ink-2" : "text-ink-3"}>
          {label}: <strong>{ok ? "done" : "to do"}</strong>
        </li>
      ))}
    </ul>
  );
}

/** Admin > Companies: every company, its set-up progress, and the lifecycle actions. Technical admin only. */
export default function CompaniesPage() {
  const canCreate = useGlobalPermission("companies.create");
  const navigate = useNavigate();
  const confirm = useConfirm();
  const reactivate = useReactivateCompany();
  const [wizardOpen, setWizardOpen] = useState(false);
  const [deactivating, setDeactivating] = useState<AdminCompany | null>(null);

  const askReactivate = async (company: AdminCompany) => {
    const answer = await confirm({
      title: `Reactivate ${company.name}?`,
      body: "Its members get their access back, it returns to the company selector and its careers site is live again. Everything is as it was.",
      confirmLabel: "Reactivate",
    });
    if (!answer) return;
    reactivate.mutate(
      { id: company.id },
      {
        onSuccess: () => toast.success(`${company.name} is active again`),
        onError: (e) => toastApiError(e, "Could not reactivate the company"),
      },
    );
  };

  const columns: ColumnDef<AdminCompany>[] = [
    { key: "name", header: "Name", sortable: true, searchable: true, render: (c) => c.name },
    { key: "code", header: "Code", sortable: true, searchable: true, render: (c) => c.code },
    { key: "slug", header: "Web address", sortable: true, searchable: true, render: (c) => c.slug },
    {
      key: "status",
      header: "Status",
      filter: {
        type: "enum",
        options: [
          { value: "active", label: "Active" },
          { value: "inactive", label: "Inactive" },
        ],
      },
      render: (c) => <StatusChip value={c.status} />,
    },
    {
      key: "setup",
      header: "Set-up progress",
      exportable: false,
      render: (c) => <SetupProgress company={c} />,
    },
    {
      key: "peopleCount",
      header: "People",
      align: "right",
      render: (c) => c.peopleCount ?? "—",
    },
    {
      key: "openJobs",
      header: "Published jobs",
      align: "right",
      render: (c) => c.openJobs ?? "—",
    },
    {
      key: "created",
      header: "Created on",
      sortable: true,
      render: (c) => formatDate(c.createdAt),
    },
    {
      key: "actions",
      header: "Actions",
      exportable: false,
      width: 120,
      render: (c) => (
        <span className="flex gap-0.5">
          {/* An inactive company's routes answer 404 even for the technical admin (U41 review). */}
          <IconAction
            icon="ExternalLink"
            label={
              c.status === "active"
                ? `Open ${c.name} settings`
                : `Open ${c.name} (not available while inactive)`
            }
            size="small"
            disabled={c.status !== "active"}
            onClick={() => void navigate(`/c/${encodeURIComponent(c.slug)}/settings/company`)}
          />
          {c.status === "active" ? (
            <IconAction
              icon="Ban"
              label={`Deactivate ${c.name}`}
              size="small"
              onClick={() => setDeactivating(c)}
            />
          ) : (
            <IconAction
              icon="RefreshCw"
              label={`Reactivate ${c.name}`}
              size="small"
              onClick={() => void askReactivate(c)}
            />
          )}
        </span>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Companies"
        subtitle="Every company on this system, its set-up progress, and who can open it."
        actions={
          canCreate ? (
            <Button
              variant="contained"
              startIcon={<Icon name="Plus" size={15} decorative />}
              onClick={() => setWizardOpen(true)}
            >
              New company
            </Button>
          ) : null
        }
      />
      <DataTable<AdminCompany>
        id="admin-companies"
        endpoint="/admin/companies"
        scope="global"
        columns={columns}
        getRowId={(c) => c.id}
        searchPlaceholder="Search by name, code or web address"
        defaultSort="name"
        emptyMessage={{ noData: "No companies yet", noMatch: "No companies match your filters" }}
        label="Companies"
      />
      {wizardOpen ? (
        <Suspense fallback={null}>
          <NewCompanyWizard open onClose={() => setWizardOpen(false)} />
        </Suspense>
      ) : null}
      <DeactivateDialog company={deactivating} onClose={() => setDeactivating(null)} />
    </div>
  );
}

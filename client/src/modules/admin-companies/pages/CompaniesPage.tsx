import { Button } from "@mui/material";
import { lazy, Suspense, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { useReactivateCompany, type AdminCompany } from "@/api/hooks/adminCompanies";
import { useGlobalPermission } from "@/shared/auth/permissions";
import { ToneChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { Icon } from "@/shared/components/feedback";
import { RowActions } from "@/shared/components/layout-kit";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { StatusBadge, statusOptions } from "@/shared/status";
import { EMPTY, formatDate, formatNumber } from "@/shared/utils/format";
import { DeactivateDialog } from "../DeactivateDialog";

const NewCompanyWizard = lazy(() => import("../wizard/NewCompanyWizard"));

function SetupProgress({ company }: { company: AdminCompany }) {
  const steps: Array<[string, boolean]> = [
    ["Mail server", company.setup.smtpOk],
    ["Domain", company.setup.domainsOk],
    ["Sender", company.setup.senderOk],
  ];
  return (
    <ul className="m-0 flex list-none flex-wrap gap-1 p-0">
      {steps.map(([label, ok]) => (
        <li key={label}>
          <ToneChip
            tone={ok ? "success" : "warning"}
            label={`${label}: ${ok ? "Done" : "To do"}`}
          />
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
        options: statusOptions("active"),
      },
      render: (c) => <StatusBadge kind="active" value={c.status} />,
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
      render: (c) => (c.peopleCount == null ? EMPTY : formatNumber(c.peopleCount)),
    },
    {
      key: "openJobs",
      header: "Published jobs",
      align: "right",
      render: (c) => (c.openJobs == null ? EMPTY : formatNumber(c.openJobs)),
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
      width: 210,
      render: (c) => (
        // An inactive company's routes answer 404 even for the technical admin (U41 review).
        <RowActions
          name={c.name}
          actions={[
            {
              label: "Open settings",
              disabled: c.status !== "active",
              disabledReason: "Not available while the company is inactive",
              onClick: () => void navigate(`/c/${encodeURIComponent(c.slug)}/settings/company`),
            },
            c.status === "active"
              ? { label: "Deactivate", danger: true, onClick: () => setDeactivating(c) }
              : { label: "Reactivate", onClick: () => void askReactivate(c) },
          ]}
        />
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

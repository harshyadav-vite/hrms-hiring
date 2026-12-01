import { Button } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  roleLabel,
  ROLE_OPTIONS,
  useDeactivateUser,
  useReactivateUser,
  usersKeys,
  type UserRow,
} from "@/api/hooks/users";
import { useGlobalPermission, useMe } from "@/shared/auth/permissions";
import { createChoiceChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type BulkAction, type ColumnDef } from "@/shared/components/data-table";
import { Icon, IconAction } from "@/shared/components/feedback";
import { ImportButton } from "@/shared/components/import";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { BulkDeactivateDialog } from "../BulkDeactivateDialog";
import { ResetPasswordDialog } from "../ResetPasswordDialog";
import { UserDialog } from "../UserDialog";

const StatusChip = createChoiceChip("user status", {
  active: { label: "Active", tone: "success" },
  inactive: { label: "Inactive", tone: "neutral" },
});

function CompanyChips({ user }: { user: UserRow }) {
  if (user.companies.length === 0 && !user.isTechnicalAdmin) {
    return <span className="text-ink-3">No company access</span>;
  }
  return (
    <span className="flex flex-wrap gap-1">
      {user.isTechnicalAdmin ? (
        <span className="rounded-ui bg-surface-3 px-1.5 text-xs font-semibold text-ink-2">
          Technical admin
        </span>
      ) : null}
      {user.companies.map((c) => (
        <span
          key={c.slug}
          className="rounded-ui bg-surface-3 px-1.5 text-xs text-ink-2"
          title={c.isDefault ? "Default company" : undefined}
        >
          <strong>{c.code}</strong>: {c.roles.map(roleLabel).join(", ")}
          {c.isDefault && user.companies.length > 1 ? " (default)" : ""}
        </span>
      ))}
    </span>
  );
}

/** Admin > Users: everyone who can sign in, their company access, and the lifecycle actions. */
export default function UsersPage() {
  const me = useMe();
  const canManage = useGlobalPermission("users.manage");
  const qc = useQueryClient();
  const confirm = useConfirm();
  const deactivate = useDeactivateUser();
  const reactivate = useReactivateUser();
  const [editing, setEditing] = useState<UserRow | "new" | null>(null);
  const [resetting, setResetting] = useState<UserRow | null>(null);

  const companyOptions = me.companies.map((c) => ({
    value: c.slug,
    label: `${c.code} · ${c.name}`,
  }));

  const askDeactivate = async (user: UserRow) => {
    const answer = await confirm({
      title: `Deactivate ${user.fullName}?`,
      body: "They are signed out at once and cannot sign in. Their company access stays on record. You can reactivate them later.",
      confirmLabel: "Deactivate",
      tone: "danger",
      reason: { label: "Reason", required: true, minLength: 3 },
    });
    if (!answer) return;
    deactivate.mutate(
      { id: user.id, reason: answer.reason ?? "", expectedUpdatedAt: user.updatedAt },
      {
        onSuccess: () => toast.success(`${user.fullName} is deactivated`),
        onError: (e) => toastApiError(e, "Could not deactivate the user"),
      },
    );
  };

  const askReactivate = async (user: UserRow) => {
    const answer = await confirm({
      title: `Reactivate ${user.fullName}?`,
      body: "They can sign in again with their current password.",
      confirmLabel: "Reactivate",
    });
    if (!answer) return;
    reactivate.mutate(
      { id: user.id },
      {
        onSuccess: () => toast.success(`${user.fullName} is active again`),
        onError: (e) => toastApiError(e, "Could not reactivate the user"),
      },
    );
  };

  const columns: ColumnDef<UserRow>[] = [
    {
      key: "fullName",
      header: "Name",
      sortable: true,
      searchable: true,
      render: (u) => u.fullName,
    },
    { key: "email", header: "Email", sortable: true, searchable: true, render: (u) => u.email },
    {
      key: "employeeId",
      header: "Employee ID",
      sortable: true,
      searchable: true,
      render: (u) => u.employeeId,
    },
    {
      key: "companies",
      header: "Companies and roles",
      filter: { type: "enum", options: companyOptions },
      render: (u) => <CompanyChips user={u} />,
    },
    {
      key: "roles",
      header: "Role",
      hiddenByDefault: true,
      exportable: false,
      filter: {
        type: "enum",
        options: [
          ...ROLE_OPTIONS.map((r) => ({ value: r.value, label: r.label })),
          { value: "technical_admin", label: "Technical admin" },
        ],
      },
      render: (u) =>
        Array.from(new Set(u.companies.flatMap((c) => c.roles)))
          .map(roleLabel)
          .join(", ") || "—",
    },
    {
      key: "defaultCompany",
      header: "Default company",
      render: (u) => u.companies.find((c) => c.isDefault)?.code ?? "—",
    },
    {
      key: "status",
      header: "Status",
      sortable: true,
      filter: {
        type: "enum",
        options: [
          { value: "active", label: "Active" },
          { value: "inactive", label: "Inactive" },
        ],
      },
      render: (u) => <StatusChip value={u.status} />,
    },
    {
      key: "lastLoginAt",
      header: "Last sign-in",
      sortable: true,
      render: (u) => formatDateTime(u.lastLoginAt),
    },
    {
      key: "actions",
      header: "Actions",
      exportable: false,
      width: 140,
      render: (u) => (
        <span className="flex gap-0.5">
          <IconAction
            icon="Pencil"
            label={`Edit ${u.fullName}`}
            size="small"
            onClick={() => setEditing(u)}
          />
          <IconAction
            icon="KeyRound"
            label={`Reset password for ${u.fullName}`}
            size="small"
            disabled={u.status !== "active"}
            onClick={() => setResetting(u)}
          />
          {u.status === "active" ? (
            <IconAction
              icon="Ban"
              label={`Deactivate ${u.fullName}`}
              size="small"
              onClick={() => void askDeactivate(u)}
            />
          ) : (
            <IconAction
              icon="RefreshCw"
              label={`Reactivate ${u.fullName}`}
              size="small"
              onClick={() => void askReactivate(u)}
            />
          )}
        </span>
      ),
    },
  ];

  const bulkActions: BulkAction<UserRow>[] = canManage
    ? [
        {
          id: "deactivate",
          label: "Deactivate",
          permission: "users.manage",
          tone: "danger",
          confirm: (n) => `Deactivate ${n} users?`,
          Dialog: BulkDeactivateDialog,
        },
      ]
    : [];

  return (
    <div>
      <PageHeader
        title="Users"
        subtitle="Everyone who can sign in, and the companies and roles they have."
        actions={
          canManage ? (
            <div className="flex gap-2">
              <ImportButton
                entity="users"
                scope="global"
                title="Import users"
                onCommitted={() => void qc.invalidateQueries({ queryKey: usersKeys.all })}
              />
              <Button
                variant="contained"
                startIcon={<Icon name="Plus" size={15} decorative />}
                onClick={() => setEditing("new")}
              >
                New user
              </Button>
            </div>
          ) : null
        }
      />
      <DataTable<UserRow>
        id="users"
        endpoint="/users"
        scope="global"
        columns={columns}
        getRowId={(u) => u.id}
        getRowLabel={(u) => `Select user ${u.fullName}`}
        searchPlaceholder="Search by name, email or employee ID"
        defaultSort="fullName"
        emptyMessage={{ noData: "No users yet", noMatch: "No users match your filters" }}
        onRowOpen={canManage ? (u) => setEditing(u) : undefined}
        exportScreen="Users"
        selectable={canManage}
        bulkActions={bulkActions}
        label="Users"
      />
      <UserDialog
        open={editing !== null}
        user={editing === "new" ? null : editing}
        onClose={() => setEditing(null)}
      />
      <ResetPasswordDialog user={resetting} onClose={() => setResetting(null)} />
    </div>
  );
}

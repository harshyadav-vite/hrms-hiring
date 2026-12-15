import { Button } from "@mui/material";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { TAGS_ADMIN_ENDPOINT, useActivateTag, type TagAdminRow } from "@/api/hooks/tagsAdmin";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { createChoiceChip } from "@/shared/components/chips";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import {
  DeactivateTagDialog,
  MergeTagDialog,
  RenameTagDialog,
} from "../components/TagAdminDialogs";

const StatusChip = createChoiceChip("status", {
  active: { label: "Active", tone: "success" },
  inactive: { label: "Switched off", tone: "neutral" },
});

type Dialogs = { kind: "rename" | "merge" | "deactivate"; tag: TagAdminRow } | null;

function TagsGrid({ company }: { company: string }) {
  const [dialog, setDialog] = useState<Dialogs>(null);
  const activate = useActivateTag(company);

  const columns = useMemo<ColumnDef<TagAdminRow>[]>(
    () => [
      {
        key: "name",
        header: "Tag",
        sortable: true,
        searchable: true,
        render: (r) => (
          <span>
            {r.name}
            {r.mergedInto ? (
              <span className="ml-2 text-xs text-ink-3">merged into {r.mergedInto.name}</span>
            ) : null}
          </span>
        ),
      },
      {
        key: "uses",
        header: "Uses",
        sortable: true,
        align: "right",
        width: 90,
        render: (r) => r.uses,
      },
      {
        key: "status",
        header: "Status",
        sortable: true,
        width: 140,
        filter: {
          type: "enum",
          options: [
            { value: "active", label: "Active" },
            { value: "inactive", label: "Switched off" },
          ],
        },
        render: (r) => <StatusChip value={r.status} />,
      },
      {
        key: "deactivationReason",
        header: "Reason",
        hiddenByDefault: true,
        render: (r) => r.deactivationReason || "—",
      },
      {
        key: "createdAt",
        header: "Created",
        sortable: true,
        width: 170,
        hiddenByDefault: true,
        render: (r) => formatDateTime(r.createdAt),
      },
      {
        key: "actions",
        header: "Actions",
        exportable: false,
        width: 300,
        render: (r) => (
          <span className="flex flex-wrap gap-1">
            <Button
              size="small"
              variant="text"
              aria-label={`Rename tag ${r.name}`}
              onClick={() => setDialog({ kind: "rename", tag: r })}
            >
              Rename
            </Button>
            {r.mergedInto === null && r.status === "active" ? (
              <Button
                size="small"
                variant="text"
                aria-label={`Merge tag ${r.name}`}
                onClick={() => setDialog({ kind: "merge", tag: r })}
              >
                Merge
              </Button>
            ) : null}
            {r.status === "active" ? (
              <Button
                size="small"
                variant="text"
                color="error"
                aria-label={`Switch off tag ${r.name}`}
                onClick={() => setDialog({ kind: "deactivate", tag: r })}
              >
                Switch off
              </Button>
            ) : r.mergedInto === null ? (
              <Button
                size="small"
                variant="text"
                aria-label={`Switch on tag ${r.name}`}
                disabled={activate.isPending}
                onClick={() =>
                  activate.mutate(
                    { id: r.id },
                    {
                      onSuccess: () => toast.success(`Switched on "${r.name}"`),
                      onError: (e) => toastApiError(e, "The tag could not be switched on."),
                    },
                  )
                }
              >
                Switch on
              </Button>
            ) : null}
          </span>
        ),
      },
    ],
    [activate],
  );

  const close = () => setDialog(null);
  return (
    <>
      <PageHeader
        title="Applicant tags"
        subtitle="Tags are shared by everyone in this company. Rename, merge or switch off the ones you no longer want."
      />
      <DataTable<TagAdminRow>
        id="applicant-tags"
        label="Applicant tags"
        endpoint={TAGS_ADMIN_ENDPOINT}
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search tags"
        defaultSort="name"
        density="compact"
        emptyMessage={{
          noData: "No tags yet. Tags appear here once someone adds one to an applicant.",
          noMatch: "No tags match your filters",
        }}
      />
      {dialog?.kind === "rename" ? (
        <RenameTagDialog company={company} tag={dialog.tag} onClose={close} />
      ) : null}
      {dialog?.kind === "merge" ? (
        <MergeTagDialog company={company} tag={dialog.tag} onClose={close} />
      ) : null}
      {dialog?.kind === "deactivate" ? (
        <DeactivateTagDialog company={company} tag={dialog.tag} onClose={close} />
      ) : null}
    </>
  );
}

/** Route `settings/tags`: the applicant tags admin (HR admins; `applications.tags.manage`). */
export default function TagsAdminPage() {
  const company = useCurrentCompany()?.slug;
  const canManage = usePermission("applications.tags.manage");
  if (!company || !canManage) return <NotFoundPage />;
  return <TagsGrid company={company} />;
}

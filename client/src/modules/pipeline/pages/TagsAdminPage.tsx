import { Button } from "@mui/material";
import { useMemo, useState } from "react";
import { Link } from "react-router";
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
  inactive: { label: "Inactive", tone: "neutral" },
});

/** The Applicants grid keeps filter chip names in session storage (`dt:<table id>:labels`); seed it
 * so the chip reads "Tags: Strong fit" instead of "selected item" after the jump. */
function rememberFilterLabel(tag: TagAdminRow) {
  try {
    const key = "dt:applicants:labels";
    const known = JSON.parse(window.sessionStorage.getItem(key) ?? "{}") as Record<string, string>;
    const label = tag.status === "inactive" ? `${tag.name} (inactive)` : tag.name;
    window.sessionStorage.setItem(key, JSON.stringify({ ...known, [`tags:${tag.id}`]: label }));
  } catch {
    /* the chip then falls back to its generic text */
  }
}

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
        render: (r) =>
          r.uses > 0 ? (
            <Link
              to={`/c/${company}/applicants?tags=${r.id}`}
              aria-label={`${r.uses} ${r.uses === 1 ? "use" : "uses"} of ${r.name}: show these applicants`}
              onClick={() => rememberFilterLabel(r)}
            >
              {r.uses}
            </Link>
          ) : (
            r.uses
          ),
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
            { value: "inactive", label: "Inactive" },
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
            {r.mergedInto === null ? (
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
                aria-label={`Deactivate tag ${r.name}`}
                onClick={() => setDialog({ kind: "deactivate", tag: r })}
              >
                Deactivate
              </Button>
            ) : r.mergedInto === null ? (
              <Button
                size="small"
                variant="text"
                aria-label={`Reactivate tag ${r.name}`}
                disabled={activate.isPending}
                onClick={() =>
                  activate.mutate(
                    { id: r.id },
                    {
                      onSuccess: () => toast.success(`Reactivated "${r.name}"`),
                      onError: (e) => toastApiError(e, "The tag could not be reactivated."),
                    },
                  )
                }
              >
                Reactivate
              </Button>
            ) : null}
          </span>
        ),
      },
    ],
    [activate, company],
  );

  const close = () => setDialog(null);
  return (
    <>
      <PageHeader
        title="Applicant tags"
        subtitle="Tags are shared by everyone in this company. Rename, merge or deactivate the ones you no longer want."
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
          noData: "No tags yet.",
          hint: "Tags appear here once someone adds one to an applicant.",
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

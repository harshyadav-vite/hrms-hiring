import { Button } from "@mui/material";
import { useState } from "react";
import type { OfferTemplateRow } from "@/api/hooks/offers";
import { usePermission, useCurrentCompany } from "@/shared/auth";
import { createChoiceChip } from "@/shared/components/chips";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { Icon, NotFoundPage } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDateTime } from "@/shared/utils/format";
import { TemplateDetailDialog } from "../components/TemplateDetailDialog";
import { UploadDialog } from "../components/UploadDialog";

const StateChip = createChoiceChip("state", {
  ok: { label: "Passed the checks", tone: "success" },
  draft: { label: "Draft placeholder", tone: "warning" },
  failed: { label: "Did not pass", tone: "danger" },
});

const stateOf = (r: OfferTemplateRow) =>
  !r.salaryCheckPassed ? "failed" : r.isDraftSeed ? "draft" : "ok";

const columns: ColumnDef<OfferTemplateRow>[] = [
  { key: "name", header: "Name", sortable: true, searchable: true, render: (r) => r.name },
  {
    key: "version",
    header: "Latest version",
    sortable: true,
    width: 170,
    render: (r) => `v${r.version}${r.versionCount > 1 ? ` of ${r.versionCount}` : ""}`,
  },
  {
    key: "state",
    header: "Status",
    width: 190,
    render: (r) => <StateChip value={stateOf(r)} />,
  },
  {
    key: "isDraftSeed",
    header: "Draft placeholder",
    hiddenByDefault: true,
    filter: { type: "boolean" },
    render: (r) => (r.isDraftSeed ? "Yes" : "No"),
  },
  {
    key: "mergeFields",
    header: "Merge fields",
    width: 130,
    render: (r) => String(r.mergeFields.length),
  },
  {
    key: "createdAt",
    header: "Uploaded",
    sortable: true,
    width: 170,
    render: (r) => formatDateTime(r.createdAt),
  },
];

/** Route `settings/offer-templates`: the company's offer letter templates. */
export default function OfferTemplatesPage() {
  const company = useCurrentCompany()?.slug;
  const canManage = usePermission("offer_templates.manage");
  const [uploading, setUploading] = useState<{ name: string } | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  if (!company) return <NotFoundPage />;

  return (
    <>
      <PageHeader
        title="Offer letter templates"
        subtitle="Word templates with merge fields. A letter never states salary: every file is checked on upload."
        actions={
          canManage ? (
            <Button
              variant="contained"
              startIcon={<Icon name="Upload" size={15} decorative />}
              onClick={() => setUploading({ name: "" })}
            >
              Upload template
            </Button>
          ) : undefined
        }
      />
      <DataTable<OfferTemplateRow>
        id="offer-templates"
        label="Offer letter templates"
        endpoint="/offer-templates"
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search by name"
        defaultSort="name"
        density="compact"
        onRowOpen={(r) => setOpenId(r.id)}
        emptyMessage={{
          noData: `No templates yet${canManage ? ": upload a Word file" : ""}`,
          noMatch: "No templates match your filters",
        }}
      />
      {openId ? (
        <TemplateDetailDialog
          company={company}
          templateId={openId}
          canManage={canManage}
          onClose={() => setOpenId(null)}
          onUploadVersion={(name) => {
            setOpenId(null);
            setUploading({ name });
          }}
        />
      ) : null}
      <UploadDialog
        company={company}
        open={uploading !== null}
        defaultName={uploading?.name ?? ""}
        onClose={() => setUploading(null)}
      />
    </>
  );
}

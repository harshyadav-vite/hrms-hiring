import { Button } from "@mui/material";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useAllStages,
  useAllTemplates,
  useSetStageActive,
  type StageRow,
  type TemplateRow,
} from "@/api/hooks/stages";
import { ToneChip } from "@/shared/components/chips";
import { StatusBadge } from "@/shared/status";
import { useConfirm } from "@/shared/components/confirm";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { Icon } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { useCompany } from "@/shared/auth";
import { formatDateTime } from "@/shared/utils/format";
import { StageDialog } from "../components/StageDialog";
import { TemplateEditorDialog } from "../components/TemplateEditorDialog";
import { entryLabel } from "../templateModel";

/** /c/:company/settings/stages: custom sub-stages and the stage templates jobs pick from (H01). */
export default function StagesPage() {
  const { slug } = useCompany();
  const confirm = useConfirm();
  const setActive = useSetStageActive(slug);
  const allStages = useAllStages(slug);
  const allTemplates = useAllTemplates(slug);
  // A new stage joins the default template on the server; with no default there is nowhere for it
  // to go, so say what to do next (U23 review L2).
  const needsTemplate =
    (allStages.data ?? []).some((s) => s.active) &&
    allTemplates.data !== undefined &&
    !allTemplates.data.some((t) => t.isDefault);
  const [stageDialog, setStageDialog] = useState<{ stage?: StageRow } | null>(null);
  const [templateDialog, setTemplateDialog] = useState<{ template?: TemplateRow } | null>(null);

  const names = useMemo(
    () => Object.fromEntries((allStages.data ?? []).map((s) => [s.key, s.name])),
    [allStages.data],
  );

  const toggle = async (stage: StageRow) => {
    if (stage.active) {
      const ok = await confirm({
        title: `Deactivate "${stage.name}"?`,
        body: "It disappears from the board and the stage pickers. A stage that still has candidates in it cannot be deactivated: move them first.",
        confirmLabel: "Deactivate",
        tone: "danger",
      });
      if (!ok) return;
    }
    try {
      await setActive.mutateAsync({ id: stage.id, active: !stage.active });
      toast.success(stage.active ? "Stage deactivated" : "Stage reactivated");
    } catch (e) {
      toastApiError(e);
    }
  };

  const stageColumns: ColumnDef<StageRow>[] = [
    { key: "name", header: "Stage", sortable: true, searchable: true, render: (r) => r.name },
    {
      key: "candidateLabel",
      header: "Candidate sees",
      sortable: true,
      searchable: true,
      render: (r) => r.candidateLabel,
    },
    { key: "position", header: "Order", sortable: true, width: 90, render: (r) => r.position },
    {
      key: "active",
      header: "Status",
      sortable: true,
      width: 130,
      filter: {
        type: "enum",
        options: [
          { value: "true", label: "Active" },
          { value: "false", label: "Inactive" },
        ],
      },
      render: (r) => <StatusBadge kind="active" value={r.active ? "active" : "inactive"} />,
    },
    {
      key: "openApplications",
      header: "Open applications",
      width: 150,
      render: (r) => r.openApplications,
    },
    { key: "templates", header: "In templates", width: 120, render: (r) => r.templates },
    {
      key: "actions",
      header: "Actions",
      width: 200,
      render: (r) => (
        <span className="flex gap-1">
          <Button size="small" variant="text" onClick={() => setStageDialog({ stage: r })}>
            Edit<span className="sr-only"> {r.name}</span>
          </Button>
          <Button size="small" variant="text" onClick={() => void toggle(r)}>
            {r.active ? "Deactivate" : "Reactivate"}
            <span className="sr-only"> {r.name}</span>
          </Button>
        </span>
      ),
    },
  ];

  const templateColumns: ColumnDef<TemplateRow>[] = [
    {
      key: "name",
      header: "Template",
      sortable: true,
      searchable: true,
      render: (r) => (
        <span>
          {r.name}
          {r.isDefault ? (
            <span className="ml-2">
              <ToneChip tone="neutral" label="Default" />
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "entries",
      header: "Stages",
      render: (r) => (
        <span>
          {r.entries.map((k) => entryLabel(k, names)).join(" → ")}
          {(r.postHireSteps ?? []).map((step) => (
            <span key={step.key} className="ml-2 inline-flex items-center gap-1">
              <span className="text-ink-3">· after Hired: {step.label}</span>
              <ToneChip tone="warning" label="Under development" />
            </span>
          ))}
        </span>
      ),
    },
    { key: "jobsUsing", header: "Jobs using it", width: 130, render: (r) => r.jobsUsing },
    {
      key: "createdAt",
      header: "Created",
      sortable: true,
      width: 170,
      render: (r) => formatDateTime(r.createdAt),
    },
    {
      key: "actions",
      header: "Actions",
      width: 100,
      render: (r) => (
        <Button size="small" variant="text" onClick={() => setTemplateDialog({ template: r })}>
          Edit<span className="sr-only"> {r.name}</span>
        </Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Pipeline stages"
        subtitle="Your own sub-stages between Applied and Interview, and the templates a job can pick."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outlined"
              startIcon={<Icon name="Plus" size={15} decorative />}
              onClick={() => setTemplateDialog({})}
            >
              New template
            </Button>
            <Button
              variant="contained"
              startIcon={<Icon name="Plus" size={15} decorative />}
              onClick={() => setStageDialog({})}
            >
              New stage
            </Button>
          </div>
        }
      />
      <section aria-labelledby="stages-h" className="mb-6">
        <h2 id="stages-h" className="mb-2 text-base font-semibold">
          Custom stages
        </h2>
        {needsTemplate ? (
          <p role="note" className="mb-2 mt-0 flex items-center gap-1 text-sm text-ink-2">
            <Icon name="Info" size={14} decorative />
            No template is the default yet, so new stages reach no job. Mark a template below as the
            default.
          </p>
        ) : null}
        <DataTable<StageRow>
          id="stages"
          label="Custom stages"
          endpoint="/stages"
          columns={stageColumns}
          getRowId={(r) => r.id}
          searchPlaceholder="Search stages"
          defaultSort="position"
          density="compact"
          emptyMessage={{
            noData: "No custom stages yet. Add one to place it between Applied and Interview",
            noMatch: "No stages match your filters",
          }}
        />
      </section>
      <section aria-labelledby="templates-h">
        <h2 id="templates-h" className="mb-2 text-base font-semibold">
          Stage templates
        </h2>
        <DataTable<TemplateRow>
          id="stage-templates"
          label="Stage templates"
          endpoint="/stage-templates"
          columns={templateColumns}
          getRowId={(r) => r.id}
          searchPlaceholder="Search templates"
          defaultSort="name"
          density="compact"
          emptyMessage={{
            noData: "No templates yet. Jobs then use Applied, Screening and Shortlisted only",
            noMatch: "No templates match your filters",
          }}
        />
      </section>
      <StageDialog
        company={slug}
        stage={stageDialog?.stage}
        open={stageDialog !== null}
        onClose={() => setStageDialog(null)}
      />
      <TemplateEditorDialog
        company={slug}
        template={templateDialog?.template}
        open={templateDialog !== null}
        onClose={() => setTemplateDialog(null)}
      />
    </>
  );
}

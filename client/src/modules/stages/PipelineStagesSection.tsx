import { Alert } from "@mui/material";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import type { JobDetail } from "@/api/hooks/jobs";
import { useAllTemplates, usePipelineColumns, useSetJobStageTemplate } from "@/api/hooks/stages";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { usePermission } from "@/shared/auth";

/**
 * Tab 6, "Pipeline stages": which stage template this job's kanban follows (H01). "Company default"
 * stores no template. Changing it is refused by the server while open applications sit in a custom
 * stage the new template lacks; the message says so. The columns below are the job's real pipeline.
 */
export default function PipelineStagesSection({
  company,
  jobId,
  job,
  readOnly,
}: JobBuilderSectionProps) {
  const detail = job as JobDetail;
  const canEdit = usePermission("jobs.create") && !readOnly;
  const templates = useAllTemplates(company);
  const columns = usePipelineColumns(company, jobId);
  const set = useSetJobStageTemplate(company, jobId);

  const rows = templates.data ?? [];
  const current = detail.stageTemplateId ?? "";
  const defaultName = rows.find((t) => t.isDefault)?.name;

  const pick = async (value: string) => {
    try {
      await set.mutateAsync({ stageTemplateId: value === "" ? null : value });
      toast.success(value === "" ? "Using the company default" : "Stage template chosen");
    } catch (e) {
      toastApiError(e, "Could not change the stage template");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <label htmlFor="job-stage-template" className="flex flex-col gap-1 text-sm font-medium">
        Stage template
        <select
          id="job-stage-template"
          value={current}
          disabled={!canEdit || set.isPending || templates.isPending}
          onChange={(e) => void pick(e.target.value)}
          className="h-9 max-w-md rounded-ui border border-line-strong bg-surface px-2 font-normal"
        >
          <option value="">
            {defaultName
              ? `Company default (${defaultName})`
              : "Company default (core stages only)"}
          </option>
          {rows.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </select>
        <span className="text-xs font-normal text-ink-3">
          The kanban board shows these stages between Applied and Interview. Templates are managed
          under Setup, Pipeline stages.
        </span>
      </label>
      {templates.isError ? (
        <Alert severity="error" role="alert">
          The stage templates could not be loaded.
        </Alert>
      ) : null}
      {columns.data ? (
        <div>
          <p className="m-0 mb-1 text-sm font-medium">Columns on this job&apos;s board</p>
          <ol aria-label="Pipeline columns" className="m-0 flex list-none flex-wrap gap-1 p-0">
            {columns.data.columns.map((c) => (
              <li
                key={c.stage}
                className="rounded-ui border border-line bg-surface-2 px-2 py-0.5 text-sm"
              >
                {c.label}
                {c.kind === "custom" ? (
                  <span className="ml-1 text-xs text-ink-3">(custom)</span>
                ) : null}
                {c.movable ? null : <span className="ml-1 text-xs text-ink-3">(read-only)</span>}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </div>
  );
}

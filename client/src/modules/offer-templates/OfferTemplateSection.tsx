import { Alert } from "@mui/material";
import { Link } from "react-router";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import {
  useJobOfferTemplate,
  useOfferTemplateOptions,
  useSetJobOfferTemplate,
} from "@/api/hooks/offers";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { usePermission } from "@/shared/auth";
import { PreviewButton } from "./components/PreviewButton";

/**
 * Tab 6, offer template: pick the Word template this job's offer letters are made from, and preview
 * it with sample data. The job stores the template it picked; letters use the newest version of
 * that name when they are made (AS-20). Team only.
 */
export default function OfferTemplateSection({ company, jobId, readOnly }: JobBuilderSectionProps) {
  const canManage = usePermission("offer_templates.manage");
  const choice = useJobOfferTemplate(company, jobId);
  const options = useOfferTemplateOptions(company, canManage && !readOnly);
  const set = useSetJobOfferTemplate(company, jobId);
  const canChoose = canManage && !readOnly;

  if (choice.isPending) return <p role="status">Loading the offer template…</p>;
  if (choice.isError || !choice.data) {
    return (
      <Alert severity="error" role="alert">
        {normalizeError(choice.error).detail || "The offer template could not be loaded."}
      </Alert>
    );
  }
  const { template, effective } = choice.data;

  const pick = async (value: string) => {
    try {
      await set.mutateAsync(value === "" ? null : value);
      toast.success(value === "" ? "Offer template cleared" : "Offer template chosen");
    } catch (e) {
      toastApiError(e, "Could not choose that template");
    }
  };

  const rows = options.data ?? [];
  const known = template
    ? rows.some((r) => r.name.toLowerCase() === template.name.toLowerCase())
    : true;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        {canChoose ? (
          <label htmlFor="job-offer-template" className="flex flex-col gap-1 text-sm font-medium">
            Offer letter template
            <select
              id="job-offer-template"
              value={
                template
                  ? (rows.find((r) => r.name.toLowerCase() === template.name.toLowerCase())?.id ??
                    template.id)
                  : ""
              }
              disabled={set.isPending}
              onChange={(e) => void pick(e.target.value)}
              aria-describedby="job-offer-template-hint"
              className="max-w-md h-10 rounded-ui border border-line-strong bg-surface px-3 font-normal text-ink-1"
            >
              <option value="">No template chosen</option>
              {!known && template ? <option value={template.id}>{template.name}</option> : null}
              {rows.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                  {r.isDraftSeed ? " (draft placeholder)" : ""} · v{r.version}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <>
            <span className="text-sm font-medium">Offer letter template</span>
            <p className="text-sm">{template ? template.name : "No template chosen."}</p>
          </>
        )}
        <span id="job-offer-template-hint" className="text-sm text-ink-3">
          A job cannot be sent for review without one. Letters use the newest version of the
          template at the time they are made.
        </span>
      </div>

      {template && !effective ? (
        <Alert severity="error" role="alert">
          The chosen template no longer passes its checks, so no letter can be made from it. Upload
          a corrected version in Offer letter templates.
        </Alert>
      ) : null}
      {effective ? (
        <p className="text-sm">
          Letters will use <strong>{effective.name}</strong>, version {effective.version}.
        </p>
      ) : null}
      {effective?.isDraftSeed ? (
        <Alert severity="warning">
          This is the draft placeholder letter. Replace it with your real letter before offers are
          sent.
        </Alert>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        {effective && canManage ? (
          <PreviewButton
            company={company}
            templateId={effective.id}
            templateName={effective.name}
          />
        ) : null}
        {canManage ? (
          <Link
            to={`/c/${company}/settings/offer-templates`}
            className="text-sm underline underline-offset-2"
          >
            Manage offer letter templates
          </Link>
        ) : null}
      </div>
    </div>
  );
}

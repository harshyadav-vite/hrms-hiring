import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import { useCheckOfferTemplate, useOfferTemplate, type CheckResult } from "@/api/hooks/offers";
import { ToneChip } from "@/shared/components/chips";
import { Icon } from "@/shared/components/feedback";
import { formatDateTime } from "@/shared/utils/format";
import { CheckFindings } from "./CheckFindings";
import { PreviewButton } from "./PreviewButton";

export interface TemplateDetailDialogProps {
  company: string;
  templateId: string;
  canManage: boolean;
  onClose(): void;
  onUploadVersion(name: string): void;
}

/** One template: its versions, the checks (run again on demand), a preview and the Word file. */
export function TemplateDetailDialog({
  company,
  templateId,
  canManage,
  onClose,
  onUploadVersion,
}: TemplateDetailDialogProps) {
  const titleId = useId();
  const detail = useOfferTemplate(company, templateId);
  const check = useCheckOfferTemplate(company);
  const [result, setResult] = useState<CheckResult | null>(null);
  const row = detail.data;

  const runCheck = async () => {
    try {
      const r = await check.mutateAsync(templateId);
      setResult(r);
      if (r.passed) toast.success("The template passes every check");
    } catch (e) {
      toastApiError(e, "The checks could not be run");
    }
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" aria-labelledby={titleId}>
      <DialogTitle id={titleId}>{row ? row.name : "Offer letter template"}</DialogTitle>
      <DialogContent className="flex flex-col gap-4">
        {detail.isPending ? (
          <p role="status" className="text-sm text-ink-3">
            Loading the template…
          </p>
        ) : null}
        {detail.isError ? (
          <Alert severity="error" role="alert">
            The template could not be loaded.
          </Alert>
        ) : null}
        {row ? (
          <>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span>
                Version {row.version} of {row.versionCount}
              </span>
              {row.isDraftSeed ? (
                <ToneChip tone="warning" label="Draft placeholder: replace before use" />
              ) : null}
              <ToneChip
                tone={row.salaryCheckPassed ? "success" : "danger"}
                label={row.salaryCheckPassed ? "Passed the checks" : "Did not pass the checks"}
              />
              <span className="text-ink-3">
                {row.fileName} · updated {formatDateTime(row.updatedAt)}
              </span>
            </div>
            <div>
              <h3 className="mb-1 text-sm font-semibold">Merge fields used</h3>
              {row.mergeFields.length === 0 ? (
                <p className="text-sm text-ink-3">None.</p>
              ) : (
                <p className="font-mono text-sm">{row.mergeFields.join(", ")}</p>
              )}
            </div>
            <div>
              <h3 className="mb-1 text-sm font-semibold">Versions</h3>
              <ul className="text-sm" aria-label="Versions">
                {(row.versions ?? []).map((v) => (
                  <li key={v.id}>
                    Version {v.version} · {formatDateTime(v.createdAt)}
                    {v.isDraftSeed ? " · draft placeholder" : ""}
                    {v.salaryCheckPassed ? "" : " · did not pass the checks"}
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-sm text-ink-3">
                Letters use the newest version at the time they are made; letters already made keep
                the version they used.
              </p>
            </div>
            {result ? (
              result.passed ? (
                <Alert severity="success">Checked just now: the template passes every check.</Alert>
              ) : (
                <CheckFindings
                  unsafe={result.unsafe}
                  unknownFields={result.unknownFields}
                  lines={result.lines}
                />
              )
            ) : null}
          </>
        ) : null}
      </DialogContent>
      <DialogActions className="flex-wrap gap-2">
        {row ? (
          <>
            <Button
              variant="text"
              startIcon={<Icon name="Download" size={15} decorative />}
              onClick={() =>
                void downloadCompanyDocument(company, row.documentId).catch((e: unknown) =>
                  toastApiError(e, "Could not download the file"),
                )
              }
            >
              Download Word file
            </Button>
            {canManage ? (
              <>
                <Button
                  variant="outlined"
                  onClick={() => void runCheck()}
                  disabled={check.isPending}
                >
                  {check.isPending ? "Checking…" : "Run the checks again"}
                </Button>
                <PreviewButton company={company} templateId={row.id} templateName={row.name} />
                <Button variant="outlined" onClick={() => onUploadVersion(row.name)}>
                  Upload a new version
                </Button>
              </>
            ) : null}
          </>
        ) : null}
        <Button variant="contained" onClick={onClose}>
          Close
        </Button>
      </DialogActions>
    </Dialog>
  );
}

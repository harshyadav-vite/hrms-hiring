import Button from "@mui/material/Button";
import { useState } from "react";
import { downloadImportTemplate, type ImportScope } from "@/api/hooks/imports";
import { toastApiError } from "@/api/errors";
import { useCurrentCompany } from "@/shared/auth";
import { Icon } from "@/shared/components/feedback";
import "../data-table/data-table.css";

export interface TemplateDownloadLinkProps {
  entity: string;
  scope?: ImportScope;
  /** Defaults to the :company route param. */
  company?: string;
  label?: string;
}

/** "Download template": the server builds the .xlsx from the same schema as the form (header, example row, Columns sheet). */
export function TemplateDownloadLink({
  entity,
  scope = "company",
  company,
  label = "Download template",
}: TemplateDownloadLinkProps) {
  const routeCompany = useCurrentCompany()?.slug;
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await downloadImportTemplate({ entity, scope, company: company ?? routeCompany });
    } catch (e) {
      toastApiError(e, "Could not download the template");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button
      variant="text"
      disabled={busy}
      startIcon={<Icon name="Download" size={14} decorative />}
      onClick={() => void go()}
    >
      {busy ? "Preparing…" : label}
    </Button>
  );
}

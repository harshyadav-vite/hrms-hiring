import { Download } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";
import { downloadImportTemplate, type ImportScope } from "@/api/hooks/imports";
import { toastApiError } from "@/api/errors";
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
  const routeCompany = useParams().company;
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
    <button type="button" className="dt-btn dt-btn--link" disabled={busy} onClick={() => void go()}>
      <Download size={14} aria-hidden="true" />
      {busy ? "Preparing…" : label}
    </button>
  );
}

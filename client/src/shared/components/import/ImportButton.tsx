import { Upload } from "lucide-react";
import { useState } from "react";
import type { CommitResponse, ImportScope } from "@/api/hooks/imports";
import "../data-table/data-table.css";
import { ImportDialog } from "./ImportDialog";

export interface ImportButtonProps {
  entity: string;
  scope?: ImportScope;
  /** Dialog title, e.g. "Import departments". Default: "Import <entity>". */
  title?: string;
  label?: string;
  company?: string;
  onCommitted?(result: CommitResponse): void;
}

/** Sits next to "New X" on every create screen; opens the 5-step ImportDialog. */
export function ImportButton({
  entity,
  scope = "company",
  title,
  label = "Import",
  company,
  onCommitted,
}: ImportButtonProps) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="dt-btn" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <Upload size={15} aria-hidden="true" />
        {label}
      </button>
      <ImportDialog
        open={open}
        onClose={() => setOpen(false)}
        entity={entity}
        scope={scope}
        title={title ?? `Import ${entity.replace(/[-_]+/g, " ")}`}
        {...(company ? { company } : {})}
        {...(onCommitted ? { onCommitted } : {})}
      />
    </>
  );
}

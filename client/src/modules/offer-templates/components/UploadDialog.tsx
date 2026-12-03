import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import { useMergeFields, useUploadOfferTemplate } from "@/api/hooks/offers";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { CheckFindings, type FindingsProps } from "./CheckFindings";

export interface UploadDialogProps {
  company: string;
  open: boolean;
  /** Pre-fills the name: uploading under an existing name makes its next version. */
  defaultName?: string;
  onClose(): void;
}

/** Upload a .docx. A refusal shows the checks' findings (salary lines, fields, unsafe parts). */
export function UploadDialog({ company, open, defaultName = "", onClose }: UploadDialogProps) {
  const titleId = useId();
  const upload = useUploadOfferTemplate(company);
  const fields = useMergeFields(company);
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [findings, setFindings] = useState<FindingsProps>({});
  const [message, setMessage] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setName(defaultName);
      setFile(null);
      setFindings({});
      setMessage(null);
      setNameError(null);
    }
  }, [open, defaultName]);

  const submit = async () => {
    if (!file) {
      setMessage("Choose a Word (.docx) file.");
      return;
    }
    setMessage(null);
    setFindings({});
    setNameError(null);
    try {
      const row = await upload.mutateAsync({ file, name });
      toast.success(
        row.version > 1 ? `Saved as version ${row.version} of ${row.name}` : `Uploaded ${row.name}`,
      );
      onClose();
    } catch (e) {
      const err = normalizeError(e);
      if (err.code === "SALARY_WORDS_FOUND") {
        setFindings({ lines: err.fieldErrors.lines ?? [] });
        setMessage(err.detail);
      } else if (err.code === "UNKNOWN_MERGE_FIELD") {
        setFindings({ unknownFields: err.fieldErrors.mergeFields ?? [] });
        setMessage(null);
      } else if (err.code === "DOCX_UNSAFE") {
        setFindings({ unsafe: err.detail });
      } else if (err.fieldErrors.name?.length) {
        setNameError(err.fieldErrors.name.join(" "));
      } else {
        setMessage(err.detail || err.title);
      }
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Upload offer letter template</DialogTitle>
      <DialogContent className="flex flex-col gap-4">
        <p className="text-sm">
          A Word (.docx) file, up to 10 MB. Write merge fields like{" "}
          <code className="font-mono">{"{{ candidate_name }}"}</code>. The letter must not state
          salary or allowances: the file is checked and refused if it does.
        </p>
        {fields.data ? (
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Merge fields you can use</summary>
            <ul className="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
              {fields.data.map((f) => (
                <li key={f.name}>
                  <code className="font-mono">{`{{ ${f.name} }}`}</code>
                  <span className="opacity-70"> — {f.description}</span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        <div className="flex flex-col gap-1">
          <label htmlFor="template-name" className="flex flex-col gap-1 text-sm font-medium">
            Template name
            <input
              id="template-name"
              aria-label="Template name"
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
              aria-describedby="template-name-hint"
              aria-invalid={nameError ? true : undefined}
              className="rounded border border-[var(--color-border,#b8bec9)] px-3 py-2 font-normal"
            />
          </label>
          <span id="template-name-hint" className="text-sm opacity-70">
            Leave blank to use the file name. A new upload under an existing name becomes its next
            version; letters already made keep the version they used.
          </span>
          {nameError ? (
            <span role="alert" className="text-sm text-[var(--color-danger,#b02020)]">
              {nameError}
            </span>
          ) : null}
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="template-file" className="flex flex-col gap-1 text-sm font-medium">
            Word file
            <input
              id="template-file"
              aria-label="Word file"
              ref={input}
              type="file"
              accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="font-normal"
            />
          </label>
        </div>
        {message ? (
          <Alert severity="error" role="alert">
            {message}
          </Alert>
        ) : null}
        <CheckFindings {...findings} />
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button
          variant="contained"
          onClick={() => void submit()}
          disabled={upload.isPending || !file}
        >
          {upload.isPending ? "Checking and saving…" : "Upload"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

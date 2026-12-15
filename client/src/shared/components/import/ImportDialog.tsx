import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import { useCallback, useEffect, useId, useMemo, useRef, useState, type DragEvent } from "react";
import { newIdempotencyKey } from "@/api/client";
import { useCurrentCompany } from "@/shared/auth";
import { toastApiError } from "@/api/errors";
import {
  useCommitImport,
  useImportSchema,
  useParseImport,
  useValidateImport,
  type CommitResponse,
  type ImportColumn,
  type ImportScope,
  type ParsedFile,
} from "@/api/hooks/imports";
import { formatNumber } from "@/shared/utils/format";
import { writeSheet } from "@/shared/utils/sheet";
import "../data-table/data-table.css";
import {
  applyMapping,
  autoMap,
  buildPreview,
  checkFile,
  checksumOf,
  errorReport,
  mappingIsComplete,
  numberInTextColumnErrors,
  MAX_FILE_BYTES,
  missingRequired,
  unmappedHeaders,
  validateRows,
  type Mapping,
  type PreviewRow,
} from "./importModel";
import { TemplateDownloadLink } from "./TemplateDownloadLink";

export interface ImportDialogProps {
  open: boolean;
  onClose(): void;
  entity: string;
  scope: ImportScope;
  title: string;
  onCommitted?(result: CommitResponse): void;
  /** Extra (not in CONTRACTS): company slug when not inside a /c/:company route. */
  company?: string;
}

type Step = "upload" | "map" | "checking" | "preview" | "committing" | "result";

const STEPS = ["Upload", "Map columns", "Validate", "Preview", "Import"] as const;
const STEP_NUMBER: Record<Step, number> = {
  upload: 1,
  map: 2,
  checking: 3,
  preview: 4,
  committing: 5,
  result: 5,
};
const PREVIEW_LIMIT = 500;

/**
 * Five steps (frontend guide): upload -> map columns (skipped when everything matches) -> validate
 * (client checks, then the server's) -> preview with per-row errors -> commit the valid rows. Inserts only.
 */
export function ImportDialog({
  open,
  onClose,
  entity,
  scope,
  title,
  onCommitted,
  company,
}: ImportDialogProps) {
  const routeCompany = useCurrentCompany()?.slug;
  const target = useMemo(
    () => ({ entity, scope, company: company ?? routeCompany }),
    [entity, scope, company, routeCompany],
  );
  const schemaQ = useImportSchema(target, open);
  const parse = useParseImport(target);
  const validate = useValidateImport(target);
  const commit = useCommitImport(target);

  const [step, setStep] = useState<Step>("upload");
  const [file, setFile] = useState<File | null>(null);
  const [parsed, setParsed] = useState<ParsedFile | null>(null);
  const [mapping, setMapping] = useState<Mapping>({});
  const [preview, setPreview] = useState<PreviewRow[]>([]);
  const [batchId, setBatchId] = useState("");
  const [excluded, setExcluded] = useState<ReadonlySet<number>>(new Set());
  const [result, setResult] = useState<CommitResponse | null>(null);
  const [problem, setProblem] = useState("");
  const commitKey = useRef<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const titleId = useId();

  const schema = schemaQ.data;
  const columns: ImportColumn[] = useMemo(() => schema?.columns ?? [], [schema]);
  const busy =
    parse.isPending ||
    validate.isPending ||
    commit.isPending ||
    step === "checking" ||
    step === "committing";

  const reset = useCallback(() => {
    setStep("upload");
    setFile(null);
    setParsed(null);
    setMapping({});
    setPreview([]);
    setBatchId("");
    setExcluded(new Set());
    setResult(null);
    setProblem("");
    commitKey.current = null;
  }, []);

  useEffect(() => {
    if (!open) reset();
  }, [open, reset]);

  // Move focus to the step heading so screen-reader users hear where they are.
  useEffect(() => {
    if (open) headingRef.current?.focus();
  }, [step, open]);

  const close = () => {
    if (!busy) onClose();
  };

  // ---- step 1: upload and server parse ----
  const handleFile = async (f: File) => {
    setProblem("");
    const bad = checkFile(f);
    if (bad) return setProblem(bad);
    if (!schema)
      return setProblem("The import columns have not loaded yet. Try again in a moment.");
    setFile(f);
    try {
      const p = await parse.mutateAsync(f);
      if (p.rows.length === 0) return setProblem("No data rows were found in that file.");
      if (p.rows.length > schema.maxRows) {
        return setProblem(
          `That file has ${formatNumber(p.rows.length)} rows; the limit is ${formatNumber(schema.maxRows)} per import.`,
        );
      }
      setParsed(p);
      const m = autoMap(columns, p.headers);
      setMapping(m);
      if (mappingIsComplete(columns, p.headers, m)) await runChecks(p, m, f);
      else setStep("map");
    } catch (e) {
      toastApiError(e, "Could not read that file");
      setProblem(
        "The server could not read that file. Check it is a real .xlsx, .xls or .csv with a header row.",
      );
    }
  };

  // ---- step 3: client validation then server validation ----
  const runChecks = async (p: ParsedFile, m: Mapping, f: File | null = file) => {
    if (!schema || !f) return;
    setStep("checking");
    setProblem("");
    const client = validateRows(
      schema,
      applyMapping(columns, m, p.rows),
      numberInTextColumnErrors(columns, m, p.rows),
    );
    try {
      const res = await validate.mutateAsync({
        filename: f.name,
        checksum: await checksumOf(f),
        rows: client.rows,
      });
      const rows = buildPreview(client.rows, client.errors, res.rows);
      setPreview(rows);
      setBatchId(res.batchId);
      setExcluded(new Set());
      setStep("preview");
    } catch (e) {
      toastApiError(e, "Could not check the rows");
      setProblem("The rows could not be checked. Try again.");
      setStep(mappingIsComplete(columns, p.headers, m) ? "upload" : "map");
    }
  };

  // ---- step 5: commit the valid, ticked rows ----
  const validRows = preview.filter((r) => r.status === "valid");
  const toImport = validRows.filter((r) => !excluded.has(r.index));
  const counts = {
    valid: validRows.length,
    invalid: preview.filter((r) => r.status === "invalid").length,
    duplicate: preview.filter((r) => r.status === "duplicate").length,
  };

  // Changing which rows are ticked (or loading another file) is a different commit: new key.
  useEffect(() => {
    commitKey.current = null;
  }, [batchId, excluded]);

  const doCommit = async () => {
    if (toImport.length === 0 || commit.isPending) return;
    commitKey.current ??= newIdempotencyKey();
    setStep("committing");
    try {
      const res = await commit.mutateAsync({
        batchId,
        rowIndexes: toImport.map((r) => r.index),
        idempotencyKey: commitKey.current,
      });
      setResult(res);
      setStep("result");
      onCommitted?.(res);
    } catch (e) {
      toastApiError(e, "The import failed");
      setStep("preview"); // same key is reused if the user presses Import again
    }
  };

  const downloadReport = () => {
    if (!parsed) return;
    const extra = new Map<number, string>();
    for (const r of result?.rows ?? []) {
      if (r.status === "failed" && r.errors) {
        extra.set(
          r.index,
          Object.entries(r.errors)
            .map(([k, v]) => `${k}: ${v.join(" ")}`)
            .join(" | "),
        );
      }
    }
    const rep = errorReport(parsed, preview, columns, extra);
    writeSheet(rep.rows, rep.columns, `${entity}_import_errors.xlsx`);
  };

  const stepNo = STEP_NUMBER[step];

  return (
    <Dialog open={open} onClose={close} aria-labelledby={titleId} maxWidth="md" fullWidth>
      <DialogTitle component="div" id={`${titleId}-wrap`} sx={{ pb: 1 }}>
        <h2 id={titleId} style={{ margin: 0, fontSize: 16 }}>
          {title}
        </h2>
        <ol
          aria-label="Import progress"
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 12,
            listStyle: "none",
            margin: "8px 0 0",
            padding: 0,
            fontSize: 14,
          }}
        >
          {STEPS.map((label, i) => (
            <li
              key={label}
              aria-current={i + 1 === stepNo ? "step" : undefined}
              style={{
                fontWeight: i + 1 === stepNo ? 700 : 400,
                color: i + 1 <= stepNo ? "var(--ink-1)" : "var(--ink-3)",
              }}
            >
              {i + 1}. {label}
              {i + 1 < stepNo && <span className="sr-only"> (done)</span>}
            </li>
          ))}
        </ol>
        <div role="status" className="sr-only">
          Step {stepNo} of {STEPS.length}: {STEPS[stepNo - 1]}
        </div>
      </DialogTitle>

      <DialogContent dividers sx={{ fontSize: 14 }}>
        {schemaQ.isError && (
          <p role="alert">Could not load the import columns. Close this dialog and try again.</p>
        )}
        {problem && (
          <p role="alert" style={{ color: "var(--danger)", margin: "0 0 8px" }}>
            {problem}
          </p>
        )}

        {step === "upload" && (
          <UploadStep
            headingRef={headingRef}
            entity={entity}
            scope={scope}
            company={target.company}
            disabled={parse.isPending || !schema}
            pending={parse.isPending}
            fileName={file?.name}
            onFile={(f) => void handleFile(f)}
          />
        )}

        {step === "map" && parsed && (
          <MapStep
            headingRef={headingRef}
            columns={columns}
            headers={parsed.headers}
            mapping={mapping}
            onChange={setMapping}
          />
        )}

        {step === "checking" && (
          <div>
            <h3
              ref={headingRef}
              tabIndex={-1}
              style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
            >
              Checking {formatNumber(parsed?.rows.length ?? 0)} rows…
            </h3>
            <p role="status">Nothing is saved yet.</p>
          </div>
        )}

        {step === "preview" && (
          <PreviewStep
            headingRef={headingRef}
            columns={columns}
            preview={preview}
            counts={counts}
            excluded={excluded}
            onToggle={(index) =>
              setExcluded((cur) => {
                const next = new Set(cur);
                if (next.has(index)) next.delete(index);
                else next.add(index);
                return next;
              })
            }
            selected={toImport.length}
          />
        )}

        {step === "committing" && (
          <div>
            <h3
              ref={headingRef}
              tabIndex={-1}
              style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
            >
              Importing {formatNumber(toImport.length)} rows…
            </h3>
            <p role="status">Please keep this window open.</p>
          </div>
        )}

        {step === "result" && result && (
          <div>
            <h3
              ref={headingRef}
              tabIndex={-1}
              style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
            >
              {formatNumber(result.created)} created, {formatNumber(result.skippedDuplicate)}{" "}
              skipped as duplicates, {formatNumber(result.failed)} failed
            </h3>
            <p>
              {result.created === 0 && result.skippedDuplicate > 0 && result.failed === 0
                ? "Every row already exists, so nothing new was created."
                : "Import never changes rows that already exist."}
            </p>
            {result.failed > 0 && (
              <p>
                Download the error report, fix the rows and upload it again; rows that were created
                will not be created twice.
              </p>
            )}
          </div>
        )}
      </DialogContent>

      <DialogActions>
        {step === "map" && (
          <>
            <Button variant="outlined" onClick={reset}>
              Back
            </Button>
            <Button
              variant="contained"
              disabled={!parsed || missingRequired(columns, mapping).length > 0}
              onClick={() => parsed && void runChecks(parsed, mapping)}
            >
              Check rows
            </Button>
          </>
        )}
        {step === "preview" && (
          <>
            <Button variant="outlined" onClick={reset}>
              Start over
            </Button>
            {(counts.invalid > 0 || counts.duplicate > 0) && (
              <Button variant="outlined" onClick={downloadReport}>
                Download error report
              </Button>
            )}
            <Button
              variant="contained"
              disabled={toImport.length === 0}
              onClick={() => void doCommit()}
            >
              Import {formatNumber(toImport.length)} valid {toImport.length === 1 ? "row" : "rows"}
            </Button>
          </>
        )}
        {step === "result" && result && (
          <>
            {(result.failed > 0 || counts.invalid > 0 || counts.duplicate > 0) && (
              <Button variant="outlined" onClick={downloadReport}>
                Download error report
              </Button>
            )}
            <Button variant="contained" onClick={onClose}>
              Done
            </Button>
          </>
        )}
        {(step === "upload" || step === "checking" || step === "committing") && (
          <Button variant="outlined" disabled={busy} onClick={close}>
            Cancel
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------------------------

function UploadStep({
  headingRef,
  entity,
  scope,
  company,
  disabled,
  pending,
  fileName,
  onFile,
}: {
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  entity: string;
  scope: ImportScope;
  company: string | undefined;
  disabled: boolean;
  pending: boolean;
  fileName: string | undefined;
  onFile(f: File): void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setOver(false);
    const f = e.dataTransfer.files[0];
    if (f && !disabled) onFile(f);
  };
  return (
    <div>
      <h3
        ref={headingRef}
        tabIndex={-1}
        style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
      >
        Upload your file
      </h3>
      <p style={{ margin: "0 0 8px" }}>
        Excel (.xlsx, .xls) or CSV, up to {MAX_FILE_BYTES / 1024 / 1024} MB. Rows that already exist
        are skipped, never changed.{" "}
        <TemplateDownloadLink entity={entity} scope={scope} {...(company ? { company } : {})} />
      </p>
      {/* Drag and drop is a pointer shortcut; "Choose file" below is the keyboard and screen-reader path. */}
      {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 8,
          padding: 28,
          border: `2px dashed ${over ? "var(--brand)" : "var(--line-strong)"}`,
          borderRadius: 8,
          background: over ? "var(--surface-2)" : "transparent",
        }}
      >
        <span>{pending ? `Reading ${fileName ?? "file"}…` : "Drag a file here, or"}</span>
        <input
          ref={inputRef}
          type="file"
          hidden
          accept=".xlsx,.xls,.csv"
          aria-label="Choose a file to import"
          data-testid="import-file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) onFile(f);
          }}
        />
        <Button variant="contained" disabled={disabled} onClick={() => inputRef.current?.click()}>
          Choose file
        </Button>
      </div>
    </div>
  );
}

function MapStep({
  headingRef,
  columns,
  headers,
  mapping,
  onChange,
}: {
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  columns: ImportColumn[];
  headers: string[];
  mapping: Mapping;
  onChange(m: Mapping): void;
}) {
  const missing = missingRequired(columns, mapping);
  const spare = unmappedHeaders(headers, mapping);
  return (
    <div>
      <h3
        ref={headingRef}
        tabIndex={-1}
        style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
      >
        Match your columns
      </h3>
      <p style={{ margin: "0 0 8px" }}>
        Some columns in your file did not match by name. Choose which file column holds each field.
        {spare.length > 0 && <> Not used: {spare.join(", ")}.</>}
      </p>
      <table className="dt-table">
        <thead>
          <tr>
            <th scope="col">Field</th>
            <th scope="col">Column in your file</th>
          </tr>
        </thead>
        <tbody>
          {columns.map((c) => (
            <MapRow
              key={c.key}
              column={c}
              headers={headers}
              value={mapping[c.key] ?? ""}
              onPick={(h) => onChange({ ...mapping, [c.key]: h })}
            />
          ))}
        </tbody>
      </table>
      {missing.length > 0 && (
        <p role="alert" style={{ color: "var(--danger)" }}>
          Still needed: {missing.map((c) => c.header).join(", ")}.
        </p>
      )}
    </div>
  );
}

function MapRow({
  column,
  headers,
  value,
  onPick,
}: {
  column: ImportColumn;
  headers: string[];
  value: string;
  onPick(h: string): void;
}) {
  const id = useId();
  return (
    <tr>
      <th scope="row" style={{ fontWeight: 400 }}>
        <span id={id}>
          {column.header}
          {column.required && <span aria-hidden="true"> *</span>}
          {column.required && <span className="sr-only"> (required)</span>}
        </span>
      </th>
      <td>
        <select aria-labelledby={id} value={value} onChange={(e) => onPick(e.target.value)}>
          <option value="">{column.required ? "Choose a column" : "Not in my file"}</option>
          {headers.map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>
      </td>
    </tr>
  );
}

function PreviewStep({
  headingRef,
  columns,
  preview,
  counts,
  excluded,
  onToggle,
  selected,
}: {
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  columns: ImportColumn[];
  preview: PreviewRow[];
  counts: { valid: number; invalid: number; duplicate: number };
  excluded: ReadonlySet<number>;
  onToggle(index: number): void;
  selected: number;
}) {
  const shown = preview.slice(0, PREVIEW_LIMIT);
  return (
    <div>
      <h3
        ref={headingRef}
        tabIndex={-1}
        style={{ margin: "0 0 6px", fontSize: 14, outline: "none" }}
      >
        Review before importing
      </h3>
      <p role="status" style={{ margin: "0 0 8px" }}>
        {formatNumber(counts.valid)} valid, {formatNumber(counts.duplicate)} already exist
        (skipped), {formatNumber(counts.invalid)} with errors. {formatNumber(selected)} will be
        imported. Nothing is saved yet.
        {preview.length > shown.length && (
          <>
            {" "}
            Showing the first {formatNumber(shown.length)} of {formatNumber(preview.length)} rows;
            all valid rows are imported.
          </>
        )}
      </p>
      <div className="dt-scroll" style={{ maxHeight: 340 }}>
        <table className="dt-table">
          <caption className="sr-only">Rows to import</caption>
          <thead>
            <tr>
              <th scope="col" className="dt-col-select">
                <span className="sr-only">Import</span>
              </th>
              <th scope="col">Row</th>
              <th scope="col">Status</th>
              {columns.map((c) => (
                <th key={c.key} scope="col">
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.index}>
                <td className="dt-col-select">
                  <input
                    type="checkbox"
                    aria-label={`Import row ${r.index + 2}`}
                    checked={r.status === "valid" && !excluded.has(r.index)}
                    disabled={r.status !== "valid"}
                    onChange={() => onToggle(r.index)}
                  />
                </td>
                <td>{r.index + 2}</td>
                <td>
                  {r.status === "valid"
                    ? "Valid"
                    : r.status === "duplicate"
                      ? "Already exists"
                      : "Has errors"}
                </td>
                {columns.map((c) => {
                  const errs = r.errors[c.key];
                  const notes = r.warnings[c.key];
                  return (
                    <td key={c.key} style={{ whiteSpace: "normal", verticalAlign: "top" }}>
                      <span
                        style={
                          errs ? { textDecoration: "underline wavy var(--danger)" } : undefined
                        }
                      >
                        {r.values[c.key] || "—"}
                      </span>
                      {errs?.map((m) => (
                        <div key={m} style={{ color: "var(--danger)", fontSize: 12 }}>
                          {m}
                        </div>
                      ))}
                      {notes?.map((m) => (
                        <div key={m} style={{ color: "var(--ink-2)", fontSize: 12 }}>
                          {m}
                        </div>
                      ))}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

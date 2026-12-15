import type { ImportColumn, ImportSchema, ParsedFile, ValidatedRow } from "@/api/hooks/imports";
import { parseDateInput } from "@/shared/utils/format";

// Pure logic of the import flow: column mapping, client-side validation, error report rows.

export const MAX_FILE_BYTES = 5 * 1024 * 1024;
export const ACCEPTED = [".xlsx", ".xls", ".csv"];

export function checkFile(file: File): string | null {
  const ext = file.name.toLowerCase().match(/\.[a-z0-9]+$/)?.[0] ?? "";
  if (!ACCEPTED.includes(ext)) return "Choose an Excel (.xlsx, .xls) or CSV (.csv) file.";
  if (file.size === 0) return "That file is empty.";
  if (file.size > MAX_FILE_BYTES)
    return "That file is larger than 5 MB. Split it into smaller files.";
  return null;
}

/** SHA-256 hex of the file (sent as `checksum` so re-importing the same file creates nothing new). */
export async function checksumOf(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  try {
    const digest = await crypto.subtle.digest("SHA-256", buf);
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
  } catch {
    // Non-secure context: fall back to a simple FNV-1a over the bytes plus the size.
    let h = 0x811c9dc5;
    for (const b of new Uint8Array(buf)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
    return `fnv1a-${h.toString(16)}-${buf.byteLength}`;
  }
}

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "");

/** columnKey -> file header ("" = not mapped). Matches the column's header text or key, ignoring case/punctuation. */
export type Mapping = Record<string, string>;

export function autoMap(columns: ImportColumn[], headers: string[]): Mapping {
  const used = new Set<string>();
  const mapping: Mapping = {};
  for (const c of columns) {
    const hit = headers.find(
      (h) => !used.has(h) && (norm(h) === norm(c.header) || norm(h) === norm(c.key)),
    );
    mapping[c.key] = hit ?? "";
    if (hit) used.add(hit);
  }
  return mapping;
}

export function unmappedHeaders(headers: string[], mapping: Mapping): string[] {
  const used = new Set(Object.values(mapping));
  return headers.filter((h) => h.trim() !== "" && !used.has(h));
}

export function missingRequired(columns: ImportColumn[], mapping: Mapping): ImportColumn[] {
  return columns.filter((c) => c.required && !mapping[c.key]);
}

/** The mapping step is skipped when every required column and every file header matched. */
export function mappingIsComplete(
  columns: ImportColumn[],
  headers: string[],
  mapping: Mapping,
): boolean {
  return (
    missingRequired(columns, mapping).length === 0 && unmappedHeaders(headers, mapping).length === 0
  );
}

export function applyMapping(columns: ImportColumn[], mapping: Mapping, rows: ParsedFile["rows"]) {
  return rows.map((row) =>
    Object.fromEntries(
      columns.map((c) => [
        c.key,
        // A numeric sheet cell arrives as a JSON number, not text.
        (mapping[c.key] ? String(row[mapping[c.key] as string] ?? "") : "").trim(),
      ]),
    ),
  );
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
// Light E.164-ish check; the server (phonenumbers) is authoritative.
const PHONE = /^\+?\d{7,15}$/;

function choiceValues(c: ImportColumn): string[] | null {
  if (!c.choices?.length) return null;
  return c.choices.map((x) => (typeof x === "string" ? x : x.value));
}

/** Validates one cell. Returns the (possibly normalised) value and an error message. */
export function checkCell(c: ImportColumn, raw: string): { value: string; error?: string } {
  const value = raw.trim();
  if (value === "") return c.required ? { value, error: `${c.header} is required.` } : { value };
  switch (c.type) {
    case "email":
      return EMAIL.test(value)
        ? { value }
        : { value, error: `${c.header} must be a valid email address.` };
    case "phone": {
      const compact = value.replace(/[\s()-]/g, "");
      return PHONE.test(compact)
        ? { value }
        : { value, error: `${c.header} must be a phone number such as +91 98765 43210.` };
    }
    case "date":
      return parseDateInput(value)
        ? { value }
        : { value, error: `${c.header} must be a real date as DD-MM-YYYY.` };
    case "number":
      return Number.isFinite(Number(value.replace(/,/g, "")))
        ? { value }
        : { value, error: `${c.header} must be a number.` };
    case "boolean": {
      const v = value.toLowerCase();
      if (["yes", "y", "true", "1"].includes(v)) return { value: "Yes" };
      if (["no", "n", "false", "0"].includes(v)) return { value: "No" };
      return { value, error: `${c.header} must be Yes or No.` };
    }
    case "enum": {
      const choices = choiceValues(c);
      if (!choices) return { value };
      const hit = choices.find((x) => x.toLowerCase() === value.toLowerCase());
      return hit
        ? { value: hit }
        : { value, error: `${c.header} must be one of: ${choices.join(", ")}.` };
    }
    case "relation": {
      const choices = choiceValues(c);
      if (!choices) return { value };
      const hit = choices.find((x) => x.toLowerCase() === value.toLowerCase());
      return hit ? { value: hit } : { value, error: `${c.header} "${value}" does not exist.` };
    }
    default:
      return { value };
  }
}

/**
 * A number in a column that must stay text (an ID with leading zeros) was typed or formatted as a
 * number, so a leading zero is already lost. Catches a column the user mapped by hand, whose header
 * the server could not match. One entry per row, in row order.
 */
export function numberInTextColumnErrors(
  columns: ImportColumn[],
  mapping: Mapping,
  rows: ParsedFile["rows"],
): Array<Record<string, string[]>> {
  return rows.map((row) => {
    const out: Record<string, string[]> = {};
    for (const c of columns) {
      const header = mapping[c.key];
      if (c.asText && header && typeof row[header] === "number") {
        out[c.key] = [`Format the ${c.header} column as text.`];
      }
    }
    return out;
  });
}

export interface ClientCheck {
  rows: Array<Record<string, string>>;
  errors: Array<Record<string, string[]>>;
}

/** Client-side validation of every mapped row against the server schema (before the server's own checks). */
export function validateRows(
  schema: ImportSchema,
  mapped: Array<Record<string, string>>,
  extraErrors: ClientCheck["errors"] = [],
): ClientCheck {
  const errors: ClientCheck["errors"] = [];
  const rows = mapped.map((row, index) => {
    const out: Record<string, string> = {};
    const rowErrors: Record<string, string[]> = { ...(extraErrors[index] ?? {}) };
    for (const c of schema.columns) {
      const r = checkCell(c, row[c.key] ?? "");
      out[c.key] = r.value;
      if (r.error && !rowErrors[c.key]) rowErrors[c.key] = [r.error];
    }
    errors.push(rowErrors);
    return out;
  });
  return { rows, errors };
}

export interface PreviewRow {
  index: number;
  values: Record<string, string>;
  /** Merged client + server messages, by column key. */
  errors: Record<string, string[]>;
  /** Server notes on a row that will still be imported, by column key. */
  warnings: Record<string, string[]>;
  status: "valid" | "invalid" | "duplicate";
}

export function buildPreview(
  rows: Array<Record<string, string>>,
  clientErrors: ClientCheck["errors"],
  server: ValidatedRow[],
): PreviewRow[] {
  const byIndex = new Map(server.map((r) => [r.index, r]));
  return rows.map((values, index) => {
    const client = clientErrors[index] ?? {};
    const srv = byIndex.get(index);
    const errors: Record<string, string[]> = {};
    for (const [k, v] of Object.entries(client)) errors[k] = [...v];
    for (const [k, v] of Object.entries(srv?.errors ?? {}))
      errors[k] = [...(errors[k] ?? []), ...v.filter((m) => !(errors[k] ?? []).includes(m))];
    const invalid = Object.keys(errors).length > 0 || srv?.status === "invalid";
    const status: PreviewRow["status"] = invalid ? "invalid" : (srv?.status ?? "valid");
    return { index, values, errors, warnings: srv?.warnings ?? {}, status };
  });
}

export function errorText(errors: Record<string, string[]>, columns: ImportColumn[]): string {
  const header = new Map(columns.map((c) => [c.key, c.header]));
  return Object.entries(errors)
    .map(([k, msgs]) => `${header.get(k) ?? k}: ${msgs.join(" ")}`)
    .join(" | ");
}

/** Original rows with an extra `_errors` column, ready for writeSheet (so the user can fix and re-upload). */
export function errorReport(
  parsed: ParsedFile,
  preview: PreviewRow[],
  columns: ImportColumn[],
  extra: Map<number, string> = new Map(),
): { rows: Array<Record<string, string>>; columns: Array<{ key: string; header: string }> } {
  const rows = preview
    .map((p) => {
      const original = parsed.rows[p.index] ?? {};
      const err = [extra.get(p.index), errorText(p.errors, columns)].filter(Boolean).join(" | ");
      const dup = p.status === "duplicate" ? "Duplicate: already exists, skipped" : "";
      return { ...original, _errors: [err, dup].filter(Boolean).join(" | ") };
    })
    .filter((r) => r._errors !== "");
  return {
    rows,
    columns: [
      ...parsed.headers.map((h) => ({ key: h, header: h })),
      { key: "_errors", header: "_errors" },
    ],
  };
}

import Papa from "papaparse";
import * as XLSX from "xlsx";
import { saveBlob } from "./download";

// The only module allowed to import xlsx / papaparse (ESLint). Server-side templates and exports are
// the default path; this is for error reports, failure CSVs and previewing a chosen file.

const BOM = String.fromCharCode(0xfeff);
const BOM_RE = new RegExp(`^${BOM}`);

export interface SheetColumn {
  key: string;
  header: string;
}

export type SheetRow = Record<string, unknown>;

export interface SheetData {
  headers: string[];
  rows: Array<Record<string, string>>;
}

/** Formula-injection guard (D10): text that starts with = + - @ tab or CR is prefixed with '. */
export function escapeCell(value: unknown): unknown {
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(value)) return `'${value}`;
  return value;
}

function toAoa(rows: SheetRow[], columns: SheetColumn[]): unknown[][] {
  return [
    columns.map((c) => escapeCell(c.header)),
    ...rows.map((r) => columns.map((c) => escapeCell(r[c.key] ?? ""))),
  ];
}

/** Builds the file bytes; the type follows the extension of `filename` (.csv or .xlsx). */
export function buildSheetBlob(rows: SheetRow[], columns: SheetColumn[], filename: string): Blob {
  const aoa = toAoa(rows, columns);
  if (/\.csv$/i.test(filename)) {
    // BOM so Excel opens UTF-8 (₹, names) correctly.
    return new Blob([BOM, Papa.unparse(aoa)], { type: "text/csv;charset=utf-8" });
  }
  const ws = XLSX.utils.aoa_to_sheet(aoa);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Sheet1");
  const out = XLSX.write(wb, { bookType: "xlsx", type: "array" }) as ArrayBuffer;
  return new Blob([out], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
}

/** Writes rows to a .xlsx or .csv download. */
export function writeSheet(rows: SheetRow[], columns: SheetColumn[], filename: string): void {
  saveBlob(buildSheetBlob(rows, columns, filename), filename);
}

/** Reads the first sheet of a .xlsx/.xls/.csv file into header names and string rows. */
export async function readSheet(file: File): Promise<SheetData> {
  const isCsv = /\.csv$/i.test(file.name);
  if (isCsv) {
    const text = await file.text();
    const parsed = Papa.parse<Record<string, string>>(text.replace(BOM_RE, ""), {
      header: true,
      skipEmptyLines: "greedy",
    });
    return { headers: parsed.meta.fields ?? [], rows: parsed.data };
  }
  const wb = XLSX.read(await file.arrayBuffer(), { type: "array", cellDates: false });
  const first = wb.SheetNames[0];
  const ws = first ? wb.Sheets[first] : undefined;
  if (!ws) return { headers: [], rows: [] };
  const aoa = XLSX.utils.sheet_to_json<unknown[]>(ws, { header: 1, raw: false, defval: "" });
  const [head = [], ...body] = aoa;
  const headers = head.map((h) => String(h).trim());
  const rows = body
    .filter((r) => r.some((c) => String(c).trim() !== ""))
    .map((r) => Object.fromEntries(headers.map((h, i) => [h, String(r[i] ?? "")])));
  return { headers, rows };
}

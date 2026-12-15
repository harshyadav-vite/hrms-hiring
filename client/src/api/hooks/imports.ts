import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import type { ApiError } from "@/api/errors";
import { saveResponse } from "@/shared/utils/download";

// Generic import endpoints (CONTRACTS section 4.18). Company scope: /c/<co>/imports/<entity>/…,
// global scope: /imports/<entity>/…

export type ImportScope = "company" | "global";

export type ImportColumnType =
  "text" | "email" | "phone" | "date" | "number" | "enum" | "boolean" | "relation";

export interface ImportColumn {
  key: string;
  header: string;
  type: ImportColumnType;
  required: boolean;
  choices?: Array<string | { value: string; label?: string }>;
  help: string;
  example: string;
  /** A code that must stay text (leading zeros): a number in it was a lost zero. */
  asText?: boolean;
}

export interface ImportSchema {
  entity: string;
  columns: ImportColumn[];
  maxRows: number;
}

export interface ParsedFile {
  headers: string[];
  /** Cells are text, or real numbers when the sheet holds numeric cells. */
  rows: Array<Record<string, string | number>>;
}

export type ImportRowStatus = "valid" | "invalid" | "duplicate";

export interface ValidatedRow {
  index: number;
  status: ImportRowStatus;
  errors: Record<string, string[]>;
  /** Accepted rows that the import will still change (for example, ignored values). */
  warnings?: Record<string, string[]>;
}

export interface ValidateResponse {
  batchId: string;
  rows: ValidatedRow[];
}

export interface CommitRow {
  index: number;
  status: string;
  id?: string;
  errors?: Record<string, string[]>;
}

export interface CommitResponse {
  created: number;
  skippedDuplicate: number;
  failed: number;
  rows: CommitRow[];
}

export interface ImportTarget {
  entity: string;
  scope: ImportScope;
  company: string | undefined;
}

export function importPath({ entity, scope, company }: ImportTarget, suffix: string): string {
  const base = `/imports/${encodeURIComponent(entity)}/${suffix}`;
  if (scope === "global") return base;
  if (!company)
    throw new Error("A company-scoped import needs a company (route param :company or prop).");
  return cpath(company, base);
}

export function useImportSchema(
  target: ImportTarget,
  enabled: boolean,
): UseQueryResult<ImportSchema, ApiError> {
  return useQuery<ImportSchema, ApiError>({
    queryKey: [
      "imports",
      target.scope === "company" ? target.company : null,
      target.entity,
      "schema",
    ],
    queryFn: () => api.get<ImportSchema>(importPath(target, "schema")).then((r) => r.data),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useParseImport(
  target: ImportTarget,
): UseMutationResult<ParsedFile, ApiError, File> {
  return useMutation<ParsedFile, ApiError, File>({
    mutationFn: (file) => {
      const body = new FormData();
      body.append("file", file, file.name);
      return api.post<ParsedFile>(importPath(target, "parse"), body).then((r) => r.data);
    },
  });
}

export interface ValidateInput {
  filename: string;
  checksum: string;
  rows: Array<Record<string, string>>;
}

export function useValidateImport(
  target: ImportTarget,
): UseMutationResult<ValidateResponse, ApiError, ValidateInput> {
  return useMutation<ValidateResponse, ApiError, ValidateInput>({
    mutationFn: (input) =>
      api.post<ValidateResponse>(importPath(target, "validate"), input).then((r) => r.data),
  });
}

export interface CommitInput {
  batchId: string;
  rowIndexes: number[];
  /** Same key for a manual retry of the same commit. */
  idempotencyKey: string;
}

export function useCommitImport(
  target: ImportTarget,
): UseMutationResult<CommitResponse, ApiError, CommitInput> {
  return useMutation<CommitResponse, ApiError, CommitInput>({
    mutationFn: ({ batchId, rowIndexes, idempotencyKey }) =>
      api
        .post<CommitResponse>(
          importPath(target, "commit"),
          { batchId, rowIndexes },
          { idempotencyKey },
        )
        .then((r) => r.data),
  });
}

/** GET template -> .xlsx download (header row, example row, "Columns" sheet, dropdowns). */
export async function downloadImportTemplate(target: ImportTarget): Promise<void> {
  const res = await api.get<Blob>(importPath(target, "template"), { responseType: "blob" });
  saveResponse(res, `${target.entity}_template.xlsx`);
}

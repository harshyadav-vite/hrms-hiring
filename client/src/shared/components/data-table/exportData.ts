import { api } from "@/api/client";
import { toastApiError } from "@/api/errors";
import { toast } from "sonner";
import { resolveListPath, type ListScope } from "@/shared/hooks/useListQuery";
import { filenameFromDisposition, saveBlob } from "@/shared/utils/download";

export type ExportFormat = "xlsx" | "csv";

export interface ExportRequest {
  endpoint: string;
  scope: ListScope;
  company: string | undefined;
  format: ExportFormat;
  /** Visible, exportable column keys in screen order. */
  columns: string[];
  /** Search, filters, sort and fixed params of the current view (no cursor, no page size). */
  params: Record<string, string>;
  /** Used for the fallback file name and in messages. */
  screen: string;
}

export const EXPORT_QUEUED_MESSAGE = "Export is being prepared — you'll get a notification";

/** `<endpoint>/export?format=…&columns=<visible>&<filters>` (CONTRACTS section 3). */
export function buildExportRequest(req: ExportRequest): {
  path: string;
  params: Record<string, string>;
} {
  const { cursor: _c, pageSize: _p, ...rest } = req.params;
  void _c;
  void _p;
  return {
    path: resolveListPath(`${req.endpoint.replace(/\/$/, "")}/export`, req.scope, req.company),
    params: { ...rest, format: req.format, columns: req.columns.join(",") },
  };
}

/** A blob error body is JSON in disguise: decode it so toastApiError can show the real code. */
async function unwrapBlobError(e: unknown): Promise<unknown> {
  const response = (e as { response?: { data?: unknown } } | null)?.response;
  if (response?.data instanceof Blob) {
    try {
      response.data = JSON.parse(await response.data.text());
    } catch {
      response.data = {};
    }
  }
  return e;
}

/** Downloads the file, or toasts that a background export was queued (HTTP 202). */
export async function runExport(req: ExportRequest): Promise<void> {
  const { path, params } = buildExportRequest(req);
  try {
    const res = await api.get<Blob>(path, { params, responseType: "blob" });
    if (res.status === 202) {
      toast.message(EXPORT_QUEUED_MESSAGE);
      return;
    }
    const name = filenameFromDisposition(
      res.headers["content-disposition"],
      `${req.screen}.${req.format}`,
    );
    saveBlob(res.data, name);
  } catch (e) {
    toastApiError(await unwrapBlobError(e), "Export failed");
  }
}

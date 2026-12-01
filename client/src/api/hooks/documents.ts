import { api, cpath } from "@/api/client";
import { filenameFromDisposition, saveResponse } from "@/shared/utils/download";

// Staff file endpoints (CONTRACTS 4.12): GET /c/<co>/documents/<id>/view | download, POST …/printed.
// Nothing is public by path; access is decided and logged on the server.

export interface LoadedDocument {
  data: ArrayBuffer;
  contentType: string;
  filename: string;
}

function toLoaded(
  res: { data: ArrayBuffer; headers: Record<string, unknown> },
  fallbackName: string,
): LoadedDocument {
  const ct = res.headers["content-type"];
  return {
    data: res.data,
    contentType:
      typeof ct === "string"
        ? ct.split(";")[0]?.trim().toLowerCase() || "application/octet-stream"
        : "application/octet-stream",
    filename: filenameFromDisposition(res.headers["content-disposition"], fallbackName),
  };
}

/** Inline view of a staff document as bytes (the viewer renders them; records `document.viewed`). */
export async function fetchCompanyDocument(
  company: string,
  documentId: string,
): Promise<LoadedDocument> {
  const res = await api.get<ArrayBuffer>(
    cpath(company, `/documents/${encodeURIComponent(documentId)}/view`),
    { responseType: "arraybuffer" },
  );
  return toLoaded(res, "document");
}

/** Any public-or-staff path under /api/v1 (for example the candidate's own offer PDF). */
export async function fetchPath(path: string): Promise<LoadedDocument> {
  const res = await api.get<ArrayBuffer>(path.startsWith("/") ? path : `/${path}`, {
    responseType: "arraybuffer",
  });
  return toLoaded(res, "document");
}

/** Attachment download (records `document.downloaded`). */
export async function downloadCompanyDocument(company: string, documentId: string): Promise<void> {
  const res = await api.get<Blob>(
    cpath(company, `/documents/${encodeURIComponent(documentId)}/download`),
    { responseType: "blob" },
  );
  saveResponse(res, "document");
}

/** Tell the server a print happened (records `document.printed`). */
export async function markDocumentPrinted(company: string, documentId: string): Promise<void> {
  await api.post(cpath(company, `/documents/${encodeURIComponent(documentId)}/printed`), {});
}

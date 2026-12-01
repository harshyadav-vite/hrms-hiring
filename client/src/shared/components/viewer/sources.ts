import { fetchCompanyDocument, fetchPath, type LoadedDocument } from "@/api/hooks/documents";

/** Where the viewer gets bytes from (CONTRACTS 9.6). */
export interface ViewerSource {
  load(): Promise<{ data: ArrayBuffer; contentType: string; filename: string }>;
}

export type { LoadedDocument };

/** Staff file: GET /c/<company>/documents/<id>/view (access checked and logged by the server). */
export function companyDocumentSource(company: string, documentId: string): ViewerSource {
  return { load: () => fetchCompanyDocument(company, documentId) };
}

/** A path under /api/v1 that the current visitor may read, e.g. the candidate's own offer PDF. */
export function publicSource(path: string): ViewerSource {
  return { load: () => fetchPath(path) };
}

import { useQuery } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { filenameFromDisposition } from "@/shared/utils/download";

// Print data (U26, staff only). **Every request is a logged print** (`printing.sheet.printed`,
// `document.printed`), so these queries never refetch on their own: no focus refetch, no retry,
// no cache reuse across visits. The browser renders the A4 page from the JSON (AS-18).

export interface PrintSheetSection {
  id: string;
  title: string;
  items: { id: string; label: string; lines: string[] }[];
}

export interface PrintSheetScore {
  maxMarks: number | null;
  passMarks: number | null;
  result: {
    attended: boolean;
    marks: number | null;
    maxMarks: number;
    passMarks: number | null;
    setLabel: string;
    remark: string;
    enteredBy: string;
    enteredAt: string;
  } | null;
}

export interface PrintSheet {
  applicationId: string;
  number: string;
  company: { name: string; logoUrl: string | null };
  job: { title: string; department: string };
  round: { no: number; name: string } | null;
  slot: {
    startsAt: string;
    durationMinutes: number;
    mode: "in_person" | "virtual";
    venue: string;
  } | null;
  summary: {
    candidateName: string;
    email: string;
    phone: string;
    contactMasked: boolean;
    appliedAt: string | null;
  };
  /** Absent for a viewer without `assessments.view` on the job. */
  testScore: PrintSheetScore | null;
  sections: PrintSheetSection[];
  printedBy: string;
  printedAt: string;
}

export interface BatchSheets {
  batchId: string;
  printedBy: string;
  printedAt: string;
  sheets: PrintSheet[];
}

export const printKeys = {
  sheet: (company: string, applicationId: string) =>
    ["printing", company, "sheet", applicationId] as const,
  batch: (company: string, batchId: string) => ["printing", company, "batch", batchId] as const,
};

const once = {
  staleTime: Infinity,
  gcTime: 0,
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
  refetchOnMount: false,
} as const;

export function usePrintSheet(company: string, applicationId: string) {
  return useQuery({
    queryKey: printKeys.sheet(company, applicationId),
    queryFn: async ({ signal }) =>
      (
        await api.get<PrintSheet>(
          cpath(company, `/applications/${encodeURIComponent(applicationId)}/print-sheet`),
          { signal },
        )
      ).data,
    ...once,
    enabled: company !== "" && applicationId !== "",
  });
}

export function useBatchSheets(company: string, batchId: string) {
  return useQuery({
    queryKey: printKeys.batch(company, batchId),
    queryFn: async ({ signal }) =>
      (
        await api.get<BatchSheets>(
          cpath(company, `/interview-batches/${encodeURIComponent(batchId)}/print-sheets`),
          { signal },
        )
      ).data,
    ...once,
    enabled: company !== "" && batchId !== "",
  });
}

export interface ResumesPdf {
  data: ArrayBuffer;
  contentType: string;
  filename: string;
  merged: number;
  skipped: number;
  /** Application numbers of the candidates left out (not personal data). */
  skippedNumbers: string[];
}

/** The day's resumes merged in slot order, footer stamped by the server. Logs one print per resume. */
export async function fetchResumesPdf(company: string, batchId: string): Promise<ResumesPdf> {
  const res = await api.get<ArrayBuffer>(
    cpath(company, `/interview-batches/${encodeURIComponent(batchId)}/resumes.pdf`),
    { responseType: "arraybuffer" },
  );
  const header = (name: string) => Number(String(res.headers[name] ?? "0")) || 0;
  return {
    data: res.data,
    contentType: "application/pdf",
    filename: filenameFromDisposition(res.headers["content-disposition"], "Resumes.pdf"),
    merged: header("x-resumes-merged"),
    skipped: header("x-resumes-skipped"),
    skippedNumbers: String(res.headers["x-resumes-skipped-numbers"] ?? "")
      .split(",")
      .map((n) => n.trim())
      .filter(Boolean),
  };
}

/** Where the print routes live. The company travels in `?company=` (print routes have no slug). */
export function sheetPath(company: string, applicationId: string): string {
  return `/print/applications/${encodeURIComponent(applicationId)}/sheet?company=${encodeURIComponent(company)}`;
}
export function batchSheetsPath(company: string, batchId: string): string {
  return `/print/batches/${encodeURIComponent(batchId)}/sheets?company=${encodeURIComponent(company)}`;
}

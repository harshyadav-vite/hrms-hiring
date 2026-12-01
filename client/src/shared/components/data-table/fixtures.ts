import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import type { ColumnDef } from "./types";

// Fixtures shared by the DataTable and bulk tests (not imported by app code).

export interface Applicant {
  id: string;
  number: string;
  name: string;
  status: "applied" | "screening" | "rejected";
  amount: number;
  appliedOn: string;
}

export function makeRows(n: number, offset = 0): Applicant[] {
  return Array.from({ length: n }, (_, i) => {
    const k = i + offset + 1;
    return {
      id: `id-${k}`,
      number: `VDTC-AUD-2026-${String(k).padStart(4, "0")}`,
      name: `Candidate ${k}`,
      status: "applied",
      amount: 600000 * k,
      appliedOn: "2026-11-30",
    };
  });
}

export const columns: ColumnDef<Applicant>[] = [
  { key: "number", header: "Application", sortable: true, searchable: true },
  { key: "name", header: "Name", sortable: true, searchable: true },
  { key: "status", header: "Status", sortable: true },
  { key: "amount", header: "Amount", align: "right" },
];

export interface ListMock {
  urls: URL[];
  last(): URL;
}

/** Registers GET /api/v1/c/vdtc/<path>, answering with `respond(url)`; records every request URL. */
export function mockList(
  path: string,
  respond: (
    url: URL,
  ) =>
    | { results: unknown[]; count?: number; nextCursor?: string | null; prevCursor?: string | null }
    | number,
): ListMock {
  const urls: URL[] = [];
  server.use(
    http.get(`*/api/v1/c/vdtc/${path}`, ({ request }) => {
      const url = new URL(request.url);
      urls.push(url);
      const out = respond(url);
      if (typeof out === "number")
        return HttpResponse.json({ code: "INTERNAL_ERROR", title: "x" }, { status: out });
      return HttpResponse.json({
        nextCursor: null,
        prevCursor: null,
        count: out.results.length,
        ...out,
      });
    }),
  );
  return {
    urls,
    last: () => {
      const u = urls[urls.length - 1];
      if (!u) throw new Error("no request recorded");
      return u;
    },
  };
}

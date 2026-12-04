import { http, HttpResponse } from "msw";
import type {
  AnswersPayload,
  ApplicationDetail,
  ApplicationRow,
  BoardPayload,
} from "@/api/hooks/applications";
import { server } from "@/test/msw";

// Fixtures for the pipeline tests (not imported by app code).

export function makeRow(n: number, over: Partial<ApplicationRow> = {}): ApplicationRow {
  return {
    id: `app-${n}`,
    number: `VDTC-AUD-2026-${String(n).padStart(4, "0")}`,
    candidateName: `Candidate ${n}`,
    email: `ca****@example.test`,
    phone: "+91 ••••• 00001",
    contactMasked: true,
    jobId: "job-1",
    jobTitle: "Audit Associate",
    departmentId: "dep-1",
    departmentName: "Audit",
    stage: "applied",
    stageLabel: "Applied",
    isOpen: true,
    appliedAt: "2026-11-30T09:00:00Z",
    knockoutFlags: [],
    tags: [],
    rejectionReason: null,
    can: { move: true, reject: true, restore: false, notes: true, tags: true, compensation: false },
    updatedAt: "2026-11-30T09:00:00Z",
    ...over,
  };
}

export function makeDetail(n: number, over: Partial<ApplicationDetail> = {}): ApplicationDetail {
  return {
    ...makeRow(n),
    candidateId: `cand-${n}`,
    jobState: "published",
    submittedAt: "2026-11-30T09:00:00Z",
    declarationAt: "2026-11-30T09:00:00Z",
    candidateStatus: "Received",
    stageBeforeRejection: "",
    stageBeforeRejectionLabel: "",
    rejection: null,
    resume: null,
    hasCompensationAnswers: false,
    blacklisted: null,
    summary: {},
    createdAt: "2026-11-30T09:00:00Z",
    ...over,
  };
}

export const ALL_PERMISSIONS = [
  "applications.read",
  "applications.move",
  "applications.reject",
  "applications.restore",
  "applications.notes",
  "applications.tags",
  "applications.export",
  "messages.history.view",
  "masters.view",
];

export interface ApiLog {
  posts: { url: string; body: unknown }[];
}

/** List + detail + side endpoints for rows 1..n. Records every POST. */
export function mockPipeline(rows: ApplicationRow[]): ApiLog {
  const log: ApiLog = { posts: [] };
  server.use(
    http.get("*/api/v1/c/vdtc/applications/stage-options", () =>
      HttpResponse.json({
        results: [
          { value: "applied", label: "Applied" },
          { value: "screening", label: "Screening" },
          { value: "shortlisted", label: "Shortlisted" },
          { value: "interview", label: "Interview" },
        ],
      }),
    ),
    http.get("*/api/v1/c/vdtc/applications/board/:jobId", () => HttpResponse.json(emptyBoard())),
    http.get("*/api/v1/c/vdtc/applications/:id/notes", () => HttpResponse.json({ results: [] })),
    http.get("*/api/v1/c/vdtc/applications/:id/answers", () => HttpResponse.json(emptyAnswers())),
    http.get("*/api/v1/c/vdtc/applications/:id/messages", () => HttpResponse.json({ results: [] })),
    http.get("*/api/v1/c/vdtc/history/application/:id", () => HttpResponse.json({ results: [] })),
    http.get("*/api/v1/c/vdtc/applications/:id", ({ params }) => {
      const row = rows.find((r) => r.id === params["id"]);
      return row
        ? HttpResponse.json(makeDetail(Number(row.id.replace("app-", "")), row))
        : HttpResponse.json({ code: "NOT_FOUND", title: "Not found", detail: "" }, { status: 404 });
    }),
    http.get("*/api/v1/c/vdtc/applications", () =>
      HttpResponse.json({ results: rows, nextCursor: null, prevCursor: null, count: rows.length }),
    ),
    http.get("*/api/v1/c/vdtc/tags", () => HttpResponse.json({ results: [] })),
    http.get("*/api/v1/c/vdtc/senders/options", () => HttpResponse.json({ results: [] })),
    http.get("*/api/v1/c/vdtc/masters/rejection-reasons", () =>
      HttpResponse.json({
        results: [
          { id: "r1", label: "Not enough experience", status: "active", updatedAt: "x" },
          { id: "r2", label: "Position filled", status: "active", updatedAt: "x" },
        ],
        nextCursor: null,
        prevCursor: null,
        count: 2,
      }),
    ),
    http.post("*/api/v1/c/vdtc/*", async ({ request }) => {
      const body: unknown = await request.json().catch(() => null);
      log.posts.push({ url: new URL(request.url).pathname, body });
      return HttpResponse.json({ succeeded: 1, failed: 0, results: [{ id: "app-1", ok: true }] });
    }),
  );
  return log;
}

export function emptyAnswers(over: Partial<AnswersPayload> = {}): AnswersPayload {
  return {
    formVersionId: "fv1",
    schema: {
      schemaVersion: 1,
      kind: "application",
      settings: { layout: "single" },
      sections: [
        {
          id: "s1",
          title: "Details",
          items: [
            { id: "qname", type: "short_text", label: "Full name", required: false },
            { id: "qctc", type: "compensation", label: "Expected CTC", required: false },
          ],
        },
      ],
    },
    answers: { qname: "Candidate 1" },
    sensitiveQuestionIds: [],
    canUnmask: false,
    ...over,
  };
}

export function emptyBoard(): BoardPayload {
  return {
    job: { id: "job-1", title: "Audit Associate", state: "published" },
    columns: [],
    closed: [],
  };
}

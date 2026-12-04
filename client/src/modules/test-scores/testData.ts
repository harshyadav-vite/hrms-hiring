import { http, HttpResponse, type JsonBodyType } from "msw";
import type { ScoreGrid, ScoreGridRow, ScoreResult, ScoreTab } from "@/api/hooks/assessments";
import { server } from "@/test/msw";

export const SCORE_PERMISSIONS = ["assessments.view", "assessments.score", "jobs.view"];

export function makeResult(over: Partial<ScoreResult> = {}): ScoreResult {
  return {
    id: "res-1",
    attended: true,
    marks: 32.5,
    maxMarks: 50,
    passMarks: 20,
    setLabel: "Set A",
    remark: "",
    enteredBy: "Asha Verma",
    enteredAt: "2026-12-20T05:30:00Z",
    version: 1,
    correctionReason: "",
    revision: 1,
    ...over,
  };
}

export function makeGridRow(n: number, over: Partial<ScoreGridRow> = {}): ScoreGridRow {
  return {
    applicationId: `app-${n}`,
    number: `VDTC-AUD-2026-${String(n).padStart(4, "0")}`,
    candidateName: `Candidate ${n}`,
    startsAt: `2026-12-20T0${3 + n}:30:00Z`,
    attendance: null,
    result: null,
    ...over,
  };
}

export function makeGrid(rows: ScoreGridRow[], over: Partial<ScoreGrid> = {}): ScoreGrid {
  return {
    batch: {
      id: "batch-1",
      jobId: "job-1",
      jobTitle: "Audit Associate",
      roundNo: 1,
      roundName: "Technical",
      date: "2026-12-20",
    },
    hasTestSet: true,
    maxMarks: 50,
    passMarks: 20,
    versionNo: 1,
    setLabels: ["Set A", "Set B"],
    canScore: true,
    rows,
    ...over,
  };
}

export function makeTab(over: Partial<ScoreTab> = {}): ScoreTab {
  return {
    hasTestSet: true,
    maxMarks: 50,
    passMarks: 20,
    versionNo: 1,
    setLabels: ["Set A", "Set B"],
    result: null,
    history: [],
    canScore: true,
    ...over,
  };
}

export interface Sent {
  method: string;
  url: string;
  body: unknown;
}

/** Serves the grid and records the PUT; `answer` builds the BulkResult from the posted rows. */
export function mockGrid(
  grid: ScoreGrid,
  answer?: (rows: { applicationId: string }[]) => JsonBodyType,
): Sent[] {
  const log: Sent[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/interview-batches/:id/assessment-results", () =>
      HttpResponse.json(grid),
    ),
    http.put("*/api/v1/c/vdtc/interview-batches/:id/assessment-results", async ({ request }) => {
      const body = (await request.json()) as { rows: { applicationId: string }[] };
      log.push({ method: "PUT", url: new URL(request.url).pathname, body });
      return HttpResponse.json(
        answer
          ? answer(body.rows)
          : {
              succeeded: body.rows.length,
              failed: 0,
              results: body.rows.map((r) => ({ id: r.applicationId, ok: true })),
            },
      );
    }),
  );
  return log;
}

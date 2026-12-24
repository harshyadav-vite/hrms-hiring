import { http, HttpResponse } from "msw";
import type { BatchDay, BatchSlot, PacketPayload } from "@/api/hooks/interviews";
import { server } from "@/test/msw";

export function makeSlot(n: number, over: Partial<BatchSlot> = {}): BatchSlot {
  return {
    interviewId: `iv-${n}`,
    applicationId: `app-${n}`,
    number: `VDTC-AUD-2026-${String(n).padStart(4, "0")}`,
    candidateName: `Candidate ${n}`,
    startsAt: "2026-12-20T04:30:00Z",
    durationMinutes: 30,
    state: "scheduled",
    response: "confirmed",
    attendance: null,
    decision: null,
    isOpen: true,
    updatedAt: "2026-12-03T05:00:00Z",
    ...over,
  };
}

export function makeDay(over: Partial<BatchDay> = {}): BatchDay {
  const slots = over.slots ?? [makeSlot(1), makeSlot(2, { startsAt: "2026-12-20T05:00:00Z" })];
  return {
    id: "batch-1",
    jobId: "job-1",
    jobTitle: "Audit Associate",
    roundNo: 1,
    roundName: "Technical",
    date: "2026-12-20",
    mode: "in_person",
    venue: "Head office, 3rd floor",
    meetingUrl: "",
    can: { attendance: true, packet: true, scores: true },
    counts: {
      total: slots.length,
      present: slots.filter((s) => s.attendance === "present").length,
      absent: slots.filter((s) => s.attendance === "absent").length,
      unmarked: slots.filter((s) => s.attendance === null).length,
    },
    ...over,
    slots,
  };
}

export interface Posted {
  method: string;
  url: string;
  body: unknown;
}

/** Serves one day and records every write to the interviews API. */
export function mockDay(day: BatchDay): Posted[] {
  const log: Posted[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/interview-batches/:id", () => HttpResponse.json(day)),
    http.post("*/api/v1/c/vdtc/interviews/:id/attendance", async ({ request }) => {
      log.push({
        method: "POST",
        url: new URL(request.url).pathname,
        body: await request.json().catch(() => null),
      });
      return HttpResponse.json({});
    }),
  );
  return log;
}

export function makePacket(over: Partial<PacketPayload> = {}): PacketPayload {
  return {
    applicationId: "app-1",
    jobId: "job-1",
    summary: {
      number: "VDTC-AUD-2026-0001",
      candidateName: "Meera Rao",
      email: "me****@example.com",
      phone: "+91 ••••• 43210",
      contactMasked: true,
      jobTitle: "Audit Associate",
      experience: { years: 4, months: 3 },
      currentEmployer: "Acme LLP",
      stage: "interview",
      stageLabel: "Interview",
      isOpen: true,
    },
    interview: {
      id: "iv-1",
      roundNo: 1,
      roundName: "Technical",
      startsAt: "2026-12-20T04:30:00Z",
      durationMinutes: 30,
      mode: "in_person",
      venue: "Head office",
      state: "scheduled",
      attendance: "present",
      batchId: "batch-1",
    },
    testScore: {
      attended: true,
      marks: 32.5,
      maxMarks: 50,
      passMarks: 20,
      passed: true,
      setLabel: "Set B",
      remark: "",
      enteredBy: "Hari HM",
      enteredAt: "2026-12-20T03:00:00Z",
    },
    form: {
      formVersionId: "fv-1",
      schema: {
        schemaVersion: 1,
        kind: "application",
        settings: { layout: "single" },
        sections: [
          {
            id: "s1",
            title: "About you",
            items: [{ id: "qnote", type: "short_text", label: "Why this role", pii: "none" }],
          },
        ],
      },
      answers: { qnote: "I like audit work" },
      sensitiveQuestionIds: [],
      canUnmask: false,
    },
    resume: { documentId: "doc-1", filename: "cv.pdf", sizeBytes: 1200 },
    decisions: [],
    scoreMax: 10,
    panel: [
      { id: "u1", name: "Asha Verma" },
      { id: "u-2", name: "Omar Other" },
    ],
    salaryForwarded: null,
    canDecide: false,
    canForwardSalary: false,
    decideBlockedReason: "",
    canAttend: false,
    canScore: false,
    testSet: { hasTestSet: true, maxMarks: 50, passMarks: 20, setLabels: ["Set A", "Set B"] },
    can: { print: true, salaryView: false },
    ...over,
  };
}

export function mockPacket(packet: PacketPayload): void {
  server.use(
    http.get("*/api/v1/c/vdtc/interviews/:id/packet", () => HttpResponse.json(packet)),
    http.get("*/api/v1/c/vdtc/applications/:id/packet", () => HttpResponse.json(packet)),
  );
}

export function mockDecisionPost(): Posted[] {
  const log: Posted[] = [];
  server.use(
    http.post("*/api/v1/c/vdtc/interviews/:id/decision", async ({ request }) => {
      log.push({
        method: "POST",
        url: new URL(request.url).pathname,
        body: await request.json().catch(() => null),
      });
      return HttpResponse.json({ id: "d-1" }, { status: 201 });
    }),
  );
  return log;
}

/** Records the salary POST; answers like the server (when and by whom, never the figure). */
export function mockSalaryPost(): Posted[] {
  const log: Posted[] = [];
  server.use(
    http.post("*/api/v1/c/vdtc/interviews/:id/negotiated-salary", async ({ request }) => {
      log.push({
        method: "POST",
        url: new URL(request.url).pathname,
        body: await request.json().catch(() => null),
      });
      return HttpResponse.json(
        { forwardedAt: "2026-12-20T08:00:00Z", forwardedBy: "Asha Verma" },
        { status: 201 },
      );
    }),
  );
  return log;
}

/** Answers the HR read and counts every call (each one is audited by the server). */
export function mockSalaryGet(entries: unknown[]): { calls: number } {
  const counter = { calls: 0 };
  server.use(
    http.get("*/api/v1/c/vdtc/applications/:id/negotiated-salary", ({ params }) => {
      counter.calls += 1;
      return HttpResponse.json({ applicationId: params.id, entries });
    }),
  );
  return counter;
}

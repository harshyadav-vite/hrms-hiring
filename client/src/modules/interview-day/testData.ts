import { http, HttpResponse } from "msw";
import type { BatchDay, BatchSlot } from "@/api/hooks/interviews";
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

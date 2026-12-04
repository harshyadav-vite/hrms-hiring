import { http, HttpResponse } from "msw";
import type { InterviewRow, StatusInterviewItem } from "@/api/hooks/interviews";
import { server } from "@/test/msw";

export function makeInterview(n: number, over: Partial<InterviewRow> = {}): InterviewRow {
  return {
    id: `iv-${n}`,
    applicationId: `app-${n}`,
    number: `VDTC-AUD-2026-${String(n).padStart(4, "0")}`,
    candidateName: `Candidate ${n}`,
    jobId: "job-1",
    jobTitle: "Audit Associate",
    roundNo: 1,
    roundName: "Technical",
    startsAt: "2026-12-20T04:30:00Z",
    durationMinutes: 30,
    mode: "in_person",
    venue: "Head office, 3rd floor",
    meetingUrl: "",
    candidateNote: "",
    state: "scheduled",
    response: "awaiting",
    responseReason: "",
    respondedAt: null,
    responseSource: null,
    batchId: null,
    invitedAt: "2026-12-03T05:00:00Z",
    flagged: false,
    senderId: null,
    updatedAt: "2026-12-03T05:00:00Z",
    ...over,
  };
}

export function makeStatusItem(
  n: number,
  over: Partial<StatusInterviewItem> = {},
): StatusInterviewItem {
  return {
    id: `iv-${n}`,
    roundName: "Technical",
    startsAt: "2026-12-20T04:45:00Z",
    endsAt: "2026-12-20T05:15:00Z",
    mode: "in_person",
    venue: "Head office, 3rd floor",
    meetingUrl: "",
    candidateNote: "Bring your ID",
    writtenTestFirst: true,
    state: "scheduled",
    response: "awaiting",
    responseReason: "",
    canRespond: true,
    icsUrl: `interviews/iv-${n}/ics`,
    ...over,
  };
}

export const MANAGE_PERMISSIONS = [
  "interviews.view",
  "interviews.manage",
  "applications.read",
  "messages.history.view",
  "jobs.view",
];

export interface Posted {
  method: string;
  url: string;
  body: unknown;
}

/** Side endpoints every dialog needs (job rounds, senders, repeat-send summary). Records writes. */
export function mockInterviewApi(over: { rounds?: { no: number; name: string }[] } = {}): Posted[] {
  const log: Posted[] = [];
  const rounds = over.rounds ?? [
    { no: 1, name: "Technical" },
    { no: 2, name: "HR" },
  ];
  server.use(
    http.get("*/api/v1/c/vdtc/jobs/:id", ({ params }) =>
      HttpResponse.json({
        id: params["id"],
        title: "Audit Associate",
        rounds,
      }),
    ),
    http.get("*/api/v1/c/vdtc/senders/options", () =>
      HttpResponse.json({
        results: [
          {
            id: "s1",
            fromName: "VDTC HR",
            fromEmail: "hr@vdtc.co.in",
            isDefault: true,
            lastTestOk: true,
          },
        ],
      }),
    ),
    http.post("*/api/v1/c/vdtc/messages/summary", () =>
      HttpResponse.json({ total: 0, byType: [], alreadySent: [], sentWithin24h: [] }),
    ),
    http.get("*/api/v1/c/vdtc/applications/:id/messages", () => HttpResponse.json({ results: [] })),
    http.post("*/api/v1/c/vdtc/*", async ({ request }) => {
      log.push({
        method: "POST",
        url: new URL(request.url).pathname,
        body: await request.json().catch(() => null),
      });
      return HttpResponse.json(makeInterview(1));
    }),
    http.patch("*/api/v1/c/vdtc/*", async ({ request }) => {
      log.push({
        method: "PATCH",
        url: new URL(request.url).pathname,
        body: await request.json().catch(() => null),
      });
      return HttpResponse.json(makeInterview(1));
    }),
  );
  return log;
}

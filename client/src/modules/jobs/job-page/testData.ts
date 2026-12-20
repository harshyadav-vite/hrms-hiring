import { http, HttpResponse } from "msw";
import type { JobDetail } from "@/api/hooks/jobs";
import type { StageCounts } from "@/api/hooks/applications";
import { server } from "@/test/msw";

// Fixtures for the job page tests (not imported by app code).

export const STAFF_PERMISSIONS = [
  "jobs.view",
  "jobs.publish",
  "applications.read",
  "applications.move",
  "applications.reject",
  "applications.tags",
  "interviews.view",
  "interviews.manage",
  "masters.view",
];

export function makeLiveJob(over: Partial<JobDetail> = {}): JobDetail {
  return {
    id: "job-1",
    companySlug: "vdtc",
    title: "Audit Associate",
    slug: "audit-associate",
    state: "published",
    requisition: { id: "r1", number: "REQ-VDTC-2026-0001", roleTitle: "Auditor", openings: 3 },
    department: { id: "dep-1", name: "Audit" },
    locations: [{ id: "l1", name: "Delhi" }],
    employmentType: { id: "e1", name: "Full-time" },
    expMin: { years: 2, months: 0 },
    expMax: null,
    openings: 3,
    hiredCount: 1,
    salaryMin: null,
    salaryMax: null,
    showSalary: false,
    description: "Lead audits.",
    responsibilities: "",
    requirements: "",
    skills: ["Audit"],
    hiringManager: { id: "u5", fullName: "Meera Nair" },
    recruiters: [{ id: "u6", fullName: "Ravi Iyer" }],
    panel: [{ id: "u1", fullName: "Asha Rao" }],
    scoreMax: 10,
    rounds: [{ no: 1, name: "Technical" }],
    defaultSenderId: null,
    stageTemplateId: null,
    visibility: "public",
    oneApplicationPerEmail: true,
    confirmationMessage: "",
    closingAt: "2026-12-31T18:29:59Z",
    closingDate: "2026-12-31",
    publishedAt: "2026-12-01T09:00:00Z",
    publicUrl: "http://localhost:5173/careers/vdtc/jobs/audit-associate",
    createdBy: { id: "u9", fullName: "Author" },
    createdAt: "2026-11-30T09:00:00Z",
    updatedAt: "2026-12-01T09:00:00Z",
    lastReview: {
      id: "rv1",
      action: "published",
      comment: "",
      actorName: "Asha Verma",
      at: "2026-12-01T09:00:00Z",
    },
    readiness: { ready: true, missing: [], details: [] },
    actions: ["pause", "close", "clone"],
    actionNotes: {},
    editable: true,
    readOnlyReason: "",
    panelOnly: false,
    ...over,
  };
}

export function makeCounts(over: Partial<StageCounts> = {}): StageCounts {
  return {
    jobId: "job-1",
    stages: [
      { key: "applied", label: "Applied", count: 5 },
      { key: "screening", label: "Screening", count: 2 },
      { key: "shortlisted", label: "Shortlisted", count: 3 },
      { key: "custom:c1", label: "Phone screen", count: 1 },
      { key: "interview", label: "Interview", count: 0 },
      { key: "documents", label: "Documents", count: 0 },
      { key: "offer", label: "Offer", count: 0 },
      { key: "hired", label: "Hired", count: 1 },
    ],
    closed: [
      { key: "rejected", label: "Rejected", count: 4 },
      { key: "withdrawn", label: "Withdrawn", count: 1 },
      { key: "offer_declined", label: "Offer declined", count: 0 },
    ],
    open: 11,
    total: 17,
    ...over,
  };
}

/** The job and its counts. Other endpoints are the caller's (mockPipeline, interviews …). */
export function mockJobPage(job: JobDetail, counts: StageCounts = makeCounts()) {
  server.use(
    http.get(`*/api/v1/c/vdtc/jobs/${job.id}`, () => HttpResponse.json(job)),
    http.get(`*/api/v1/c/vdtc/applications/stage-counts/${job.id}`, () =>
      HttpResponse.json(counts),
    ),
  );
}

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import type { FailedJobRow, HealthSnapshot, JobRunRow } from "@/api/hooks/ops";
import { axeViolations } from "@/test/axe";
import { makeMe } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";
import { formatAge, formatBytes, statusLook } from "./format";
import { parsePayload } from "./jsonDiff";

vi.setConfig({ testTimeout: 15_000, hookTimeout: 60_000 });
beforeAll(async () => {
  await Promise.all([
    import("./pages/SystemHealthPage"),
    import("./pages/JobsRunsPage"),
    import("./pages/EventLogPage"),
  ]);
});

const techAdmin = () =>
  makeMe({ user: { ...makeMe().user, isTechnicalAdmin: true, email: "tech@vite.co.in" } });

function snapshot(over: Partial<HealthSnapshot> = {}): HealthSnapshot {
  return {
    generatedAt: "2026-12-01T09:00:00Z",
    app: { version: "1.5.0", environment: "prod" },
    database: {
      status: "ok",
      sizeBytes: 52_428_800,
      topTables: [{ name: "core_documentblob", bytes: 10_485_760, rows: 12 }],
      documents: { count: 12, totalBytes: 10_000_000 },
    },
    eventPartitions: { status: "ok", partitions: ["core_event_2026_12"], missing: [] },
    redis: { status: "ok", queues: { default: 2, heavy: 0, beat: 0 } },
    workers: { status: "ok", count: 1, nodes: ["celery@w1"] },
    beat: { status: "ok", lastRunAt: "2026-12-01T08:55:00Z", ageSeconds: 300 },
    messages: { status: "ok", queued: 1, failed: 0, sent: 9, windowHours: 24 },
    jobs: {
      status: "ok",
      recentRuns: [
        {
          id: "r1",
          name: "ops.nightly_backup",
          state: "ok",
          startedAt: "2026-12-01T20:30:00Z",
          finishedAt: "2026-12-01T20:30:03Z",
          durationSeconds: 3,
          counts: {},
          error: "",
        },
      ],
      openFailedJobs: 1,
      failedJobs: [
        {
          id: "f1",
          taskName: "core.messaging.deliver_message",
          taskId: "t",
          args: {},
          error: "SMTPError: timeout",
          failedAt: "2026-12-01T08:00:00Z",
          retriedAt: null,
          resolvedAt: null,
          status: "open",
        },
      ],
    },
    backup: {
      status: "ok",
      file: "hrms-2026-12-02-0200.dump.enc",
      bytes: 2_097_152,
      at: "2026-12-01T20:30:00Z",
      ageHours: 3,
      seconds: 3,
      verified: true,
      error: "",
      filesKept: 5,
    },
    libreoffice: { status: "ok" },
    disk: {
      status: "ok",
      backupDir: { freeBytes: 50_000_000_000, totalBytes: 100_000_000_000, usedPercent: 50 },
      logDir: null,
    },
    ...over,
  };
}

function mount(route: string, extra: Parameters<typeof server.use>) {
  const me = techAdmin();
  server.use(...sessionHandlers(me), ...extra);
  return renderApp(registry, { route, me });
}

describe("formatters", () => {
  it("formats sizes, ages and statuses", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(5_242_880)).toBe("5.0 MB");
    expect(formatBytes(3 * 1024 ** 3)).toBe("3.0 GB");
    expect(formatBytes(null)).toBe("—");
    expect(formatAge(45)).toBe("45 s");
    expect(formatAge(130)).toBe("2 min");
    expect(formatAge(7260)).toBe("2 h 1 min");
    expect(formatAge(90_000)).toBe("1 d 1 h");
    expect(statusLook("unreachable")).toMatchObject({ tone: "danger", label: "Unreachable" });
    expect(statusLook("brand-new")).toMatchObject({ tone: "neutral", label: "brand-new" });
  });

  it("builds a before/after diff and survives bad JSON", () => {
    const text = JSON.stringify({
      before: { name: "A", same: 1, gone: true },
      after: { name: "B", same: 1, added: "<img src=x onerror=alert(1)>" },
      reason: "typo",
    });
    const parsed = parsePayload(text);
    expect(parsed.diff).toEqual([
      { field: "added", before: "—", after: "<img src=x onerror=alert(1)>" },
      { field: "gone", before: "true", after: "—" },
      { field: "name", before: "A", after: "B" },
    ]);
    expect(parsed.invalid).toBe(false);
    expect(parsePayload("not json")).toEqual({ pretty: "not json", diff: [], invalid: true });
    expect(parsePayload('{"a":1}').diff).toEqual([]);
  });
});

describe("System health screen", () => {
  it("shows every card with text statuses and no accessibility violations", async () => {
    server.use();
    const { container } = mount("/admin/system-health", [
      http.get("*/api/v1/admin/health", () => HttpResponse.json(snapshot())),
    ]);
    expect(await screen.findByRole("heading", { level: 1, name: "System health" })).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Last backup" })).toBeVisible();
    expect(screen.getByText("hrms-2026-12-02-0200.dump.enc")).toBeVisible();
    expect(screen.getByText("50.0 MB")).toBeVisible();
    expect(screen.getByText("core_documentblob")).toBeVisible();
    expect(screen.getByText("1 open")).toBeVisible();
    expect(screen.getByText("SMTPError: timeout")).toBeVisible();
    expect(screen.getByText(/^Updated \d\d:\d\d (AM|PM)$/)).toBeVisible();
    const chips = container.querySelectorAll("[data-status]");
    expect(chips.length).toBeGreaterThan(5);
    for (const chip of chips) expect(chip.textContent?.trim()).not.toBe("");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("still loads when Redis is down and says so in words", async () => {
    mount("/admin/system-health", [
      http.get("*/api/v1/admin/health", () =>
        HttpResponse.json(
          snapshot({
            redis: { status: "unreachable", queues: {} },
            workers: { status: "unknown", count: 0, nodes: [] },
          }),
        ),
      ),
    ]);
    expect(await screen.findByText("Unreachable")).toBeVisible();
    expect(screen.getByText(/The app keeps working/)).toBeVisible();
    expect(screen.getByText("Unknown")).toBeVisible();
  });

  it("refreshes on demand and sends the background header", async () => {
    const user = userEvent.setup();
    const seen: (string | null)[] = [];
    mount("/admin/system-health", [
      http.get("*/api/v1/admin/health", ({ request }) => {
        seen.push(request.headers.get("x-hrms-background"));
        return HttpResponse.json(snapshot());
      }),
    ]);
    await screen.findByRole("heading", { name: "Last backup" });
    await user.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(seen.length).toBeGreaterThanOrEqual(2));
    expect(seen.every((h) => h === "1")).toBe(true);
  });

  it("shows an error alert when the call fails", async () => {
    mount("/admin/system-health", [
      http.get("*/api/v1/admin/health", () => problem(500, "INTERNAL", "boom")),
    ]);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Could not load the system health/);
  });

  it("is not available to someone without the global permission", async () => {
    const me = makeMe();
    server.use(...sessionHandlers(me));
    renderApp(registry, { route: "/admin/system-health", me });
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Last backup" })).toBeNull());
    expect(screen.queryByText("Version 1.5.0 · prod")).toBeNull();
  });
});

const failedRow: FailedJobRow = {
  id: "f1",
  taskName: "core.messaging.deliver_message",
  taskId: "t1",
  args: {},
  error: "SMTPError: timeout",
  failedAt: "2026-12-01T08:00:00Z",
  retriedAt: null,
  resolvedAt: null,
  status: "open",
};
const runRow: JobRunRow = {
  id: "r1",
  name: "ops.nightly_backup",
  state: "failed",
  startedAt: "2026-12-01T20:30:00Z",
  finishedAt: "2026-12-01T20:30:03Z",
  durationSeconds: 3,
  counts: { bytes: 10 },
  error: "BackupError: disk full",
};
const page = (results: unknown[]) => ({
  results,
  nextCursor: null,
  prevCursor: null,
  count: results.length,
});

describe("Job runs screen", () => {
  it("lists failed jobs and runs; retry and resolve call the API", async () => {
    const user = userEvent.setup();
    const retried: string[] = [];
    const resolved: { id: string; reason: string }[] = [];
    mount("/admin/jobs-runs", [
      http.get("*/api/v1/admin/failed-jobs", () => HttpResponse.json(page([failedRow]))),
      http.get("*/api/v1/admin/job-runs", () => HttpResponse.json(page([runRow]))),
      http.post("*/api/v1/admin/failed-jobs/:id/retry", ({ params }) => {
        retried.push(String(params.id));
        return HttpResponse.json({ ...failedRow, status: "retry_pending" });
      }),
      http.post("*/api/v1/admin/failed-jobs/:id/resolve", async ({ params, request }) => {
        const body = (await request.json()) as { reason: string };
        resolved.push({ id: String(params.id), reason: body.reason });
        return HttpResponse.json({ ...failedRow, status: "resolved" });
      }),
    ]);
    expect(await screen.findByRole("heading", { level: 1, name: "Job runs" })).toBeVisible();
    expect(await screen.findByText("BackupError: disk full")).toBeVisible();
    const grid = await screen.findByRole("grid", { name: "Failed jobs" });
    expect(await within(grid).findByText("SMTPError: timeout")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Retry core.messaging.deliver_message" }));
    await user.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(retried).toEqual(["f1"]));

    await user.click(
      screen.getByRole("button", { name: "Mark core.messaging.deliver_message resolved" }),
    );
    const reason = await screen.findByLabelText(/What was done/);
    await user.type(reason, "Sent by hand");
    await user.click(screen.getByRole("button", { name: "Mark resolved" }));
    await waitFor(() => expect(resolved).toEqual([{ id: "f1", reason: "Sent by hand" }]));
  });

  it("disables actions on a resolved job", async () => {
    mount("/admin/jobs-runs", [
      http.get("*/api/v1/admin/failed-jobs", () =>
        HttpResponse.json(page([{ ...failedRow, status: "resolved", resolvedAt: "2026-12-01T09:00:00Z" }])),
      ),
      http.get("*/api/v1/admin/job-runs", () => HttpResponse.json(page([]))),
    ]);
    const retry = await screen.findByRole("button", {
      name: "Retry core.messaging.deliver_message",
    });
    expect(retry).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Mark core.messaging.deliver_message resolved" }),
    ).toBeDisabled();
  });
});

describe("Event log screen", () => {
  const event = {
    id: "e1",
    occurredAt: "2026-12-01T09:30:00Z",
    companyId: null,
    companyCode: "VDTC",
    actorId: "u1",
    actorLabel: "Asha Verma",
    eventType: "requisitions.requisition.approved",
    summary: "Approved requisition REQ-VDTC-2026-0001",
    subjectType: "requisitions.requisition",
    subjectId: "s1",
    source: "api",
    isPrivileged: false,
    ip: "10.0.0.5",
    requestId: "req-1",
    payloadJson: JSON.stringify({
      before: { status: "pending" },
      after: { status: "approved", note: "<script>alert(1)</script>" },
    }),
  };

  it("opens a read-only side panel with the diff and the JSON as text", async () => {
    const user = userEvent.setup();
    const { container } = mount("/admin/events", [
      http.get("*/api/v1/admin/events", () => HttpResponse.json(page([event]))),
    ]);
    expect(await screen.findByRole("heading", { level: 1, name: "Event log" })).toBeVisible();
    await user.click(await screen.findByText("Approved requisition REQ-VDTC-2026-0001"));
    const panel = await screen.findByRole("dialog");
    expect(within(panel).getByRole("heading", { name: "Event details" })).toBeVisible();
    expect(within(panel).getByText("What changed")).toBeVisible();
    expect(within(panel).getByRole("rowheader", { name: "status" })).toBeVisible();
    const region = within(panel).getByRole("region", { name: "Event payload as JSON, scrollable" });
    const json = region.querySelector("pre");
    expect(json?.textContent).toContain("<script>alert(1)</script>");
    expect(panel.querySelector("script")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    await user.click(within(panel).getByRole("button", { name: "Close event details" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("offers export", async () => {
    mount("/admin/events", [
      http.get("*/api/v1/admin/events", () => HttpResponse.json(page([event]))),
    ]);
    expect(await screen.findByRole("button", { name: "Export" })).toBeVisible();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ApplicantAction } from "@/app/registry-types";
import { applicantActions as pipelineActions } from "@/modules/pipeline/applicantActions";
import { applicantTabs } from "@/modules/pipeline/applicantTabs";
import ApplicantsPage from "@/modules/pipeline/pages/ApplicantsPage";
import { ALL_PERMISSIONS, mockPipeline, makeRow } from "@/modules/pipeline/testData";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { InterviewsTab } from "./components/InterviewsTab";
import InterviewsPage from "./pages/InterviewsPage";
import { makeInterview, mockInterviewApi } from "./testData";

vi.setConfig({ testTimeout: 30_000 });

const opts = { route: "/c/vdtc/interviews", path: "/c/:company/interviews" };

function meWith(roles: string[], permissions: string[]) {
  return makeMe({ companies: [makeCompany({ roles, permissions })] });
}

interface Seen {
  urls: URL[];
}

function serveList(rows: ReturnType<typeof makeInterview>[]): Seen {
  const seen: Seen = { urls: [] };
  mockInterviewApi();
  server.use(
    http.get("*/api/v1/c/vdtc/interviews", ({ request }) => {
      const url = new URL(request.url);
      seen.urls.push(url);
      const mine = url.searchParams.get("mine") === "panel";
      const results = mine ? rows.filter((r) => r.jobId === "job-mine") : rows;
      return HttpResponse.json({
        results,
        nextCursor: null,
        prevCursor: null,
        count: results.length,
      });
    }),
  );
  return seen;
}

describe("interview list: attendance, decision, packet and day sheet (U64)", () => {
  it("shows Attendance and Decision columns and the Open actions the server allows", async () => {
    serveList([
      makeInterview(1, {
        attendance: "present",
        decision: "qualified",
        batchId: "batch-1",
        can: { packet: true, attendance: false },
      }),
      makeInterview(2, { attendance: "absent", can: { packet: false, attendance: false } }),
      makeInterview(3, { attendance: null, can: { packet: true, attendance: false } }),
    ]);
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["recruiter"], ["interviews.view"]),
    });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Candidate 1");
    expect(within(table).getByRole("columnheader", { name: /Attendance/ })).toBeVisible();
    expect(within(table).getByRole("columnheader", { name: /Decision/ })).toBeVisible();
    const row1 = within(table).getByText("Candidate 1").closest("tr")!;
    expect(within(row1).getByText("Present")).toBeVisible();
    expect(within(row1).getByText("Qualified")).toBeVisible();
    expect(within(row1).getByRole("link", { name: "Open packet of Candidate 1" })).toHaveAttribute(
      "href",
      "/c/vdtc/interviews/iv-1/packet",
    );
    expect(
      within(row1).getByRole("link", { name: "Open day sheet for Candidate 1" }),
    ).toHaveAttribute("href", "/c/vdtc/interviews/day/batch-1");
    const row2 = within(table).getByText("Candidate 2").closest("tr")!;
    expect(within(row2).getByText("Absent")).toBeVisible();
    expect(within(row2).queryByRole("link", { name: /Open packet/ })).toBeNull();
    expect(within(row2).queryByRole("link", { name: /day sheet/ })).toBeNull();
    const row3 = within(table).getByText("Candidate 3").closest("tr")!;
    expect(within(row3).getByRole("link", { name: /Open packet/ })).toBeVisible();
    expect(within(row3).queryByRole("link", { name: /day sheet/ })).toBeNull();
  });

  it("has an inline Present / Absent for someone who may mark, and it posts the choice", async () => {
    serveList([makeInterview(1, { can: { packet: true, attendance: true }, isOpen: true })]);
    const posted: unknown[] = [];
    server.use(
      http.post("*/api/v1/c/vdtc/interviews/:id/attendance", async ({ request }) => {
        posted.push(await request.json());
        return HttpResponse.json(makeInterview(1));
      }),
    );
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["hiring_manager"], ["interviews.view", "interviews.attendance"]),
    });
    const group = await screen.findByRole("group", { name: "Attendance of Candidate 1" });
    await userEvent.setup().click(within(group).getByRole("button", { name: "Present" }));
    await waitFor(() => expect(posted).toEqual([{ attendance: "present" }]));
  });

  it("no attendance buttons where the server did not allow them, nor on a cancelled interview", async () => {
    serveList([
      makeInterview(1, { can: { packet: true, attendance: false } }),
      makeInterview(2, { can: { packet: true, attendance: true }, state: "cancelled" }),
    ]);
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["hr_admin"], ["interviews.view", "interviews.attendance"]),
    });
    await screen.findByText("Candidate 1");
    expect(screen.queryByRole("group", { name: /Attendance of/ })).toBeNull();
  });
});

describe("My panels and the date scope (U64)", () => {
  const rows = [
    makeInterview(1, { jobId: "job-mine", jobTitle: "Audit Associate" }),
    makeInterview(2, { jobId: "job-other", jobTitle: "Tax Consultant" }),
  ];

  it("is the default for a panel member and sends mine=panel", async () => {
    const seen = serveList(rows);
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["panel_member"], ["interviews.view"]),
    });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Candidate 1");
    expect(within(table).queryByText("Candidate 2")).toBeNull();
    expect(screen.getByRole("button", { name: "My panels" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(seen.urls.some((u) => u.searchParams.get("mine") === "panel")).toBe(true);
  });

  it("is offered to staff who sit on a panel, who still see everything by default", async () => {
    const seen = serveList(rows);
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["hiring_manager"], ["interviews.view"]),
    });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Candidate 2");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "My panels" }));
    await waitFor(() => expect(within(table).queryByText("Candidate 2")).toBeNull());
    expect(within(table).getByText("Candidate 1")).toBeVisible();
    expect(seen.urls.at(-1)?.searchParams.get("mine")).toBe("panel");
  });

  it("is not offered to staff who hold no panel seat", async () => {
    mockInterviewApi();
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", ({ request }) => {
        const mine = new URL(request.url).searchParams.get("mine") === "panel";
        const results = mine ? [] : rows;
        return HttpResponse.json({
          results,
          nextCursor: null,
          prevCursor: null,
          count: results.length,
        });
      }),
    );
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["recruiter"], ["interviews.view"]),
    });
    await screen.findByText("Candidate 2");
    expect(screen.queryByRole("button", { name: "My panels" })).toBeNull();
  });

  it("Today and Upcoming narrow by the start date", async () => {
    const seen = serveList(rows);
    renderWithProviders(<InterviewsPage />, {
      ...opts,
      me: meWith(["hr_admin"], ["interviews.view"]),
    });
    await screen.findByText("Candidate 2");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Today" }));
    await waitFor(() => {
      const last = seen.urls.at(-1)!;
      expect(last.searchParams.get("startsAt_from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(last.searchParams.get("startsAt_to")).toBe(last.searchParams.get("startsAt_from"));
    });
    await user.click(screen.getByRole("button", { name: "Upcoming" }));
    await waitFor(() => {
      const last = seen.urls.at(-1)!;
      expect(last.searchParams.get("startsAt_from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(last.searchParams.get("startsAt_to")).toBeNull();
    });
  });
});

describe("the drawer's Interviews tab (U64)", () => {
  it("has Open packet and Open day sheet for each interview that allows them", async () => {
    mockInterviewApi();
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({
          results: [
            makeInterview(1, { batchId: "batch-1", can: { packet: true, attendance: true } }),
          ],
          nextCursor: null,
          prevCursor: null,
          count: 1,
        }),
      ),
    );
    renderWithProviders(<InterviewsTab company="vdtc" applicationId="app-1" />, {
      ...opts,
      me: meWith(["hr_admin"], ["interviews.view"]),
    });
    expect(await screen.findByRole("link", { name: /Open packet of Candidate 1/ })).toHaveAttribute(
      "href",
      "/c/vdtc/interviews/iv-1/packet",
    );
    expect(screen.getByRole("link", { name: /Open day sheet for Candidate 1/ })).toHaveAttribute(
      "href",
      "/c/vdtc/interviews/day/batch-1",
    );
  });
});

describe("bulk Schedule interview result (U64)", () => {
  function setup(batchId: string | null) {
    const rows = [makeRow(1, { stage: "shortlisted" })];
    mockPipeline(rows);
    const schedule: ApplicantAction = {
      id: "fake-schedule",
      label: "Fake schedule",
      order: 5,
      permission: "applications.read",
      eligible: () => true,
      Bulk: ({ onDone }) => (
        <button
          onClick={() =>
            onDone({
              succeeded: 1,
              failed: 0,
              results: [{ id: "app-1", ok: true }],
              ...({ batchId } as object),
            })
          }
        >
          Send fake
        </button>
      ),
    };
    renderWithProviders(
      <ApplicantsPage tabs={applicantTabs} actions={[...pipelineActions, schedule]} />,
      {
        me: makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] }),
        route: "/c/vdtc/applicants",
        path: "/c/:company/applicants",
      },
    );
  }

  it("links to the day sheet when the answer names the day", async () => {
    setup("batch-9");
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    await user.click(await screen.findByRole("button", { name: "Fake schedule" }));
    await user.click(await screen.findByRole("button", { name: "Send fake" }));
    const dialog = await screen.findByRole("dialog", { name: /1 succeeded, 0 failed/ });
    expect(within(dialog).getByRole("link", { name: "Open day sheet" })).toHaveAttribute(
      "href",
      "/c/vdtc/interviews/day/batch-9",
    );
  });

  it("has no link when no day was created", async () => {
    setup(null);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    await user.click(await screen.findByRole("button", { name: "Fake schedule" }));
    await user.click(await screen.findByRole("button", { name: "Send fake" }));
    const dialog = await screen.findByRole("dialog", { name: /1 succeeded, 0 failed/ });
    expect(within(dialog).queryByRole("link", { name: "Open day sheet" })).toBeNull();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { Route, Routes, useLocation } from "react-router";
import type { JobDetail } from "@/api/hooks/jobs";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import JobBoardRedirect from "../../pipeline/pages/JobBoardRedirect";
import { makeInterview } from "../../interviews/testData";
import { makeRow, mockPipeline } from "../../pipeline/testData";
import JobPage from "./JobPage";
import { STAFF_PERMISSIONS, makeLiveJob, mockJobPage } from "./testData";

vi.setConfig({ testTimeout: 60_000 });
beforeEach(() => window.localStorage.clear());

function setup(
  job: JobDetail,
  { permissions = STAFF_PERMISSIONS, route = `/c/vdtc/jobs/${job.id}` } = {},
) {
  mockPipeline([makeRow(1)]);
  mockJobPage(job);
  const interviewUrls: URL[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/interviews", ({ request }) => {
      interviewUrls.push(new URL(request.url));
      return HttpResponse.json({
        results: [makeInterview(1)],
        nextCursor: null,
        prevCursor: null,
        count: 1,
      });
    }),
    http.get("*/api/v1/c/vdtc/assessments*", () => HttpResponse.json({}, { status: 404 })),
    http.get("*/api/v1/c/vdtc/jobs/job-1/assessment", () =>
      HttpResponse.json({ exists: true, jobId: "job-1" }),
    ),
    http.get("*/api/v1/c/vdtc/stage-templates", () => HttpResponse.json({ results: [] })),
  );
  const view = renderWithProviders(<JobPage />, {
    me: makeMe({ companies: [makeCompany({ permissions })] }),
    route,
    path: "/c/:company/jobs/:id",
  });
  return { ...view, interviewUrls };
}

describe("Overview tab", () => {
  it("writes out every count, the dates, the people and the rounds", async () => {
    setup(makeLiveJob(), { route: "/c/vdtc/jobs/job-1?view=overview" });
    const funnel = await screen.findByRole("region", { name: "Applicant funnel" });
    expect(await within(funnel).findByText("11 open of 17 applications")).toBeInTheDocument();
    const shortlisted = within(funnel).getByText("Shortlisted").closest("li") as HTMLElement;
    expect(within(shortlisted).getByText("3")).toBeInTheDocument();
    expect(
      within(funnel).getByText(/Closed: Rejected 4, Withdrawn 1, Offer declined 0/),
    ).toBeInTheDocument();
    const dates = screen.getByRole("region", { name: "Key dates" });
    expect(within(dates).getByText("30-11-2026")).toBeInTheDocument();
    expect(within(dates).getByText("01-12-2026")).toBeInTheDocument();
    expect(within(dates).getByText("31-12-2026")).toBeInTheDocument();
    expect(within(dates).getByText(/Published by Asha Verma/)).toBeInTheDocument();
    const people = screen.getByRole("region", { name: "People" });
    expect(within(people).getByText("Meera Nair")).toBeInTheDocument();
    expect(within(people).getByText("Ravi Iyer")).toBeInTheDocument();
    expect(within(people).getByText("Asha Rao")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Interview rounds" })).getByText("Technical"),
    ).toBeInTheDocument();
  });

  it("leaves the funnel out for someone without applications.read", async () => {
    setup(makeLiveJob(), {
      permissions: ["jobs.view", "interviews.view"],
      route: "/c/vdtc/jobs/job-1?view=overview",
    });
    await screen.findByRole("region", { name: "Key dates" });
    expect(screen.queryByRole("region", { name: "Applicant funnel" })).not.toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = setup(makeLiveJob(), { route: "/c/vdtc/jobs/job-1?view=overview" });
    await screen.findByText("11 open of 17 applications");
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("Interviews tab", () => {
  it("lists only this job: jobId is pinned and a URL jobId is ignored", async () => {
    const { interviewUrls } = setup(makeLiveJob(), {
      route: "/c/vdtc/jobs/job-1?view=interviews&job-interviews.jobId=other-job",
    });
    await screen.findByText("Candidate 1");
    expect(interviewUrls.length).toBeGreaterThan(0);
    for (const url of interviewUrls) expect(url.searchParams.get("jobId")).toBe("job-1");
    const table = screen.getByRole("grid", { name: "Interviews" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .some((h) => /^Job/.test(h.textContent ?? "")),
    ).toBe(false);
  });

  it("opens the clicked applicant in a drawer on the job page, not on the company page", async () => {
    let search = "";
    let path = "";
    function Spy() {
      const l = useLocation();
      search = l.search;
      path = l.pathname;
      return null;
    }
    mockPipeline([makeRow(1)]);
    mockJobPage(makeLiveJob());
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({
          results: [makeInterview(1)],
          nextCursor: null,
          prevCursor: null,
          count: 1,
        }),
      ),
    );
    renderWithProviders(
      <>
        <JobPage />
        <Spy />
      </>,
      {
        me: makeMe({ companies: [makeCompany({ permissions: STAFF_PERMISSIONS })] }),
        route: "/c/vdtc/jobs/job-1?view=interviews",
        path: "/c/:company/jobs/:id",
      },
    );
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    expect(await screen.findByRole("complementary", { name: "Applicant details" })).toBeVisible();
    expect(path).toBe("/c/vdtc/jobs/job-1");
    expect(search).toContain("open=app-1");
    expect(search).toContain("tab=interviews");
  });

  it("does not show an application of another job passed as ?open=", async () => {
    let search = "";
    function Spy() {
      search = useLocation().search;
      return null;
    }
    mockPipeline([makeRow(1), makeRow(9, { jobId: "job-2" })]);
    mockJobPage(makeLiveJob());
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
      ),
    );
    renderWithProviders(
      <>
        <JobPage />
        <Spy />
      </>,
      {
        me: makeMe({ companies: [makeCompany({ permissions: STAFF_PERMISSIONS })] }),
        route: "/c/vdtc/jobs/job-1?view=interviews&open=app-9&tab=interviews",
        path: "/c/:company/jobs/:id",
      },
    );
    await waitFor(() => expect(search).not.toContain("open=app-9"));
    expect(
      screen.queryByRole("complementary", { name: "Applicant details" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/VDTC-AUD-2026-0009/)).not.toBeInTheDocument();
  });

  it("is the panel-only default view and shows the same pinned grid", async () => {
    const { interviewUrls } = setup(makeLiveJob({ panelOnly: true }), {
      permissions: ["interviews.view"],
    });
    await screen.findByText("Candidate 1");
    expect(interviewUrls[0]?.searchParams.get("jobId")).toBe("job-1");
  });

  it("has no accessibility violations", async () => {
    const { container } = setup(makeLiveJob(), { route: "/c/vdtc/jobs/job-1?view=interviews" });
    await screen.findByText("Candidate 1");
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("Details tab", () => {
  it("shows the post as candidates see it and the team-only facts", async () => {
    setup(makeLiveJob(), { route: "/c/vdtc/jobs/job-1?view=details" });
    expect(
      await screen.findByRole("article", { name: "Job details as candidates see them" }),
    ).toBeInTheDocument();
    const facts = screen.getByRole("region", { name: "For the team only" });
    expect(within(facts).getByText(/Public: listed on the careers page/)).toBeInTheDocument();
    expect(within(facts).getByText("One per email address")).toBeInTheDocument();
    expect(await within(facts).findByText("Yes, set up")).toBeInTheDocument();
  });

  it("makes no staff-only request for a panel-only viewer, on Details or Interviews", async () => {
    const seen: string[] = [];
    const onRequest = ({ request }: { request: Request }) => {
      seen.push(new URL(request.url).pathname);
    };
    server.events.on("request:start", onRequest);
    try {
      setup(makeLiveJob({ panelOnly: true }), {
        permissions: ["interviews.view"],
        route: "/c/vdtc/jobs/job-1?view=details",
      });
      await screen.findByRole("article", { name: "Job details as candidates see them" });
      expect(screen.queryByText("Test set")).not.toBeInTheDocument();
      const user = userEvent.setup();
      await user.click(screen.getByRole("tab", { name: "Interviews" }));
      await screen.findByText("Candidate 1");
    } finally {
      server.events.removeListener("request:start", onRequest);
    }
    expect(seen.some((p) => p.endsWith("/jobs/job-1"))).toBe(true);
    expect(seen.some((p) => p.endsWith("/interviews"))).toBe(true);
    const staffOnly = seen.filter((p) =>
      /\/assessment$|\/stage-templates|\/applications\/job-options|\/stage-counts|\/board\/|\/stage-options|\/applications$/.test(
        p,
      ),
    );
    expect(staffOnly).toEqual([]);
  });

  it("has no accessibility violations", async () => {
    const { container } = setup(makeLiveJob(), { route: "/c/vdtc/jobs/job-1?view=details" });
    await screen.findByRole("article", { name: "Job details as candidates see them" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("tab navigation", () => {
  it("opens on Applicants for staff, and switching a view clears the old view's URL state", async () => {
    let search = "";
    function Spy() {
      search = useLocation().search;
      return null;
    }
    mockPipeline([makeRow(1)]);
    mockJobPage(makeLiveJob());
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
      ),
    );
    renderWithProviders(
      <>
        <JobPage />
        <Spy />
      </>,
      {
        me: makeMe({ companies: [makeCompany({ permissions: STAFF_PERMISSIONS })] }),
        route: "/c/vdtc/jobs/job-1?stage=shortlisted&open=app-1",
        path: "/c/:company/jobs/:id",
      },
    );
    expect(await screen.findByRole("tab", { name: "Applicants", selected: true })).toBeVisible();
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Interviews" }));
    await waitFor(() => expect(search).toBe("?view=interviews"));
  });
});

describe("jobs/:id/board redirect", () => {
  function Where() {
    const l = useLocation();
    return <p data-testid="where">{`${l.pathname}${l.search}`}</p>;
  }
  function board(permissions: string[]) {
    renderWithProviders(
      <Routes>
        <Route path="/c/:company/jobs/:id/board" element={<JobBoardRedirect />} />
        <Route path="/c/:company/jobs/:id" element={<Where />} />
      </Routes>,
      {
        me: makeMe({ companies: [makeCompany({ permissions })] }),
        route: "/c/vdtc/jobs/job-1/board",
        path: "*",
      },
    );
  }

  it("sends the old board link to the job page's Board layout", async () => {
    board(STAFF_PERMISSIONS);
    expect(await screen.findByTestId("where")).toHaveTextContent(
      "/c/vdtc/jobs/job-1?view=applicants&layout=board",
    );
  });
});

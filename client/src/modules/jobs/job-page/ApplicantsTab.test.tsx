import { useQueryClient } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLocation } from "react-router";
import type { ApplicationRow } from "@/api/hooks/applications";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { applicantActions as interviewActions } from "../../interviews/applicantActions";
import { mockInterviewApi } from "../../interviews/testData";
import { applicantActions as pipelineActions } from "../../pipeline/applicantActions";
import { applicantTabs } from "../../pipeline/applicantTabs";
import { makeRow, mockPipeline } from "../../pipeline/testData";
import { ApplicantsTab } from "./ApplicantsTab";
import { STAFF_PERMISSIONS, makeCounts, makeLiveJob } from "./testData";

vi.setConfig({ testTimeout: 60_000 });
beforeEach(() => window.localStorage.clear());

const actions = [...pipelineActions, ...interviewActions];
const job = makeLiveJob();
const rows = [
  makeRow(1),
  makeRow(2, { stage: "shortlisted", stageLabel: "Shortlisted" }),
  makeRow(3, { stage: "shortlisted", stageLabel: "Shortlisted" }),
];

function Where() {
  const l = useLocation();
  return <p data-testid="where">{`${l.pathname}${l.search}`}</p>;
}

function CacheHandle({ onClient }: { onClient(c: ReturnType<typeof useQueryClient>): void }) {
  onClient(useQueryClient());
  return null;
}

interface Setup {
  urls: URL[];
  client: () => ReturnType<typeof useQueryClient>;
}

function setup(
  { permissions = [...STAFF_PERMISSIONS, "interviews.manage"], route = "/c/vdtc/jobs/job-1" } = {},
  data: ApplicationRow[] = rows,
): Setup {
  mockPipeline(data);
  mockInterviewApi();
  const urls: URL[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/applications/stage-counts/job-1", () =>
      HttpResponse.json(makeCounts()),
    ),
    http.get("*/api/v1/c/vdtc/applications", ({ request }) => {
      const url = new URL(request.url);
      urls.push(url);
      const stage = url.searchParams.get("stage");
      const list = stage ? data.filter((r) => stage.split(",").includes(r.stage)) : data;
      return HttpResponse.json({
        results: list,
        nextCursor: null,
        prevCursor: null,
        count: list.length,
      });
    }),
  );
  let client: ReturnType<typeof useQueryClient> | undefined;
  renderWithProviders(
    <>
      <ApplicantsTab company="vdtc" job={job} tabs={applicantTabs} actions={actions} />
      <Where />
      <CacheHandle onClient={(c) => (client = c)} />
    </>,
    {
      me: makeMe({ companies: [makeCompany({ permissions })] }),
      route,
      path: "/c/:company/jobs/:id",
    },
  );
  return {
    urls,
    client: () => {
      if (!client) throw new Error("no client");
      return client;
    },
  };
}

const last = (urls: URL[]) => urls[urls.length - 1] as URL;

describe("Applicants tab", () => {
  it("shows a tab for each stage with its count, All open first and Closed last", async () => {
    setup();
    const tabs = await screen.findByRole("tablist", { name: "Applicant stages" });
    await within(tabs).findByRole("tab", { name: "Shortlisted (3)" });
    const names = within(tabs)
      .getAllByRole("tab")
      .map((t) => t.textContent);
    expect(names).toEqual([
      "All open (11)",
      "Applied (5)",
      "Screening (2)",
      "Shortlisted (3)",
      "Phone screen (1)",
      "Interview (0)",
      "Documents (0)",
      "Offer (0)",
      "Hired (1)",
      "Closed (5)",
    ]);
    expect(within(tabs).getByRole("tab", { name: "All open (11)", selected: true })).toBeVisible();
  });

  it("pins the job and open=true on the first tab, and the stage on a stage tab", async () => {
    const { urls } = setup();
    await screen.findByText("Candidate 1");
    expect(last(urls).searchParams.get("job")).toBe("job-1");
    expect(last(urls).searchParams.get("open")).toBe("true");
    expect(last(urls).searchParams.get("stage")).toBeNull();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Shortlisted (3)" }));
    await waitFor(() => expect(last(urls).searchParams.get("stage")).toBe("shortlisted"));
    expect(last(urls).searchParams.get("job")).toBe("job-1");
    expect(last(urls).searchParams.get("open")).toBeNull();
    expect(screen.getByTestId("where")).toHaveTextContent("stage=shortlisted");
    await user.click(await screen.findByRole("tab", { name: "Closed (5)" }));
    await waitFor(() =>
      expect(last(urls).searchParams.get("stage")).toBe("rejected,withdrawn,offer_declined"),
    );
  });

  it("ignores a job or open in the URL's own grid names: the pinned params win", async () => {
    const { urls } = setup({
      permissions: STAFF_PERMISSIONS,
      route: "/c/vdtc/jobs/job-1?job-applicants.job=other-job&job-applicants.open=false",
    });
    await screen.findByText("Candidate 1");
    for (const url of urls) {
      expect(url.searchParams.get("job")).toBe("job-1");
      expect(url.searchParams.get("open")).toBe("true");
    }
  });

  it("does not send an unknown ?stage= to the API: it falls back to All open", async () => {
    const { urls } = setup({
      permissions: STAFF_PERMISSIONS,
      route: "/c/vdtc/jobs/job-1?stage=%27%3B--",
    });
    await screen.findByText("Candidate 1");
    for (const url of urls) {
      expect(url.searchParams.get("stage")).toBeNull();
      expect(url.searchParams.get("open")).toBe("true");
    }
  });

  it("drops the Job and Department columns and the stage filter, which the tabs replace", async () => {
    setup();
    await screen.findByText("Candidate 1");
    const table = screen.getByRole("grid", { name: /Applicants/ });
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((h) => h.textContent ?? "");
    expect(headers.some((h) => /^Job/.test(h))).toBe(false);
    expect(headers.some((h) => /Department/.test(h))).toBe(false);
    expect(headers.some((h) => /Stage/.test(h))).toBe(true);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Filters/ }));
    const panel = await screen.findByRole("dialog");
    expect(within(panel).queryByText("Job")).not.toBeInTheDocument();
    expect(within(panel).queryByText("Stage")).not.toBeInTheDocument();
    expect(within(panel).getByText("Applied")).toBeInTheDocument();
  });

  it("opens Schedule interview for the rows selected on the Shortlisted tab, with this job's rounds", async () => {
    setup();
    const jobsAsked: string[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/jobs/:id", ({ params }) => {
        jobsAsked.push(String(params["id"]));
        return HttpResponse.json({
          id: params["id"],
          title: "Audit Associate",
          rounds: [{ no: 1, name: "Technical" }],
        });
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Shortlisted (3)" }));
    await screen.findByText("Candidate 2");
    expect(screen.queryByText("Candidate 1")).not.toBeInTheDocument();
    await user.click(
      await screen.findByRole("checkbox", { name: /Select application VDTC-AUD-2026-0002/ }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: /Select application VDTC-AUD-2026-0003/ }),
    );
    await user.click(await screen.findByRole("button", { name: "Schedule interview" }));
    const confirm = screen.queryByRole("alertdialog");
    if (confirm)
      await user.click(within(confirm).getByRole("button", { name: /Schedule interview/ }));
    await screen.findByRole("dialog", { name: /Schedule interviews for 2/ });
    await waitFor(() => expect(jobsAsked).toContain("job-1"));
    expect(jobsAsked.every((id) => id === "job-1")).toBe(true);
  });

  it("closes the drawer and drops ?open= when the application belongs to another job", async () => {
    setup({ permissions: STAFF_PERMISSIONS, route: "/c/vdtc/jobs/job-1?open=app-9" }, [
      ...rows,
      makeRow(9, { jobId: "job-2" }),
    ]);
    await waitFor(() =>
      expect(screen.getByTestId("where").textContent).not.toContain("open=app-9"),
    );
    expect(
      screen.queryByRole("complementary", { name: "Applicant details" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /VDTC-AUD-2026-0009/ })).not.toBeInTheDocument();
  });

  it("keeps the drawer for an application of this job opened from the URL", async () => {
    setup({ permissions: STAFF_PERMISSIONS, route: "/c/vdtc/jobs/job-1?open=app-2" });
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0002/ }),
    ).toBeInTheDocument();
  });

  it("walks J and K through this job's list only, not a newer cached list of another job", async () => {
    const { client } = setup({ permissions: STAFF_PERMISSIONS, route: "/c/vdtc/jobs/job-1" });
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0001/ });
    // A list of another job, cached later and not on screen.
    client().setQueryData(
      ["applications", "vdtc", "list", "/applications", { job: "job-2", open: "true" }],
      {
        results: [{ id: "app-1" }, { id: "foreign-9" }],
        count: 2,
        nextCursor: null,
        prevCursor: null,
      },
    );
    await user.keyboard("j");
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0002/ }),
    ).toBeInTheDocument();
  });

  it("switches to the Board, hides the stage tabs and asks for this job's board", async () => {
    setup();
    let boardCalls = 0;
    server.use(
      http.get("*/api/v1/c/vdtc/applications/board/job-1", () => {
        boardCalls += 1;
        return HttpResponse.json({
          job: { id: "job-1", title: "Audit Associate", state: "published" },
          columns: [
            {
              stage: "applied",
              label: "Applied",
              movable: true,
              count: 0,
              hasMore: false,
              cards: [],
            },
          ],
          closed: [],
        });
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Board" }));
    await waitFor(() => expect(boardCalls).toBe(1));
    expect(screen.queryByRole("tablist", { name: "Applicant stages" })).not.toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("layout=board");
    await user.click(screen.getByRole("button", { name: "List" }));
    expect(await screen.findByRole("tablist", { name: "Applicant stages" })).toBeInTheDocument();
  });

  it("has no accessibility violations, with the drawer open", async () => {
    setup();
    const user = userEvent.setup();
    await screen.findByRole("tab", { name: "Shortlisted (3)" });
    await user.click(await screen.findByText("Candidate 1"));
    await screen.findByRole("complementary", { name: "Applicant details" });
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("offers no Board switch without applications.read", async () => {
    setup({ permissions: ["interviews.view"], route: "/c/vdtc/jobs/job-1?layout=board" });
    await screen.findByRole("tablist", { name: "Applicant stages" });
    expect(screen.queryByRole("button", { name: "Board" })).not.toBeInTheDocument();
  });
});

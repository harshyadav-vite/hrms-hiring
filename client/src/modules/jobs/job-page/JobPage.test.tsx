import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLocation } from "react-router";
import type { JobDetail } from "@/api/hooks/jobs";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import JobPage from "./JobPage";
import { STAFF_PERMISSIONS, makeLiveJob, mockJobPage } from "./testData";

vi.setConfig({ testTimeout: 30_000 });
beforeEach(() => window.localStorage.clear());

/** The builder is another route: this stands in for it so a redirect can be seen. */
function Host() {
  const { pathname } = useLocation();
  return pathname.endsWith("/build") ? <p>builder opened</p> : <JobPage />;
}

function setup(
  job: JobDetail,
  { permissions = STAFF_PERMISSIONS, route = `/c/vdtc/jobs/${job.id}` } = {},
) {
  mockJobPage(job);
  server.use(
    http.get("*/api/v1/c/vdtc/applications", () =>
      HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
    ),
    http.get("*/api/v1/c/vdtc/interviews", () =>
      HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
    ),
    http.get("*/api/v1/c/vdtc/applications/stage-options", () =>
      HttpResponse.json({ results: [] }),
    ),
  );
  return renderWithProviders(<Host />, {
    me: makeMe({ companies: [makeCompany({ permissions })] }),
    route,
    path: "/c/:company/jobs/:id/*",
  });
}

describe("JobPage header", () => {
  it("shows state, hired of openings and the closing date in DD-MM-YYYY", async () => {
    setup(makeLiveJob());
    expect(await screen.findByRole("heading", { level: 1, name: "Audit Associate" })).toBeVisible();
    const summary = screen.getByRole("region", { name: "Job summary" });
    expect(within(summary).getByText("Published")).toBeInTheDocument();
    expect(within(summary).getByText("Hired 1 of 3 openings")).toBeInTheDocument();
    expect(within(summary).getByText("Closing date 31-12-2026")).toBeInTheDocument();
  });

  it("shows a Rehire chip next to the state chip for a job made from a rehire requisition", async () => {
    setup(
      makeLiveJob({
        requisition: {
          id: "r2",
          number: "REQ-VDTC-2026-0002",
          roleTitle: "Auditor",
          openings: 1,
          reason: "rehire",
        },
      }),
    );
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    const summary = screen.getByRole("region", { name: "Job summary" });
    expect(within(summary).getByText("Rehire")).toBeInTheDocument();
    expect(within(summary).getByText("Published")).toBeInTheDocument();
  });

  it("shows no Rehire chip for other reasons, nor for a panel-only viewer (no requisition data)", async () => {
    const view = setup(
      makeLiveJob({
        requisition: {
          id: "r3",
          number: "REQ-VDTC-2026-0003",
          roleTitle: "Auditor",
          openings: 1,
          reason: "new_role",
        },
      }),
    );
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByText("Rehire")).not.toBeInTheDocument();
    view.unmount();
    setup(makeLiveJob({ panelOnly: true, requisition: null }), {
      permissions: ["interviews.view"],
    });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByText("Rehire")).not.toBeInTheDocument();
  });

  it("offers Edit job to someone who holds jobs.view, pointing at the builder", async () => {
    setup(makeLiveJob());
    const edit = await screen.findByRole("link", { name: "Edit job" });
    expect(edit).toHaveAttribute("href", "/c/vdtc/jobs/job-1/build");
    expect(screen.getByRole("button", { name: "QR code" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
  });

  it("hides Edit job without jobs.view", async () => {
    setup(makeLiveJob(), { permissions: ["applications.read", "interviews.view"] });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByRole("link", { name: "Edit job" })).not.toBeInTheDocument();
  });

  it("shows only the live-state actions the server lists, and none of the review steps", async () => {
    setup(makeLiveJob({ actions: ["pause", "close", "archive", "clone", "publish"] }));
    const group = await screen.findByRole("group", { name: "Post actions" });
    expect(within(group).getByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(within(group).getByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(within(group).queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();
    expect(within(group).queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  });

  it("pauses after a confirmation that names the post", async () => {
    const posted: string[] = [];
    let current = makeLiveJob();
    setup(current);
    server.use(
      // The post is refetched after the action: answer with its new state.
      http.get("*/api/v1/c/vdtc/jobs/job-1", () => HttpResponse.json(current)),
      http.post("*/api/v1/c/vdtc/jobs/job-1/pause", ({ request }) => {
        posted.push(new URL(request.url).pathname);
        current = makeLiveJob({ state: "paused", actions: ["resume", "close"] });
        return HttpResponse.json(current);
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Pause" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Pause "Audit Associate"\?/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(await screen.findByRole("button", { name: "Resume" })).toBeInTheDocument();
    expect(screen.getByText("Paused")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = setup(makeLiveJob());
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("JobPage access", () => {
  it("shows not found for a job the server does not give this user (404 and 403 alike)", async () => {
    for (const status of [404, 403]) {
      server.use(
        http.get("*/api/v1/c/vdtc/jobs/foreign-1", () =>
          HttpResponse.json({ code: "NOT_FOUND", title: "Not found", detail: "" }, { status }),
        ),
      );
      const { unmount } = renderWithProviders(<Host />, {
        me: makeMe({ companies: [makeCompany({ permissions: STAFF_PERMISSIONS })] }),
        route: "/c/vdtc/jobs/foreign-1",
        path: "/c/:company/jobs/:id/*",
      });
      expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
      unmount();
    }
  });

  it("never requests a path built from an id that is not a plain id", async () => {
    let called = 0;
    server.use(
      http.get("*/api/v1/*", () => {
        called += 1;
        return HttpResponse.json({});
      }),
    );
    renderWithProviders(<Host />, {
      me: makeMe({ companies: [makeCompany({ permissions: STAFF_PERMISSIONS })] }),
      route: "/c/vdtc/jobs/..%2F..%2Fme",
      path: "/c/:company/jobs/:id/*",
    });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(called).toBe(0);
  });

  it.each(["draft", "in_review", "approved"] as const)(
    "sends a %s post to the builder",
    async (state) => {
      setup(makeLiveJob({ state }));
      expect(await screen.findByText("builder opened")).toBeInTheDocument();
    },
  );

  it.each(["published", "paused", "closed", "archived"] as const)(
    "keeps a %s post on the job page",
    async (state) => {
      setup(makeLiveJob({ state }));
      expect(
        await screen.findByRole("heading", { level: 1, name: "Audit Associate" }),
      ).toBeInTheDocument();
      expect(screen.queryByText("builder opened")).not.toBeInTheDocument();
    },
  );

  it("gives a panel-only viewer Interviews and Details, no Edit job, QR, link or state actions", async () => {
    setup(makeLiveJob({ panelOnly: true, actions: ["pause", "close"] }), {
      permissions: ["interviews.view"],
    });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    const tabs = screen.getByRole("tablist", { name: "Job sections" });
    expect(
      within(tabs)
        .getAllByRole("tab")
        .map((t) => t.textContent),
    ).toEqual(["Interviews", "Details"]);
    expect(within(tabs).getByRole("tab", { name: "Interviews", selected: true })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Edit job" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "QR code" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Post actions" })).not.toBeInTheDocument();
  });

  it("falls back to Interviews when a panel-only viewer asks for the Applicants view in the URL", async () => {
    setup(makeLiveJob({ panelOnly: true }), {
      permissions: ["interviews.view", "applications.read"],
      route: "/c/vdtc/jobs/job-1?view=applicants&layout=board",
    });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByRole("tab", { name: "Applicants" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Interviews", selected: true })).toBeVisible();
  });
});

import { ThemeProvider } from "@mui/material/styles";
import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router";
import type { Editor } from "@tiptap/react";
import type { JobDetail } from "@/api/hooks/jobs";
import type { JobBuilderSection } from "@/app/registry-types";
import { createQueryClient, setQueryClient } from "@/app/queryClient";
import { ConfirmProvider } from "@/shared/components/confirm/ConfirmProvider";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe, signInAs } from "@/test/fixtures";
import { server } from "@/test/msw";
import { muiTheme } from "@/theme/muiTheme";
import { useReportBlocking } from "@/shared/hooks/useReportBlocking";
import { jobBuilderSections } from "../jobBuilderSections";
import { gatedChanges, toDetailsForm } from "../schemas";
import { JobBuilder } from "./JobBuilder";

const BASE = "*/api/v1/c/vdtc";
const PERMS = ["jobs.view", "jobs.create", "jobs.submit_review", "jobs.approve", "jobs.publish"];

function makeJob(over: Partial<JobDetail> = {}): JobDetail {
  return {
    id: "j1",
    companySlug: "vdtc",
    title: "Senior Auditor",
    slug: "senior-auditor",
    state: "draft",
    requisition: { id: "r1", number: "REQ-VDTC-2026-0001", roleTitle: "Auditor", openings: 3 },
    department: { id: "d1", name: "Audit" },
    locations: [{ id: "l1", name: "Delhi" }],
    employmentType: { id: "e1", name: "Full-time" },
    expMin: { years: 2, months: 6 },
    expMax: { years: 5, months: 0 },
    openings: 2,
    hiredCount: 0,
    salaryMin: 600000,
    salaryMax: 900000,
    showSalary: false,
    description: "<p>Lead audits.</p>",
    responsibilities: "",
    requirements: "",
    skills: ["Audit"],
    hiringManager: null,
    recruiters: [],
    panel: [
      { id: "u1", fullName: "Asha Rao" },
      { id: "u2", fullName: "Vik Mehta" },
    ],
    scoreMax: 10,
    rounds: [{ no: 1, name: "Interview" }],
    defaultSenderId: null,
    stageTemplateId: null,
    visibility: "public",
    oneApplicationPerEmail: true,
    confirmationMessage: "",
    closingAt: null,
    closingDate: null,
    publishedAt: null,
    publicUrl: "http://localhost:5173/careers/vdtc/jobs/senior-auditor",
    createdBy: { id: "u9", fullName: "Author" },
    createdAt: "2026-11-30T09:00:00Z",
    updatedAt: "2026-11-30T09:00:00Z",
    lastReview: null,
    readiness: { ready: true, missing: [], details: [] },
    actions: ["submit_review", "archive", "clone"],
    actionNotes: {},
    editable: true,
    readOnlyReason: "",
    panelOnly: false,
    ...over,
  };
}

function mockJob(job: JobDetail) {
  server.use(http.get(`${BASE}/jobs/${job.id}`, () => HttpResponse.json(job)));
}

function mockLookups() {
  const empty = { results: [], nextCursor: null, prevCursor: null, count: 0 };
  server.use(
    http.get(`${BASE}/masters/:kind`, () => HttpResponse.json(empty)),
    http.get(`${BASE}/jobs/people`, () => HttpResponse.json({ results: [] })),
    http.get(`${BASE}/jobs/eligible-requisitions`, () => HttpResponse.json({ results: [] })),
    http.get(`${BASE}/senders/options`, () => HttpResponse.json({ results: [] })),
  );
}

/** A section that always holds edits the builder cannot save. */
function Blocker({ report }: { report: ((reason: string | null) => void) | undefined }) {
  useReportBlocking(report, "Some edits are not saved.");
  return <p>component of blocker</p>;
}

const fake = (id: string, tab: JobBuilderSection["tab"]): JobBuilderSection => ({
  id,
  tab,
  order: 10,
  title: id,
  Component: () => <p>{`component of ${id}`}</p>,
});

/** Fake sections for every tab except tab 1, which uses the real DetailsSection when asked. */
const FAKES: JobBuilderSection[] = [
  fake("form", "form"),
  fake("test", "test-set"),
  fake("documents", "documents"),
];
const REAL = [...jobBuilderSections.filter((s) => s.id === "details"), ...FAKES];

function Where() {
  const l = useLocation();
  return <p data-testid="where">{`${l.pathname}${l.search}`}</p>;
}

/** Renders in a data router, as in the app (the builder's "leaving the page" guard needs one). */
function renderBuilder(sections: JobBuilderSection[], route = "/c/vdtc/jobs/j1/build") {
  signInAs(makeMe({ companies: [makeCompany({ permissions: PERMS })] }));
  const client = createQueryClient();
  setQueryClient(client);
  const router = createMemoryRouter(
    [
      {
        path: "/c/:company/jobs/:id/build",
        element: (
          <>
            <JobBuilder company="vdtc" jobId="j1" sections={sections} />
            <Where />
          </>
        ),
      },
      { path: "/c/:company/jobs", element: <p>Jobs list page</p> },
      { path: "/c/:company/jobs/:id", element: <p>Job page</p> },
    ],
    { initialEntries: [route] },
  );
  const result = render(
    <QueryClientProvider client={client}>
      <ThemeProvider theme={muiTheme}>
        <ConfirmProvider>
          <RouterProvider router={router} />
        </ConfirmProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return { router, ...result };
}

const publishedJob = () =>
  makeJob({
    state: "published",
    actions: ["pause", "close", "clone"],
    publishedAt: "2026-11-30T09:00:00Z",
  });

/** Records every PATCH body; `slowMs` holds each answer back (to make requests overlap). */
function trackPatches(slowMs = 0) {
  const patches: Array<Record<string, unknown>> = [];
  server.use(
    http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
      patches.push((await request.json()) as Record<string, unknown>);
      if (slowMs > 0) await delay(slowMs);
      return HttpResponse.json({
        ...makeJob({ state: "in_review", actions: ["clone"], editable: false }),
        sentBackToReview: true,
      });
    }),
  );
  return patches;
}

const where = () => screen.getByTestId("where").textContent ?? "";
/** The open tab (no ?tab= means the first). */
const openTab = () => new URLSearchParams(where().split("?")[1] ?? "").get("tab") ?? "details";
const leaveDialog = () =>
  screen.findByRole("alertdialog", { name: /unsaved changes on this tab/i });

beforeEach(() => window.localStorage.clear());

describe("Back / Next bar", () => {
  it("steps through the tabs with the next tab's name, and ends with Done", async () => {
    mockJob(makeJob());
    renderBuilder(
      FAKES.concat(
        fake("details", "details"),
        fake("panel", "panel"),
        fake("offer", "offer-settings"),
      ),
    );
    const user = userEvent.setup();
    const bar = await screen.findByRole("navigation", { name: "Builder steps" });
    expect(within(bar).queryByRole("button", { name: /Back/ })).not.toBeInTheDocument();
    await user.click(within(bar).getByRole("button", { name: "Next: Application form" }));
    await waitFor(() => expect(openTab()).toBe("form"));
    expect(screen.getByRole("tab", { name: /Application form/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("button", { name: "Back to Job details" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next: Test set" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Back to Job details" }));
    await waitFor(() => expect(openTab()).toBe("details"));
    // the last tab: no Next, a Done that goes back to the Jobs list
    await user.click(screen.getByRole("tab", { name: /Offer and settings/ }));
    expect(await screen.findByRole("button", { name: "Back to Documents" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Next/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
  });

  it("Done on the last tab goes to the Jobs list", async () => {
    mockJob(makeJob());
    const { router } = renderBuilder(FAKES.concat(fake("details", "details")));
    void router.navigate("/c/vdtc/jobs/j1/build?tab=offer-settings", { replace: true });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Done" }));
    expect(await screen.findByText("Jobs list page")).toBeInTheDocument();
  });

  it.each(["published", "paused", "closed", "archived"] as const)(
    "Done goes to the job page for a %s post, and the breadcrumb links to it",
    async (state) => {
      mockJob(makeJob({ state, actions: [] }));
      const { router } = renderBuilder(FAKES.concat(fake("details", "details")));
      void router.navigate("/c/vdtc/jobs/j1/build?tab=offer-settings", { replace: true });
      const user = userEvent.setup();
      const crumbs = await screen.findByRole("navigation", { name: "Breadcrumb" });
      expect(within(crumbs).getByRole("link", { name: "Job page" })).toHaveAttribute(
        "href",
        "/c/vdtc/jobs/j1",
      );
      await user.click(await screen.findByRole("button", { name: "Done" }));
      expect(await screen.findByText("Job page")).toBeInTheDocument();
    },
  );

  it("has no Job page breadcrumb for a draft", async () => {
    mockJob(makeJob());
    renderBuilder(FAKES.concat(fake("details", "details")));
    const crumbs = await screen.findByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumbs).queryByRole("link", { name: "Job page" })).not.toBeInTheDocument();
  });

  it("moves focus into the new tab's panel after Next", async () => {
    mockJob(makeJob());
    renderBuilder(FAKES.concat(fake("details", "details")));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Next: Application form" }));
    await waitFor(() => expect(screen.getByRole("tabpanel")).toHaveFocus());
    expect(screen.getByText("component of form")).toBeInTheDocument();
  });

  it("goes straight on for a draft: its edits autosave, nothing to ask", async () => {
    mockJob(makeJob());
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(await screen.findByText("component of form")).toBeInTheDocument();
    // leaving the tab sends the pending autosave
    // (a slow machine may send a partial title first: the last request carries the final one)
    await waitFor(() => expect(patches.at(-1)).toMatchObject({ title: "Senior Auditor II" }));
  });

  it("is free of accessibility violations", async () => {
    mockJob(makeJob());
    renderBuilder(FAKES.concat(fake("details", "details")));
    const bar = await screen.findByRole("navigation", { name: "Builder steps" });
    expect(await axeViolations(bar)).toEqual([]);
  });
});

describe("unsaved changes on this tab", () => {
  async function typeGatedEdit() {
    mockJob(publishedJob());
    mockLookups();
    const patches = trackPatches();
    const view = renderBuilder(REAL);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    return { user, patches, view };
  }

  it("asks before Next when review-gated edits on a published post are unsaved; Stay keeps them", async () => {
    const { user, patches } = await typeGatedEdit();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    const dialog = await leaveDialog();
    expect(
      within(dialog).getByText(/title need a new review and are not saved yet/),
    ).toBeInTheDocument();
    // Stay is the default focus
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Stay on this tab" })).toHaveFocus(),
    );
    await user.click(within(dialog).getByRole("button", { name: "Stay on this tab" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await waitFor(() => expect(openTab()).toBe("details"));
    expect(screen.getByRole("textbox", { name: /Job title/ })).toHaveValue("Senior Auditor II");
    expect(patches).toHaveLength(0);
  });

  it("Escape also stays", async () => {
    const { user } = await typeGatedEdit();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    await leaveDialog();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await waitFor(() => expect(openTab()).toBe("details"));
  });

  it("Discard moves on and drops the edits without saving them", async () => {
    const { user, patches } = await typeGatedEdit();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("component of form")).toBeInTheDocument();
    await waitFor(() => expect(openTab()).toBe("form"));
    await user.click(screen.getByRole("button", { name: "Back to Job details" }));
    expect(await screen.findByRole("textbox", { name: /Job title/ })).toHaveValue("Senior Auditor");
    await new Promise((r) => setTimeout(r, 300));
    expect(patches).toHaveLength(0);
  });

  it("Save and send back to review runs the gated save, then moves on", async () => {
    const { user, patches } = await typeGatedEdit();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    const dialog = await leaveDialog();
    expect(within(dialog).getByText(/sends this post back to review/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save and send back to review" }));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toMatchObject({ title: "Senior Auditor II" });
    expect(await screen.findByText("component of form")).toBeInTheDocument();
    await waitFor(() => expect(openTab()).toBe("form"));
  });

  it("stays on the tab when the save fails, so the errors can be read", async () => {
    mockJob(publishedJob());
    mockLookups();
    server.use(
      http.patch(`${BASE}/jobs/j1`, () =>
        HttpResponse.json(
          {
            type: "about:blank",
            title: "Conflict",
            status: 409,
            code: "STALE_WRITE",
            detail: "Changed elsewhere.",
          },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    renderBuilder(REAL);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    await user.click(
      within(await leaveDialog()).getByRole("button", { name: "Save and send back to review" }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await waitFor(() => expect(openTab()).toBe("details"));
    expect(screen.getByRole("textbox", { name: /Job title/ })).toHaveValue("Senior Auditor II");
  });

  it("asks from the tab strip and from the review bar's links too", async () => {
    const { user } = await typeGatedEdit();
    await user.click(screen.getByRole("tab", { name: /Documents/ }));
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Stay on this tab" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await waitFor(() => expect(openTab()).toBe("details"));
    await user.click(screen.getByRole("tab", { name: /Documents/ }));
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("component of documents")).toBeInTheDocument();
  });

  it("asks before leaving the builder for another page", async () => {
    mockJob(publishedJob());
    mockLookups();
    trackPatches();
    const { router } = renderBuilder(REAL);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    void router.navigate("/c/vdtc/jobs");
    const dialog = await leaveDialog();
    await user.click(within(dialog).getByRole("button", { name: "Stay on this tab" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/c/vdtc/jobs/j1/build");
    void router.navigate("/c/vdtc/jobs");
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("Jobs list page")).toBeInTheDocument();
  });

  it("does not ask before leaving the builder when nothing is unsaved", async () => {
    mockJob(publishedJob());
    mockLookups();
    const { router } = renderBuilder(REAL);
    await screen.findByRole("textbox", { name: /Job title/ });
    void router.navigate("/c/vdtc/jobs");
    expect(await screen.findByText("Jobs list page")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("offers only Stay and Discard for a section that cannot save its edits, and clears when it unmounts", async () => {
    mockJob(makeJob());
    function Stuck({ onBlockingChange }: { onBlockingChange?: (r: string | null) => void }) {
      useReportBlocking(
        onBlockingChange,
        "Someone else changed this form, so your recent edits were not saved.",
      );
      return <p>component of stuck</p>;
    }
    const stuck: JobBuilderSection = {
      id: "stuck",
      tab: "form",
      order: 10,
      title: "stuck",
      Component: (p) => (
        <Stuck {...(p.onBlockingChange ? { onBlockingChange: p.onBlockingChange } : {})} />
      ),
    };
    renderBuilder(
      [stuck, fake("test", "test-set"), fake("details", "details")],
      "/c/vdtc/jobs/j1/build?tab=form",
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Next: Test set" }));
    const dialog = await leaveDialog();
    expect(within(dialog).getByText(/Someone else changed this form/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Save/ })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/changes are lost/)).toBeInTheDocument();
    expect(await axeViolations(dialog)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("component of test")).toBeInTheDocument();
    // the stuck section is gone: moving on again asks nothing
    await user.click(screen.getByRole("button", { name: "Next: Panel and scoring" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await waitFor(() => expect(openTab()).toBe("panel"));
  });

  it("Save and send back to review while leaving the builder saves first, then navigates", async () => {
    mockJob(publishedJob());
    mockLookups();
    const seen: Array<{ body: Record<string, unknown>; path: string }> = [];
    let currentPath = () => "";
    server.use(
      http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
        seen.push({
          body: (await request.json()) as Record<string, unknown>,
          path: currentPath(),
        });
        return HttpResponse.json({
          ...makeJob({ state: "in_review", actions: ["clone"], editable: false }),
          sentBackToReview: true,
        });
      }),
    );
    const { router } = renderBuilder(REAL);
    currentPath = () => router.state.location.pathname;
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    void router.navigate("/c/vdtc/jobs");
    await user.click(
      within(await leaveDialog()).getByRole("button", { name: "Save and send back to review" }),
    );
    expect(await screen.findByText("Jobs list page")).toBeInTheDocument();
    expect(seen).toHaveLength(1);
    expect(seen[0]?.body).toMatchObject({ title: "Senior Auditor II" });
    // the request went out while the builder was still the current page
    expect(seen[0]?.path).toBe("/c/vdtc/jobs/j1/build");
  });

  it("sends one request, not two, when a gated save is made together with other edits", async () => {
    mockJob(publishedJob());
    mockLookups();
    // Slow answers keep the explicit save in flight past the 800 ms autosave delay: the autosave of
    // the openings edit must wait for it and then find nothing left to send.
    const patches = trackPatches(1200);
    renderBuilder(REAL);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    const openings = screen.getByRole("textbox", { name: /Openings/ });
    await user.clear(openings);
    await user.type(openings, "1");
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    await user.click(
      within(await leaveDialog()).getByRole("button", { name: "Save and send back to review" }),
    );
    expect(await screen.findByText("component of form")).toBeInTheDocument();
    // leaving the tab must not send the non-gated part again with the old version stamp
    await new Promise((r) => setTimeout(r, 2500));
    // The opening count goes out exactly once (an earlier autosave or the explicit save, never both),
    // and the explicit save is the last request.
    expect(patches.filter((p) => "openings" in p)).toHaveLength(1);
    expect(patches.at(-1)).toMatchObject({ title: "Senior Auditor II" });
  }, 40_000);

  it("asks on Done too, and stays or discards", async () => {
    mockJob(makeJob());
    const stuck: JobBuilderSection = {
      id: "stuck",
      tab: "offer-settings",
      order: 10,
      title: "stuck",
      Component: (p) => <Blocker report={p.onBlockingChange} />,
    };
    const { router } = renderBuilder(
      [stuck, fake("details", "details")],
      "/c/vdtc/jobs/j1/build?tab=offer-settings",
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Done" }));
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Stay on this tab" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/c/vdtc/jobs/j1/build");
    await user.click(screen.getByRole("button", { name: "Done" }));
    await user.click(within(await leaveDialog()).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByText("Jobs list page")).toBeInTheDocument();
  });

  it("the prompt is free of accessibility violations", async () => {
    const { user } = await typeGatedEdit();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    const dialog = await leaveDialog();
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

describe("gatedChanges", () => {
  it("names only the review-gated fields that differ, once each", () => {
    const base = toDetailsForm(makeJob());
    expect(gatedChanges(base, base)).toEqual([]);
    expect(gatedChanges({ ...base, openings: "5", skills: ["x"] }, base)).toEqual([]);
    expect(gatedChanges({ ...base, title: "New", salaryMin: 1, salaryMax: 2 }, base)).toEqual([
      "title",
      "salary",
    ]);
  });
});

describe("rich text description (U48)", () => {
  const STORED = "<h3>About</h3><ul><li>Audit</li><li><p>Tax</p></li></ul><p>Hi <strong>there</strong></p>";

  // jsdom has no layout; ProseMirror asks for rectangles when it scrolls the cursor into view.
  beforeAll(() => {
    const rect = { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 };
    Range.prototype.getBoundingClientRect = () => ({ ...rect, toJSON: () => rect });
    Range.prototype.getClientRects = () =>
      ({ length: 0, item: () => null, [Symbol.iterator]: [][Symbol.iterator] }) as unknown as DOMRectList;
    Document.prototype.elementFromPoint = () => null;
  });

  async function editorOf(name: RegExp) {
    const box = await screen.findByRole("textbox", { name });
    await waitFor(() => expect((box as unknown as { editor?: unknown }).editor).toBeTruthy());
    return (box as unknown as { editor: Editor }).editor;
  }

  it("opening a published post and leaving the tab is not an edit: no review banner, no prompt, no save", async () => {
    mockJob({ ...publishedJob(), description: STORED });
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    const user = userEvent.setup();
    await editorOf(/^Description/);
    expect(screen.queryByText(/sends this post back to review/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next: Application form" }));
    expect(await screen.findByText("component of form")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 300));
    expect(patches).toHaveLength(0);
  });

  it("the server's own rewriting of the markup is not an edit either", async () => {
    // Stored as the server's sanitiser writes it; the editor reads it as <li><p>..</p></li>.
    mockJob({ ...publishedJob(), requirements: "<ul><li>One</li></ul>" });
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    await editorOf(/^Requirements/);
    await new Promise((r) => setTimeout(r, 300));
    expect(screen.queryByText(/sends this post back to review/)).not.toBeInTheDocument();
    expect(patches).toHaveLength(0);
  });

  it("editing the description of a published post is gated: banner, then one confirmed save with the HTML", async () => {
    mockJob({ ...publishedJob(), description: STORED });
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    const user = userEvent.setup();
    const editor = await editorOf(/^Description/);
    act(() => {
      editor.chain().focus("end").insertContent("<p>More</p>").run();
    });
    expect(await screen.findByText(/Changing the description sends this post back to review/)).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 300));
    expect(patches).toHaveLength(0); // gated edits are never autosaved
    await user.click(screen.getByRole("button", { name: "Save and send back to review" }));
    const dialog = await screen.findByRole("alertdialog", { name: /^Save changes to/ });
    await user.click(within(dialog).getByRole("button", { name: "Save and send back to review" }));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(String(patches[0]?.description)).toContain("<p>More</p>");
    expect(String(patches[0]?.description)).not.toMatch(/<script|onerror|style=/i);
  });

  it("a draft autosaves the description as HTML", async () => {
    mockJob(makeJob({ description: STORED }));
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    const editor = await editorOf(/^Description/);
    act(() => {
      editor.chain().focus("end").insertContent("<p>Autosaved</p>").run();
    });
    await waitFor(() => expect(patches.length).toBeGreaterThan(0), { timeout: 8000 });
    expect(String(patches.at(-1)?.description)).toContain("<p>Autosaved</p>");
  });

  it("warns inline when the text is over the limit, and does not autosave it", async () => {
    mockJob(makeJob({ description: STORED }));
    mockLookups();
    const patches = trackPatches();
    renderBuilder(REAL);
    const editor = await editorOf(/^Description/);
    act(() => {
      editor.commands.setContent(`<p>${"a".repeat(20_001)}</p>`, { emitUpdate: true });
    });
    expect(await screen.findAllByText("Keep this under 20,000 characters.")).not.toHaveLength(0);
    await new Promise((r) => setTimeout(r, 500));
    expect(patches).toHaveLength(0);
  });

  it("the builder preview shows the formatted text, cleaned", async () => {
    mockJob(makeJob({ description: STORED + "<script>alert(1)</script>" }));
    mockLookups();
    renderBuilder(REAL);
    await editorOf(/^Description/);
    const aside = screen.getByRole("complementary", { name: "Candidate preview" });
    expect(within(aside).getByText("there").tagName).toBe("STRONG");
    expect(within(aside).getByText("Tax").closest("ul")).not.toBeNull();
    expect(aside.querySelector("script")).toBeNull();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { JobBuilderSection } from "@/app/registry-types";
import type { JobDetail } from "@/api/hooks/jobs";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithDataRouter, renderWithProviders } from "@/test/render";
import { TOO_LONG } from "@/shared/components/rich-text/limits";
import { JobBuilder } from "./builder/JobBuilder";
import { jobBuilderSections } from "./jobBuilderSections";
import JobsPage from "./pages/JobsPage";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const BASE = "*/api/v1/c/vdtc";

export function makeJob(over: Partial<JobDetail> = {}): JobDetail {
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

const PERMS = ["jobs.view", "jobs.create", "jobs.submit_review", "jobs.approve", "jobs.publish"];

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

function renderBuilder(
  sections: JobBuilderSection[],
  permissions = PERMISSIONS_ALL,
  route = "/c/vdtc/jobs/j1/build",
) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithDataRouter(<JobBuilder company="vdtc" jobId="j1" sections={sections} />, {
    me,
    route,
    path: "/c/:company/jobs/:id/build",
  });
}
const PERMISSIONS_ALL = PERMS;

const fake = (
  over: Partial<JobBuilderSection> & { id: string; tab: JobBuilderSection["tab"] },
): JobBuilderSection => ({
  order: 10,
  title: over.id,
  Component: () => <p>{`component of ${over.id}`}</p>,
  ...over,
});

beforeEach(() => window.localStorage.clear());

/**
 * Unmount (which sends any pending autosave) and let those requests finish inside this test, so a
 * leftover flush can never land in the next test's request list.
 */
async function settle(view: { unmount(): void }) {
  view.unmount();
  await new Promise((r) => setTimeout(r, 100));
}

describe("job builder shell", () => {
  it("shows the six tabs in order and fills the active tab from the registry", async () => {
    mockJob(makeJob());
    renderBuilder([
      fake({ id: "alpha", tab: "details", order: 20 }),
      fake({ id: "beta", tab: "details", order: 10, title: "Beta section" }),
      fake({ id: "form", tab: "form", title: "Application form" }),
    ]);
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual([
      "1 · Job detailsPublic",
      "2 · Application formPublic",
      "3 · Test setTeam only",
      "4 · Panel and scoringTeam only",
      "5 · DocumentsTeam only",
      "6 · Offer and settingsTeam only",
    ]);
    const panel = screen.getByRole("tabpanel");
    const headings = within(panel)
      .getAllByRole("heading", { level: 2 })
      .map((h) => h.textContent);
    expect(headings).toEqual(["Beta section", "alpha"]);
    expect(within(panel).queryByText("component of form")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("tab", { name: /Application form/ }));
    expect(await screen.findByText("component of form")).toBeInTheDocument();
  });

  it("says so when a tab has no section, and hides a section the viewer may not use", async () => {
    mockJob(makeJob());
    renderBuilder([fake({ id: "secret", tab: "details", permission: "forms.edit" })], PERMS);
    expect(await screen.findByText("Nothing to set up on this tab yet.")).toBeInTheDocument();
    expect(screen.queryByText("component of secret")).not.toBeInTheDocument();
  });

  it("never mounts a section that asks for a key when the viewer sees the post only as a panel member", async () => {
    mockJob(
      makeJob({ panelOnly: true, editable: false, actions: [], readOnlyReason: "View only." }),
    );
    renderBuilder([
      fake({
        id: "forms",
        tab: "details",
        permission: "jobs.view",
        Preview: () => <p>forms preview</p>,
      }),
      fake({ id: "open", tab: "details" }),
    ]);
    expect(await screen.findByText("component of open")).toBeInTheDocument();
    expect(screen.queryByText("component of forms")).not.toBeInTheDocument();
    expect(screen.queryByText("forms preview")).not.toBeInTheDocument();
  });

  it("renders every registered Preview in the preview pane, below the job details", async () => {
    mockJob(makeJob({ showSalary: true }));
    renderBuilder([
      fake({
        id: "form",
        tab: "form",
        title: "Application form",
        Preview: () => <p>form preview here</p>,
      }),
    ]);
    const aside = await screen.findByRole("complementary", { name: "Candidate preview" });
    expect(within(aside).getByText("form preview here")).toBeInTheDocument();
    expect(within(aside).getByText("Senior Auditor")).toBeInTheDocument();
    expect(within(aside).getByText("₹ 6,00,000 to ₹ 9,00,000 per year")).toBeInTheDocument();
  });

  it("hides the candidate preview by default and remembers the Show/Hide choice", async () => {
    window.localStorage.removeItem("hrms.jobBuilder.showPreview");
    const user = userEvent.setup();
    mockJob(makeJob());
    const first = renderBuilder([]);
    const toggle = await screen.findByRole("button", { name: "Show preview" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.getByRole("complementary", { name: "Candidate preview", hidden: true }),
    ).toHaveClass("hidden");
    await user.click(toggle);
    expect(screen.getByRole("button", { name: "Hide preview" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("complementary", { name: "Candidate preview" })).not.toHaveClass(
      "hidden",
    );
    expect(window.localStorage.getItem("hrms.jobBuilder.showPreview")).toBe("1");
    first.unmount();
    // opening the builder again keeps the preview open
    renderBuilder([]);
    expect(await screen.findByRole("button", { name: "Hide preview" })).toBeInTheDocument();
    window.localStorage.removeItem("hrms.jobBuilder.showPreview");
  });

  it("copies the public link next to the QR code once published, and opens the public page", async () => {
    const user = userEvent.setup();
    mockJob(makeJob({ state: "published" }));
    renderBuilder([]);
    await user.click(await screen.findByRole("button", { name: "Copy link" }));
    expect(await navigator.clipboard.readText()).toBe(
      "http://localhost:5173/careers/vdtc/jobs/senior-auditor",
    );
    await user.click(screen.getByRole("button", { name: "QR code" }));
    const open = await screen.findByRole("menuitem", { name: "Open public page" });
    expect(open).toHaveAttribute("href", "http://localhost:5173/careers/vdtc/jobs/senior-auditor");
    expect(open).toHaveAttribute("target", "_blank");
  });

  it("keeps Copy link disabled and hides Open public page until the post is published", async () => {
    const user = userEvent.setup();
    mockJob(makeJob({ state: "draft" }));
    renderBuilder([]);
    expect(await screen.findByRole("button", { name: "Copy link" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "QR code" }));
    expect(
      await screen.findByText("The link only works once the post is published."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Open public page" })).not.toBeInTheDocument();
  });

  it("does not show the salary in the preview while 'show salary' is off", async () => {
    mockJob(makeJob({ showSalary: false }));
    renderBuilder([]);
    const aside = await screen.findByRole("complementary", { name: "Candidate preview" });
    expect(within(aside).queryByText(/per year/)).not.toBeInTheDocument();
  });

  it("shows the autosave indicator as Saved with the time of the last save", async () => {
    mockJob(makeJob({ updatedAt: "2026-11-30T09:00:00Z" }));
    renderBuilder([]);
    expect(await screen.findByText("Saved at 02:30 PM")).toBeInTheDocument();
  });

  it("passes readOnly to sections and explains why when the post cannot be edited", async () => {
    mockJob(
      makeJob({
        state: "in_review",
        editable: false,
        readOnlyReason: "This post is in review.",
        actions: ["clone"],
      }),
    );
    renderBuilder([
      fake({
        id: "probe",
        tab: "details",
        Component: (p) => <p>{p.readOnly ? "read only" : "editable"}</p>,
      }),
    ]);
    expect(await screen.findByText("read only")).toBeInTheDocument();
    expect(screen.getByText("This post is in review.")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    mockJob(makeJob());
    const { container } = renderBuilder([fake({ id: "alpha", tab: "details" })]);
    await screen.findByRole("tabpanel");
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("review bar", () => {
  const actionNames = () =>
    within(screen.getByRole("group", { name: "Post actions" }))
      .getAllByRole("button")
      .map((b) => b.textContent);

  it("offers only the actions the server allows for this viewer", async () => {
    mockJob(makeJob({ state: "published", actions: ["pause", "close", "clone"] }));
    renderBuilder([]);
    await screen.findByRole("group", { name: "Post actions" });
    expect(actionNames()).toEqual(["Pause", "Close", "Clone"]);
  });

  it("hides every state action when the viewer holds none", async () => {
    mockJob(makeJob({ state: "published", actions: [], editable: false }));
    renderBuilder([]);
    await screen.findByRole("group", { name: "Post actions" });
    expect(
      within(screen.getByRole("group", { name: "Post actions" })).queryAllByRole("button"),
    ).toEqual([]);
  });

  it("lists what is missing instead of submitting a post that is not ready", async () => {
    mockJob(
      makeJob({
        readiness: {
          ready: false,
          missing: [
            "PANEL_MISSING",
            "OFFER_TEMPLATE_MISSING",
            "CHECKLIST_MISSING",
            "CHECKLIST_INVALID",
          ],
          details: ["description"],
        },
      }),
    );
    let posted = false;
    server.use(
      http.post(`${BASE}/jobs/j1/submit-review`, () => ((posted = true), HttpResponse.json({}))),
    );
    renderBuilder([]);
    const user = userEvent.setup();
    const before = await screen.findByText("Before you can submit it for review");
    const list = before.parentElement as HTMLElement;
    expect(within(list).getByText("A panel of at least two people")).toBeInTheDocument();
    expect(within(list).getByText("An offer letter template")).toBeInTheDocument();
    expect(within(list).getByText("A job description")).toBeInTheDocument();
    expect(within(list).getByText("A document checklist")).toBeInTheDocument();
    expect(within(list).getByText("A document checklist without problems")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Submit for review" }));
    const dialog = await screen.findByRole("dialog", { name: "This post is not ready for review" });
    expect(within(dialog).getByText("A panel of at least two people")).toBeInTheDocument();
    expect(posted).toBe(false);
  });

  it("shows the server's missing items when a stale page submits and gets JOB_NOT_READY", async () => {
    mockJob(makeJob());
    server.use(
      http.post(`${BASE}/jobs/j1/submit-review`, () =>
        problem(409, "JOB_NOT_READY", "Not ready", {
          fieldErrors: { missing: ["CHECKLIST_MISSING"], details: [] },
        }),
      ),
    );
    renderBuilder([]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Submit for review" }));
    const confirmDialog = await screen.findByRole("alertdialog");
    await user.click(within(confirmDialog).getByRole("button", { name: "Submit for review" }));
    const dialog = await screen.findByRole("dialog", { name: "This post is not ready for review" });
    expect(within(dialog).getByText("A document checklist")).toBeInTheDocument();
  });

  it("asks for confirmation naming the post before publishing, and does nothing on cancel", async () => {
    mockJob(makeJob({ state: "approved", actions: ["publish", "clone"] }));
    let posted = 0;
    server.use(
      http.post(`${BASE}/jobs/j1/publish`, () => {
        posted += 1;
        const live = makeJob({ state: "published", actions: ["pause", "close", "clone"] });
        server.use(http.get(`${BASE}/jobs/j1`, () => HttpResponse.json(live))); // the refetch sees it too
        return HttpResponse.json(live);
      }),
    );
    renderBuilder([]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Publish" }));
    const dialog = await screen.findByRole("alertdialog", { name: 'Publish "Senior Auditor"?' });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(posted).toBe(0);
    await user.click(screen.getByRole("button", { name: "Publish" }));
    await user.click(
      await within(await screen.findByRole("alertdialog")).findByRole("button", {
        name: "Publish",
      }),
    );
    await waitFor(() => expect(posted).toBe(1));
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("requires a comment to send a post back", async () => {
    mockJob(
      makeJob({ state: "in_review", actions: ["approve", "send_back", "clone"], editable: false }),
    );
    let body: unknown;
    server.use(
      http.post(`${BASE}/jobs/j1/send-back`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeJob());
      }),
    );
    renderBuilder([]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Send back" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: 'Send "Senior Auditor" back to its author?',
    });
    const confirmButton = within(dialog).getByRole("button", { name: "Send back" });
    await user.click(confirmButton);
    expect(body).toBeUndefined(); // the reason is required
    await user.type(within(dialog).getByRole("textbox"), "Add a salary band.");
    await user.click(confirmButton);
    await waitFor(() => expect(body).toMatchObject({ comment: "Add a salary band." }));
  });

  it("shows the approver why they cannot approve their own post", async () => {
    mockJob(
      makeJob({
        state: "in_review",
        actions: ["send_back", "clone"],
        actionNotes: { approve: "You wrote this post, so another person has to approve it." },
        editable: false,
      }),
    );
    renderBuilder([]);
    expect(await screen.findByText(/another person has to approve it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});

describe("real sections", () => {
  // jsdom has no layout: ProseMirror asks for rectangles when focusing the invalid editor scrolls it into view.
  beforeAll(() => {
    const rect = { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 };
    Range.prototype.getBoundingClientRect = () => ({ ...rect, toJSON: () => rect });
    Range.prototype.getClientRects = () =>
      ({ length: 0, item: () => null, [Symbol.iterator]: [][Symbol.iterator] }) as unknown as DOMRectList;
    Document.prototype.elementFromPoint = () => null;
  });

  it("autosaves a draft's details after typing and shows Saved", async () => {
    mockJob(makeJob());
    mockLookups();
    const patches: unknown[] = [];
    server.use(
      http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        patches.push(body);
        return HttpResponse.json(
          makeJob({
            title: String(body.title ?? "Senior Auditor"),
            updatedAt: "2026-11-30T10:00:00Z",
          }),
        );
      }),
    );
    const view = renderBuilder(jobBuilderSections);
    const user = userEvent.setup();
    const title = await screen.findByRole("textbox", { name: /Job title/ });
    await user.clear(title);
    await user.type(title, "Audit Manager");
    // On a slow machine a pause in typing can send a partial title first: wait for the final one.
    await waitFor(() => expect(patches.at(-1)).toMatchObject({ title: "Audit Manager" }), {
      timeout: 8000,
    });
    expect(patches.at(-1)).toMatchObject({ title: "Audit Manager" });
    // the first request carries the loaded version; a later one (partial title on a slow machine)
    // carries the version the first save returned
    expect(patches[0]).toMatchObject({ expectedUpdatedAt: "2026-11-30T09:00:00Z" });
    if (patches.length > 1) {
      expect(patches.at(-1)).toMatchObject({ expectedUpdatedAt: "2026-11-30T10:00:00Z" });
    }
    // the preview followed the typing
    const aside = screen.getByRole("complementary", { name: "Candidate preview" });
    expect(within(aside).getByText("Audit Manager")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/Saved/));
    await settle(view);
  });

  it("does not autosave a title change on a published post: it waits for an explicit, confirmed save", async () => {
    mockJob(
      makeJob({
        state: "published",
        actions: ["pause", "close", "clone"],
        publishedAt: "2026-11-30T09:00:00Z",
      }),
    );
    mockLookups();
    const patches: unknown[] = [];
    server.use(
      http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
        patches.push(await request.json());
        return HttpResponse.json({
          ...makeJob({ state: "in_review", actions: ["clone"], editable: false }),
          sentBackToReview: true,
        });
      }),
    );
    const view = renderBuilder(jobBuilderSections);
    const user = userEvent.setup();
    const title = await screen.findByRole("textbox", { name: /Job title/ });
    await user.type(title, " II");
    const notice = await screen.findByText(
      /sends this post back to review. Nothing is saved until you confirm/,
    );
    expect(notice).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1500));
    expect(patches).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Save and send back to review" }));
    const dialog = await screen.findByRole("alertdialog", {
      name: 'Save changes to "Senior Auditor"?',
    });
    await user.click(within(dialog).getByRole("button", { name: "Save and send back to review" }));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toMatchObject({ title: "Senior Auditor II" });
    await settle(view);
    expect(patches).toHaveLength(1);
  });

  // BUG-U59-04: on a published post "Save and send back to review" must never be a silent no-op. A text
  // over its limit blocks the save: nothing is sent, the field says why and a message points to it.
  it("explains why a published post cannot be sent back to review while a text is over its limit", async () => {
    toast.error.mockClear();
    mockJob(
      makeJob({
        state: "published",
        actions: ["pause", "close", "clone"],
        publishedAt: "2026-11-30T09:00:00Z",
        description: `<p>${"a".repeat(20_001)}</p>`,
      }),
    );
    mockLookups();
    const patches: unknown[] = [];
    server.use(
      http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
        patches.push(await request.json());
        return HttpResponse.json(makeJob({ state: "in_review" }));
      }),
    );
    const view = renderBuilder(jobBuilderSections);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Job title/ }), " II");
    await user.click(await screen.findByRole("button", { name: "Save and send back to review" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/cannot be saved yet/)));
    expect(screen.getAllByText(TOO_LONG).length).toBeGreaterThan(0);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(patches).toHaveLength(0);
    await settle(view);
  });

  it("autosaves the panel only once it has two people", async () => {
    mockJob(makeJob());
    mockLookups();
    const puts: unknown[] = [];
    server.use(
      http.put(`${BASE}/jobs/j1/panel`, async ({ request }) => {
        puts.push(await request.json());
        return HttpResponse.json(makeJob());
      }),
    );
    const view = renderBuilder(jobBuilderSections, PERMS, "/c/vdtc/jobs/j1/build?tab=panel");
    const user = userEvent.setup();
    const scale = await screen.findByRole("textbox", { name: /Score scale/ });
    await user.clear(scale);
    await user.type(scale, "5");
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 8000 });
    expect(puts[0]).toMatchObject({
      scoreMax: 5,
      panelIds: ["u1", "u2"],
      rounds: [{ no: 1, name: "Interview" }],
    });
    await settle(view);
  });

  it("shows server field errors from a failed settings save", async () => {
    mockJob(makeJob());
    mockLookups();
    server.use(
      http.patch(`${BASE}/jobs/j1/settings`, () =>
        problem(400, "VALIDATION_ERROR", "", {
          fieldErrors: { confirmationMessage: ["Keep the message under 2,000 characters."] },
        }),
      ),
    );
    renderBuilder(jobBuilderSections, PERMS, "/c/vdtc/jobs/j1/build?tab=offer-settings");
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: /Confirmation message/ }), "Thanks");
    expect(
      await screen.findByText("Keep the message under 2,000 characters.", undefined, {
        timeout: 8000,
      }),
    ).toBeInTheDocument();
  });
});

describe("skills field (master suggestions)", () => {
  const MASTER = ["Audit", "Auditing standards", "GST", "MS Excel"];
  const WITH_MASTERS = [...PERMS, "masters.view"];

  function mockSkills(status = 200) {
    const searches: string[] = [];
    server.use(
      http.get(`${BASE}/masters/skills`, ({ request }) => {
        if (status !== 200) return problem(status, "FORBIDDEN", "No access");
        const search = new URL(request.url).searchParams.get("search") ?? "";
        searches.push(search);
        const rows = MASTER.filter((n) => n.toLowerCase().includes(search.toLowerCase())).map(
          (name, i) => ({ id: `sk-${i}`, name, status: "active" }),
        );
        return HttpResponse.json({
          results: rows,
          nextCursor: null,
          prevCursor: null,
          count: rows.length,
        });
      }),
    );
    return searches;
  }

  async function skillsBox() {
    const box = await screen.findByRole("combobox", { name: /^Skills/ });
    const root = box.closest(".MuiAutocomplete-root") as HTMLElement;
    return { box, root };
  }

  it("suggests skills from the master as the user types, and a pick becomes a chip that is saved", async () => {
    mockJob(makeJob());
    mockLookups();
    const searches = mockSkills();
    const patches: Record<string, unknown>[] = [];
    server.use(
      http.patch(`${BASE}/jobs/j1`, async ({ request }) => {
        patches.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(makeJob({ updatedAt: "2026-11-30T10:00:00Z" }));
      }),
    );
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const user = userEvent.setup();
    const { box, root } = await skillsBox();
    await user.type(box, "audit");
    await user.click(await screen.findByRole("option", { name: "Auditing standards" }));
    expect(within(root).getByText("Auditing standards")).toBeInTheDocument();
    await waitFor(() => expect(searches).toContain("audit"));
    await waitFor(
      () => expect(patches.at(-1)).toMatchObject({ skills: ["Audit", "Auditing standards"] }),
      {
        timeout: 8000,
      },
    );
    await settle(view);
  });

  it("keeps free typing and marks only chips that are not in the list as new", async () => {
    mockJob(makeJob({ skills: ["audit", "Zebra handling"] }));
    mockLookups();
    mockSkills();
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const user = userEvent.setup();
    const { box, root } = await skillsBox();
    // "audit" matches the master case-insensitively; "Zebra handling" does not
    await waitFor(() => expect(within(root).getAllByText("new")).toHaveLength(1));
    expect(
      within(
        within(root).getByText("Zebra handling").closest(".MuiChip-root") as HTMLElement,
      ).getByText("new"),
    ).toBeVisible();
    await user.type(box, "Brand new skill{Enter}");
    await waitFor(() => expect(within(root).getByText("Brand new skill")).toBeInTheDocument());
    expect(within(root).getAllByText("new")).toHaveLength(2);
    expect(
      screen.getByText(/Skills not in the list are kept and shown to HR to add/),
    ).toBeInTheDocument();
    await settle(view);
  });

  it("shows no marker when the skills list cannot be read", async () => {
    mockJob(makeJob({ skills: ["Zebra handling"] }));
    mockLookups();
    mockSkills(403);
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const { root } = await skillsBox();
    await within(root).findByText("Zebra handling");
    await new Promise((r) => setTimeout(r, 200));
    expect(within(root).queryByText("new")).not.toBeInTheDocument();
    await settle(view);
  });

  it("sends one request for a burst of keystrokes (debounced)", async () => {
    mockJob(makeJob());
    mockLookups();
    const searches = mockSkills();
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const user = userEvent.setup();
    const { box } = await skillsBox();
    await user.type(box, "audit");
    await waitFor(() => expect(searches).toContain("audit"));
    await new Promise((r) => setTimeout(r, 600)); // any request for a partial word would be in by now
    expect(searches.filter(Boolean)).toEqual(["audit"]);
    await settle(view);
  });

  it("compares chips with the list ignoring case and extra spaces", async () => {
    mockJob(makeJob({ skills: ["  ms   EXCEL ", "Zebra  handling"] }));
    mockLookups();
    mockSkills();
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const { root } = await skillsBox();
    await waitFor(() => expect(within(root).getAllByText("new")).toHaveLength(1));
    await settle(view);
  });

  it("asks the skills list for nothing without masters.view, and free typing still works", async () => {
    mockJob(makeJob());
    mockLookups();
    const searches = mockSkills();
    let skillCalls = 0;
    server.use(
      http.get(`${BASE}/masters/skills`, () => {
        skillCalls += 1;
        return problem(403, "FORBIDDEN", "No access");
      }),
    );
    const view = renderBuilder(jobBuilderSections, PERMS);
    const user = userEvent.setup();
    const { box, root } = await skillsBox();
    await user.type(box, "Brand new skill{Enter}");
    await waitFor(() => expect(within(root).getByText("Brand new skill")).toBeInTheDocument());
    await new Promise((r) => setTimeout(r, 500));
    expect(skillCalls).toBe(0);
    expect(searches).toHaveLength(0);
    expect(within(root).queryByText("new")).not.toBeInTheDocument();
    await settle(view);
  });

  it("does not ask for skills on a post that cannot be edited", async () => {
    mockJob(makeJob({ state: "closed", editable: false, readOnlyReason: "This post is closed." }));
    mockLookups();
    const searches = mockSkills();
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    await skillsBox();
    await new Promise((r) => setTimeout(r, 500));
    expect(searches).toHaveLength(0);
    await settle(view);
  });

  it("has no serious or critical accessibility issues around the skills field", async () => {
    mockJob(makeJob({ skills: ["Audit", "Zebra handling"] }));
    mockLookups();
    mockSkills();
    const view = renderBuilder(jobBuilderSections, WITH_MASTERS);
    const { root } = await skillsBox();
    await waitFor(() => expect(within(root).getAllByText("new")).toHaveLength(1));
    expect(await axeViolations(root.parentElement as HTMLElement)).toEqual([]);
    await settle(view);
  });
});

describe("jobs grid", () => {
  const row = (over: Record<string, unknown> = {}) => ({
    id: "j1",
    title: "Senior Auditor",
    slug: "senior-auditor",
    state: "published",
    departmentName: "Audit",
    locations: ["Delhi", "Pune"],
    openings: 2,
    hiredCount: 1,
    hiringManagerName: "Asha Rao",
    closingAt: "2026-12-31T18:29:00Z",
    closingDate: "2026-12-31",
    applicationsCount: 14,
    updatedAt: "2026-11-30T09:00:00Z",
    publicUrl: "http://localhost:5173/careers/vdtc/jobs/senior-auditor",
    ...over,
  });

  function setup(permissions: string[], results = [row()]) {
    server.use(
      http.get(`${BASE}/jobs`, () =>
        HttpResponse.json({ results, nextCursor: null, prevCursor: null, count: results.length }),
      ),
    );
    const me = makeMe({ companies: [makeCompany({ permissions })] });
    return renderWithProviders(<JobsPage />, {
      me,
      route: "/c/vdtc/jobs",
      path: "/c/:company/jobs",
    });
  }

  it("lists the columns of the brief with formatted values", async () => {
    setup(PERMS);
    expect(await screen.findByText("Senior Auditor")).toBeInTheDocument();
    for (const header of [
      "Title",
      "Status",
      "Department",
      "Locations",
      "Openings",
      "Hired",
      "Hiring manager",
      "Closing date",
      "Applications",
    ]) {
      expect(screen.getByRole("columnheader", { name: new RegExp(header) })).toBeInTheDocument();
    }
    expect(screen.getByText("Delhi, Pune")).toBeInTheDocument();
    expect(screen.getByText("31-12-2026")).toBeInTheDocument();
    expect(screen.getByText("14")).toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
  });

  it("gates new, clone and bulk actions by permission", async () => {
    const view = setup(["jobs.view"]);
    await screen.findByText("Senior Auditor");
    expect(screen.queryByRole("button", { name: "New job" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Clone/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Select job post/ })).not.toBeInTheDocument();
    view.unmount();
    setup(["jobs.view", "jobs.create"]);
    expect(await screen.findByRole("button", { name: "New job" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Clone Senior Auditor" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Select job post/ })).not.toBeInTheDocument();
  });

  it("copies the public link of a published post from its row, and offers none for a draft", async () => {
    const user = userEvent.setup();
    setup(["jobs.view"], [row(), row({ id: "j2", title: "Tax Analyst", state: "draft" })]);
    await user.click(
      await screen.findByRole("button", { name: "Copy the public link of Senior Auditor" }),
    );
    expect(await navigator.clipboard.readText()).toBe(
      "http://localhost:5173/careers/vdtc/jobs/senior-auditor",
    );
    expect(
      screen.queryByRole("button", { name: "Copy the public link of Tax Analyst" }),
    ).not.toBeInTheDocument();
  });

  it("offers bulk pause and close to someone who can publish", async () => {
    setup(PERMS);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select job post Senior Auditor" }),
    );
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("creates a draft from an approved requisition", async () => {
    server.use(
      http.get(`${BASE}/jobs/eligible-requisitions`, () =>
        HttpResponse.json({
          results: [
            {
              id: "r1",
              number: "REQ-VDTC-2026-0001",
              roleTitle: "Auditor",
              departmentName: "Audit",
              openings: 3,
              remaining: 2,
            },
          ],
        }),
      ),
    );
    let body: unknown;
    server.use(
      http.post(`${BASE}/jobs`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeJob(), { status: 201 });
      }),
      http.get(`${BASE}/jobs/j1`, () => HttpResponse.json(makeJob())),
    );
    setup(PERMS);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New job" }));
    const dialog = await screen.findByRole("dialog", { name: "New job post" });
    await user.selectOptions(
      await within(dialog).findByRole("combobox", { name: /Requisition/ }),
      "r1",
    );
    expect(within(dialog).getByRole("textbox", { name: /Openings/ })).toHaveValue("2");
    await user.click(within(dialog).getByRole("button", { name: "Create draft" }));
    await waitFor(() =>
      expect(body).toMatchObject({ requisitionId: "r1", title: "Auditor", openings: 2 }),
    );
  });

  it("tells the user when no requisition has openings left", async () => {
    server.use(
      http.get(`${BASE}/jobs/eligible-requisitions`, () => HttpResponse.json({ results: [] })),
    );
    setup(PERMS);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New job" }));
    expect(
      await screen.findByText(/No approved requisition has openings left/),
    ).toBeInTheDocument();
  });
});

describe("rehire defaults in the job screens (U57)", () => {
  const rehireRow = {
    id: "r2",
    number: "REQ-VDTC-2026-0002",
    roleTitle: "Returning Auditor",
    departmentName: "Audit",
    openings: 1,
    remaining: 1,
    reason: "rehire",
  };
  const newRoleRow = { ...rehireRow, id: "r3", number: "REQ-VDTC-2026-0003", reason: "new_role" };

  async function openDialog() {
    server.use(
      http.get(`${BASE}/jobs`, () =>
        HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
      ),
      http.get(`${BASE}/jobs/eligible-requisitions`, () =>
        HttpResponse.json({ results: [rehireRow, newRoleRow] }),
      ),
    );
    renderWithProviders(<JobsPage />, {
      me: makeMe({ companies: [makeCompany({ permissions: PERMS })] }),
      route: "/c/vdtc/jobs",
      path: "/c/:company/jobs",
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New job" }));
    const dialog = await screen.findByRole("dialog", { name: "New job post" });
    const select = await within(dialog).findByRole("combobox", { name: /Requisition/ });
    return { user, dialog, select };
  }

  it("notes the rehire defaults only when a rehire requisition is picked", async () => {
    const { user, dialog, select } = await openDialog();
    expect(within(dialog).queryByTestId("rehire-defaults-note")).not.toBeInTheDocument();
    await user.selectOptions(select, "r2");
    const note = await within(dialog).findByTestId("rehire-defaults-note");
    expect(note).toHaveTextContent(/Rehire defaults will be applied/);
    expect(note).toHaveTextContent(/Link only/);
    expect(note).toHaveTextContent(/no test set/);
    expect(note).toHaveTextContent(/change these in the job/);
    await user.selectOptions(select, "r3");
    await waitFor(() =>
      expect(within(dialog).queryByTestId("rehire-defaults-note")).not.toBeInTheDocument(),
    );
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("shows a Rehire chip in the builder header for a rehire job only", async () => {
    mockJob(
      makeJob({
        requisition: {
          id: "r2",
          number: "REQ-VDTC-2026-0002",
          roleTitle: "Returning Auditor",
          openings: 1,
          reason: "rehire",
        },
      }),
    );
    mockLookups();
    const view = renderBuilder([fake({ id: "details", tab: "details" })]);
    expect(await screen.findByText("Rehire")).toBeInTheDocument();
    view.unmount();
    mockJob(makeJob());
    renderBuilder([fake({ id: "details", tab: "details" })]);
    expect((await screen.findAllByRole("heading", { name: "Senior Auditor" })).length).toBeGreaterThan(0);
    expect(screen.queryByText("Rehire")).not.toBeInTheDocument();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ReactElement } from "react";
import type { Requisition } from "@/api/hooks/requisitions";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { axeViolations } from "@/test/axe";
import RequisitionDetailPage from "./pages/RequisitionDetailPage";
import RequisitionsPage from "./pages/RequisitionsPage";
import { REASON_LABEL } from "./chips";
import { REASON_OPTIONS } from "./schemas";

vi.setConfig({ testTimeout: 20_000 });
beforeEach(() => window.localStorage.clear());

const req = (over: Partial<Requisition> = {}): Requisition => ({
  id: "r1",
  number: "REQ-VDTC-2026-0007",
  departmentId: "d1",
  departmentName: "Audit",
  departmentCode: "AUD",
  roleTitle: "Audit Associate",
  grade: "L2",
  openings: 2,
  reason: "new_role",
  replacingWhom: "",
  formerEmployeeName: "",
  formerEmployeeId: "",
  justification: "New engagement",
  budgetMin: 400000,
  budgetMax: 600000,
  targetJoining: "2027-02-01",
  state: "submitted",
  locked: false,
  raisedById: "u9",
  raisedByName: "Ravi Menon",
  decidedById: null,
  decidedByName: null,
  decidedAt: null,
  decisionNote: "",
  createdAt: "2026-11-30T09:00:00Z",
  updatedAt: "2026-11-30T09:00:00Z",
  actions: { edit: false, submit: false, approve: true, return: true, close: false },
  ...over,
});

function mockLists(results: Requisition[]) {
  server.use(
    http.get("*/api/v1/c/vdtc/requisitions", () =>
      HttpResponse.json({ results, nextCursor: null, prevCursor: null, count: results.length }),
    ),
    http.get("*/api/v1/c/vdtc/masters/departments", () =>
      HttpResponse.json({
        results: [
          {
            id: "d1",
            name: "Audit",
            code: "AUD",
            status: "active",
            deactivatedAt: null,
            deactivationReason: "",
            createdAt: "2026-01-01T00:00:00Z",
            updatedAt: "2026-01-01T00:00:00Z",
          },
        ],
        nextCursor: null,
        prevCursor: null,
        count: 1,
      }),
    ),
  );
}

function mockDetail(r: Requisition) {
  server.use(
    http.get(`*/api/v1/c/vdtc/requisitions/${r.id}`, () => HttpResponse.json(r)),
    http.get(`*/api/v1/c/vdtc/requisitions/${r.id}/history`, () =>
      HttpResponse.json({
        results: [
          {
            id: "e1",
            occurredAt: "2026-11-30T09:00:00Z",
            actorLabel: "Ravi Menon",
            eventType: "requisitions.requisition.submitted",
            summary: "Submitted requisition REQ-VDTC-2026-0007 for approval",
            changes: { state: { before: "draft", after: "submitted" } },
          },
        ],
      }),
    ),
  );
}

function setupGrid(permissions: string[]) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(<RequisitionsPage />, {
    me,
    route: "/c/vdtc/requisitions",
    path: "/c/:company/requisitions",
  });
}

function setupDetail(permissions: string[], ui: ReactElement = <RequisitionDetailPage />) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(ui, {
    me,
    route: "/c/vdtc/requisitions/r1",
    path: "/c/:company/requisitions/:id",
  });
}

async function settledDialog(name?: string) {
  const dialog = await screen.findByRole("dialog", name ? { name } : undefined);
  const first = dialog.querySelector<HTMLElement>(
    'input:not([type="hidden"]), textarea:not([aria-hidden="true"])',
  );
  if (!first) throw new Error("The dialog has no field");
  await waitFor(() => expect(first).toHaveFocus(), { timeout: 8000 });
  return dialog;
}

describe("Requisitions grid", () => {
  it("keeps one reason list for the form, the list filter and the chips", async () => {
    mockLists([
      req({ reason: "rehire", formerEmployeeName: "Asha Verma", formerEmployeeId: "V1" }),
    ]);
    setupGrid(["requisitions.view"]);
    expect(await screen.findByText("Audit Associate")).toBeInTheDocument();
    expect(REASON_OPTIONS.map((o) => o.label)).toEqual(["New role", "Replacement", "Rehire"]);
    expect(REASON_LABEL["rehire"]).toBe("Rehire");
  });

  it("shows dates as DD-MM-YYYY, money with Indian grouping and a status chip", async () => {
    mockLists([req()]);
    setupGrid(["requisitions.view"]);
    expect(await screen.findByText("REQ-VDTC-2026-0007")).toBeInTheDocument();
    expect(screen.getByText("01-02-2027")).toBeInTheDocument();
    expect(screen.getByText("₹ 4,00,000 – ₹ 6,00,000")).toBeInTheDocument();
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.getByText("Audit Associate")).toBeInTheDocument();
  });

  it("offers New requisition only to someone who may create", async () => {
    mockLists([req()]);
    const { unmount } = setupGrid(["requisitions.view"]);
    await screen.findByText("Audit Associate");
    expect(screen.queryByRole("button", { name: "New requisition" })).not.toBeInTheDocument();
    unmount();
    setupGrid(["requisitions.view", "requisitions.create"]);
    expect(await screen.findByRole("button", { name: "New requisition" })).toBeInTheDocument();
  });

  it("puts Import and Download template beside New requisition, for people who may create", async () => {
    mockLists([req()]);
    const user = userEvent.setup();
    const { unmount } = setupGrid(["requisitions.view"]);
    await screen.findByText("Audit Associate");
    expect(screen.queryByRole("button", { name: "Import" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download template" })).not.toBeInTheDocument();
    unmount();
    server.use(
      http.get("*/api/v1/c/vdtc/imports/requisitions/schema", () =>
        HttpResponse.json({ entity: "requisitions", columns: [], maxRows: 5000 }),
      ),
    );
    setupGrid(["requisitions.view", "requisitions.create"]);
    const importButton = await screen.findByRole("button", { name: "Import" });
    expect(screen.getByRole("button", { name: "Download template" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New requisition" })).toBeInTheDocument();
    await user.click(importButton);
    expect(await screen.findByRole("dialog", { name: /Import requisitions/ })).toBeInTheDocument();
  });

  it("shows bulk approve and return only with the approve key", async () => {
    mockLists([req()]);
    const user = userEvent.setup();
    const { unmount } = setupGrid(["requisitions.view"]);
    await screen.findByText("Audit Associate");
    expect(screen.queryByRole("checkbox", { name: /Select requisition/ })).not.toBeInTheDocument();
    unmount();
    setupGrid(["requisitions.view", "requisitions.approve"]);
    await user.click(
      await screen.findByRole("checkbox", { name: "Select requisition REQ-VDTC-2026-0007" }),
    );
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Return/ })).toBeInTheDocument();
  });

  it("bulk return needs a comment and sends it with the ids", async () => {
    mockLists([req()]);
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions/bulk/return", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ succeeded: 1, failed: 0, results: [{ id: "r1", ok: true }] });
      }),
    );
    const user = userEvent.setup();
    setupGrid(["requisitions.view", "requisitions.approve"]);
    await user.click(
      await screen.findByRole("checkbox", { name: "Select requisition REQ-VDTC-2026-0007" }),
    );
    await user.click(await screen.findByRole("button", { name: /^Return/ }));
    const dialog = await screen.findByRole("dialog", { name: "Return for changes" });
    await user.click(within(dialog).getByRole("button", { name: "Return" }));
    expect(await within(dialog).findByText(/Say what to change/)).toBeInTheDocument();
    expect(body).toEqual({});
    await user.type(within(dialog).getByLabelText(/^Comment/), "Lower the budget");
    await user.click(within(dialog).getByRole("button", { name: "Return" }));
    await waitFor(() => expect(body).toEqual({ ids: ["r1"], comment: "Lower the budget" }));
  });
});

describe("New requisition form", () => {
  async function openForm() {
    mockLists([]);
    setupGrid(["requisitions.view", "requisitions.create"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New requisition" }));
    const dialog = await settledDialog("New requisition");
    return { user, dialog };
  }

  it("checks required fields and the budget order before sending", async () => {
    let posted = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions", () => {
        posted += 1;
        return HttpResponse.json(req(), { status: 201 });
      }),
    );
    const { user, dialog } = await openForm();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Enter the role title")).toBeInTheDocument();
    expect(within(dialog).getByText("Choose a department")).toBeInTheDocument();
    expect(posted).toBe(0);

    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.type(within(dialog).getByLabelText(/^Budget from/), "700000");
    await user.type(within(dialog).getByLabelText(/^Budget to/), "600000");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("The highest budget cannot be lower than the lowest"),
    ).toBeInTheDocument();
    expect(posted).toBe(0);
  });

  it("asks for replacing whom, grade and justification only for a replacement (F01)", async () => {
    const { user, dialog } = await openForm();
    expect(within(dialog).queryByLabelText(/^Replacing whom/)).not.toBeInTheDocument();
    await user.selectOptions(within(dialog).getByLabelText(/^Reason/), "replacement");
    expect(within(dialog).getByLabelText(/^Replacing whom/)).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Enter whom this role replaces")).toBeInTheDocument();
    expect(within(dialog).getByText("Enter the grade or level")).toBeInTheDocument();
    expect(within(dialog).getByText("Explain why this replacement is needed")).toBeInTheDocument();
  });

  it("offers Rehire and then asks for the former employee name, ID and a justification", async () => {
    const { user, dialog } = await openForm();
    const reason = within(dialog).getByLabelText(/^Reason/);
    expect(within(reason).getByRole("option", { name: "Rehire" })).toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/^Former employee name/)).not.toBeInTheDocument();
    await user.selectOptions(reason, "rehire");
    expect(within(dialog).getByLabelText(/^Former employee name/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Former employee ID/)).toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/^Replacing whom/)).not.toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Enter the former employee's name")).toBeInTheDocument();
    expect(within(dialog).getByText("Enter the former employee ID")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Explain why this person is being rehired"),
    ).toBeInTheDocument();
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("refuses a former employee ID with odd characters and markup in the name", async () => {
    const { user, dialog } = await openForm();
    await user.selectOptions(within(dialog).getByLabelText(/^Reason/), "rehire");
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.type(within(dialog).getByLabelText(/^Former employee name/), "<b>Asha</b>");
    await user.type(within(dialog).getByLabelText(/^Former employee ID/), "VT#12");
    await user.type(within(dialog).getByLabelText(/^Justification/), "Returning");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("Use letters, spaces and ordinary punctuation only"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/^Use letters, digits, spaces and/)).toBeInTheDocument();
  });

  it("sends the former employee for a rehire and blanks it when the reason changes", async () => {
    const bodies: Record<string, unknown>[] = [];
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions", async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(req({ state: "draft", number: null }), { status: 201 });
      }),
      http.get("*/api/v1/c/vdtc/requisitions/r1", () =>
        HttpResponse.json(req({ state: "draft", number: null })),
      ),
      http.get("*/api/v1/c/vdtc/requisitions/r1/history", () => HttpResponse.json({ results: [] })),
    );
    const { user, dialog } = await openForm();
    await user.selectOptions(within(dialog).getByLabelText(/^Reason/), "rehire");
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.type(within(dialog).getByLabelText(/^Former employee name/), " Asha Verma ");
    await user.type(within(dialog).getByLabelText(/^Former employee ID/), "VT-0412");
    await user.type(within(dialog).getByLabelText(/^Justification/), "Returning after a break");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(bodies).toHaveLength(1), { timeout: 8000 });
    expect(bodies[0]).toMatchObject({
      reason: "rehire",
      formerEmployeeName: "Asha Verma",
      formerEmployeeId: "VT-0412",
      replacingWhom: "",
    });
  });

  it("sends whole rupees, an ISO date and the idempotency key", async () => {
    let body: Record<string, unknown> = {};
    let key: string | null = null;
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json(req({ state: "draft", number: null }), { status: 201 });
      }),
      http.get("*/api/v1/c/vdtc/requisitions/r1", () =>
        HttpResponse.json(req({ state: "draft", number: null })),
      ),
      http.get("*/api/v1/c/vdtc/requisitions/r1/history", () => HttpResponse.json({ results: [] })),
    );
    const { user, dialog } = await openForm();
    await user.type(within(dialog).getByLabelText(/^Role title/), "  Audit Associate ");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.clear(within(dialog).getByLabelText(/^Openings/));
    await user.type(within(dialog).getByLabelText(/^Openings/), "3");
    await user.type(within(dialog).getByLabelText(/^Budget from/), "6,00,000");
    await user.type(within(dialog).getByLabelText(/^Budget to/), "800000");
    await user.type(within(dialog).getByLabelText(/^Target joining date/), "01-02-2027");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(body).toMatchObject({ roleTitle: "Audit Associate" }), {
      timeout: 8000,
    });
    expect(body).toEqual({
      department: "d1",
      roleTitle: "Audit Associate",
      grade: "",
      openings: 3,
      reason: "new_role",
      replacingWhom: "",
      formerEmployeeName: "",
      formerEmployeeId: "",
      justification: "",
      budgetMin: 600000,
      budgetMax: 800000,
      targetJoining: "2027-02-01",
    });
    expect(key).toBeTruthy();
  });

  it("puts server field errors on the fields", async () => {
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions", () =>
        problem(400, "VALIDATION_ERROR", "", {
          fieldErrors: { roleTitle: ["That role title is not allowed."] },
        }),
      ),
    );
    const { user, dialog } = await openForm();
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit Associate");
    await user.selectOptions(within(dialog).getByLabelText(/^Department/), "d1");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("That role title is not allowed.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Role title/)).toHaveAttribute("aria-invalid", "true");
  });

  it("asks before discarding unsaved changes", async () => {
    const { user, dialog } = await openForm();
    await user.type(within(dialog).getByLabelText(/^Role title/), "Audit");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Discard your changes?" });
    await user.click(within(confirm).getByRole("button", { name: "Discard changes" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "New requisition" })).not.toBeInTheDocument(),
    );
  });
});

describe("Requisition detail", () => {
  it("approves after a confirmation that names the number, then refreshes", async () => {
    const submitted = req();
    let current = submitted;
    let key: string | null = null;
    server.use(
      http.get("*/api/v1/c/vdtc/requisitions/r1", () => HttpResponse.json(current)),
      http.get("*/api/v1/c/vdtc/requisitions/r1/history", () => HttpResponse.json({ results: [] })),
      http.post("*/api/v1/c/vdtc/requisitions/r1/approve", ({ request }) => {
        key = request.headers.get("Idempotency-Key");
        current = req({
          state: "approved",
          locked: true,
          actions: { edit: false, submit: false, approve: false, return: false, close: true },
        });
        return HttpResponse.json(current);
      }),
    );
    setupDetail(["requisitions.view", "requisitions.approve"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Approve REQ-VDTC-2026-0007?" });
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Locked: it can no longer be edited")).toBeInTheDocument();
    expect(key).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close requisition" })).toBeInTheDocument();
  });

  it("will not return without a reason", async () => {
    mockDetail(req());
    let posted: Record<string, unknown> | null = null;
    server.use(
      http.post("*/api/v1/c/vdtc/requisitions/r1/return", async ({ request }) => {
        posted = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(req({ state: "returned" }));
      }),
    );
    setupDetail(["requisitions.view", "requisitions.approve"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Return/ }));
    const dialog = await screen.findByRole("alertdialog", { name: "Return REQ-VDTC-2026-0007?" });
    await user.click(within(dialog).getByRole("button", { name: "Return" }));
    expect(await within(dialog).findByText("Enter a reason")).toBeInTheDocument();
    expect(posted).toBeNull();
    await user.type(within(dialog).getByLabelText(/^Comment/), "Cut the budget");
    await user.click(within(dialog).getByRole("button", { name: "Return" }));
    await waitFor(() => expect(posted).toEqual({ comment: "Cut the budget" }));
  });

  it("hides every action from someone who may only view", async () => {
    mockDetail(req());
    setupDetail(["requisitions.view"]);
    expect(
      await screen.findByRole("heading", { name: "Requisition REQ-VDTC-2026-0007" }),
    ).toBeInTheDocument();
    for (const name of [/^Approve/, /^Return/, /^Edit/, /^Submit/, /^Close/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("hides actions the server says are not possible, even with the key (own requisition)", async () => {
    mockDetail(
      req({ actions: { edit: false, submit: false, approve: false, return: false, close: false } }),
    );
    setupDetail(["requisitions.view", "requisitions.approve", "requisitions.create"]);
    await screen.findByRole("heading", { name: "Requisition REQ-VDTC-2026-0007" });
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Return/ })).not.toBeInTheDocument();
  });

  it("shows submit and edit on a draft for its raiser, and the history", async () => {
    mockDetail(
      req({
        state: "draft",
        number: null,
        actions: { edit: true, submit: true, approve: false, return: false, close: false },
      }),
    );
    setupDetail(["requisitions.view", "requisitions.create"]);
    expect(await screen.findByRole("button", { name: "Send for approval" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(await screen.findByText(/Submitted requisition REQ-VDTC-2026-0007/)).toBeInTheDocument();
  });

  it("shows the former employee on a rehire requisition", async () => {
    mockDetail(
      req({
        reason: "rehire",
        formerEmployeeName: "Asha Verma",
        formerEmployeeId: "VT-0412",
      }),
    );
    setupDetail(["requisitions.view"]);
    await screen.findByRole("heading", { name: "Requisition REQ-VDTC-2026-0007" });
    expect(screen.getByText("Rehire")).toBeInTheDocument();
    expect(screen.getByText("Asha Verma")).toBeInTheDocument();
    expect(screen.getByText("VT-0412")).toBeInTheDocument();
  });

  it("does not show former employee fields for other reasons", async () => {
    mockDetail(req());
    setupDetail(["requisitions.view"]);
    await screen.findByRole("heading", { name: "Requisition REQ-VDTC-2026-0007" });
    expect(screen.queryByText("Former employee")).not.toBeInTheDocument();
  });

  it("shows the return comment to the raiser", async () => {
    mockDetail(
      req({
        state: "returned",
        decisionNote: "Please justify the budget",
        decidedByName: "Asha Verma",
        actions: { edit: true, submit: true, approve: false, return: false, close: false },
      }),
    );
    setupDetail(["requisitions.view", "requisitions.create"]);
    expect(await screen.findByText(/Please justify the budget/)).toBeInTheDocument();
    expect(screen.getByText(/Returned by Asha Verma/)).toBeInTheDocument();
  });

  it("says when the requisition is not found", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/requisitions/r1", () =>
        problem(404, "NOT_FOUND", "We could not find that requisition."),
      ),
    );
    setupDetail(["requisitions.view"]);
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

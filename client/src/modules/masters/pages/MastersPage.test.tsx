import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ReactElement } from "react";
import { problem } from "@/test/handlers";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import MastersPage from "./MastersPage";

const row = (over: Record<string, unknown> = {}) => ({
  id: "d1",
  name: "Audit",
  code: "AUD",
  status: "active",
  deactivatedAt: null,
  deactivationReason: "",
  createdAt: "2026-11-30T09:00:00Z",
  updatedAt: "2026-11-30T09:00:00Z",
  ...over,
});

function mockList(results: unknown[]) {
  const calls: URL[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/masters/:kind", ({ request }) => {
      calls.push(new URL(request.url));
      return HttpResponse.json({
        results,
        nextCursor: null,
        prevCursor: null,
        count: results.length,
      });
    }),
  );
  return calls;
}

function setup(permissions: string[], kind = "departments", ui: ReactElement = <MastersPage />) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(ui, {
    me,
    route: `/c/vdtc/settings/masters/${kind}`,
    path: "/c/:company/settings/masters/:kind",
  });
}

// Dialog tests type into real inputs; the shared CI box is busy with other units.
vi.setConfig({ testTimeout: 20_000 });

beforeEach(() => window.localStorage.clear());

describe("MastersPage", () => {
  it("shows server field errors on the create form", async () => {
    mockList([]);
    server.use(
      http.post("*/api/v1/c/vdtc/masters/departments", () =>
        problem(400, "VALIDATION_ERROR", "", {
          fieldErrors: { code: ["A department with this code already exists."] },
        }),
      ),
    );
    setup(["masters.view", "masters.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New department" }));
    const dialog = await screen.findByRole("dialog", { name: "New department" });
    await user.type(within(dialog).getByLabelText(/^Name/), "Audit");
    await user.type(within(dialog).getByLabelText(/^Code/), "aud");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("A department with this code already exists."),
    ).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Code/)).toHaveAttribute("aria-invalid", "true");
  });

  it("checks the code format before sending", async () => {
    mockList([]);
    let posted = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/departments", () => {
        posted += 1;
        return HttpResponse.json(row(), { status: 201 });
      }),
    );
    setup(["masters.view", "masters.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New department" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/^Name/), "Audit");
    await user.type(within(dialog).getByLabelText(/^Code/), "A-B");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(await within(dialog).findByText(/Use 2 to 16 letters or digits/)).toBeInTheDocument();
    expect(posted).toBe(0);
  });

  it("sends the upper-cased code and the idempotency key on save", async () => {
    mockList([]);
    let body: Record<string, unknown> = {};
    let key: string | null = null;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/departments", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json(row(), { status: 201 });
      }),
    );
    setup(["masters.view", "masters.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New department" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/^Name/), "  Audit ");
    await user.type(within(dialog).getByLabelText(/^Code/), "aud");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body).toEqual({ name: "Audit", code: "AUD" }), { timeout: 8000 });
    expect(key).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
  });

  it("hides New, Import and the template link from a read-only user", async () => {
    mockList([row()]);
    setup(["masters.view"]);
    expect(await screen.findByText("Audit")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^New / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Import" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download template/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("puts Import and Download template next to New for a manager", async () => {
    mockList([row()]);
    setup(["masters.view", "masters.manage"]);
    expect(await screen.findByRole("button", { name: "Import" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download template/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New department" })).toBeInTheDocument();
  });

  it("asks for a reason before a bulk deactivate and sends it", async () => {
    mockList([row(), row({ id: "d2", name: "Tax", code: "TAX" })]);
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/masters/departments/bulk/deactivate", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          succeeded: 1,
          failed: 0,
          results: [{ id: "d1", ok: true }],
        });
      }),
    );
    setup(["masters.view", "masters.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Select department Audit" }));
    await user.click(screen.getByRole("button", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog", { name: "Deactivate" });
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await within(dialog).findByText(/at least 3 characters/)).toBeInTheDocument();
    expect(body).toEqual({});
    await user.type(within(dialog).getByLabelText(/^Reason/), "Merged into Tax");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(body).toEqual({ ids: ["d1"], reason: "Merged into Tax" }), {
      timeout: 8000,
    });
  });

  it("uses the label field for rejection reasons and the empty state text", async () => {
    mockList([]);
    setup(["masters.view", "masters.manage"], "rejection-reasons");
    expect(
      await screen.findByText("No rejection reasons yet — add one or import from Excel"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New rejection reason" })).toBeInTheDocument();
  });

  it("shows a not-found page for an unknown kind", async () => {
    setup(["masters.view"], "widgets");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

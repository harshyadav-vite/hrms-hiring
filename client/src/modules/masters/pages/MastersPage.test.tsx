import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ReactElement } from "react";
import { problem } from "@/test/handlers";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { useMasterOptions } from "@/api/hooks/masters";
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

/**
 * The dialog is open AND its first field has taken focus. Focus arrives when the open transition
 * ends (`onEntered`); typing before that lets it jump to the first field mid-sentence under load.
 */
async function settledDialog(name?: string) {
  const dialog = await screen.findByRole("dialog", name ? { name } : undefined);
  const first = dialog.querySelector<HTMLElement>(
    'input:not([type="hidden"]), textarea:not([aria-hidden="true"])',
  );
  if (!first) throw new Error("The dialog has no field");
  await waitFor(() => expect(first).toHaveFocus(), { timeout: 8000 });
  return dialog;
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
    const dialog = await settledDialog("New department");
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
    const dialog = await settledDialog();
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
    const dialog = await settledDialog();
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
    const dialog = await settledDialog("Deactivate 1 department?");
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

describe("review fixes", () => {
  it("shows an existing code read-only in the edit dialog and does not send it", async () => {
    mockList([row()]);
    let body: Record<string, unknown> = {};
    server.use(
      http.patch("*/api/v1/c/vdtc/masters/departments/d1", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(row({ name: "Audit team" }));
      }),
    );
    setup(["masters.view", "masters.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByText("Audit"));
    const dialog = await settledDialog("Edit department");
    const code = within(dialog).getByLabelText(/^Code/);
    expect(code).toBeDisabled();
    expect(code).toHaveValue("AUD");
    expect(within(dialog).getByText(/cannot be changed once it is set/)).toBeInTheDocument();
    const name = within(dialog).getByLabelText(/^Name/);
    await user.clear(name);
    await user.type(name, "Audit team");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body.name).toBe("Audit team"), { timeout: 8000 });
    expect(body).not.toHaveProperty("code");
  });

  it("limits an employment type name to 80 characters like the server", async () => {
    mockList([]);
    setup(["masters.view", "masters.manage"], "employment-types");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New employment type" }));
    const dialog = await settledDialog();
    expect(within(dialog).getByLabelText(/^Name/)).toHaveAttribute("maxlength", "80");
  });
});

describe("useMasterOptions", () => {
  function Probe() {
    const options = useMasterOptions("vdtc", "departments");
    return <p>{options.data ? `options:${options.data.length}` : "loading"}</p>;
  }

  it("pages through every active row instead of stopping at one page", async () => {
    const cursors: Array<string | null> = [];
    server.use(
      http.get("*/api/v1/c/vdtc/masters/departments", ({ request }) => {
        const url = new URL(request.url);
        const cursor = url.searchParams.get("cursor");
        cursors.push(cursor);
        expect(url.searchParams.get("status")).toBe("active");
        const second = cursor === "page2";
        const results = Array.from({ length: second ? 3 : 250 }, (_, i) =>
          row({ id: `${second ? "b" : "a"}${i}`, name: `Dept ${i}`, code: `D${i}X` }),
        );
        return HttpResponse.json({
          results,
          nextCursor: second ? null : "page2",
          prevCursor: null,
          count: 253,
        });
      }),
    );
    renderWithProviders(<Probe />, { me: true, route: "/c/vdtc/x", path: "/c/:company/x" });
    expect(await screen.findByText("options:253")).toBeInTheDocument();
    expect(cursors).toEqual([null, "page2"]);
  });
});

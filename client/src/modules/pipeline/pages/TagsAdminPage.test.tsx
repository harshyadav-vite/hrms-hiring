import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { axeViolations } from "@/test/axe";
import TagsAdminPage from "./TagsAdminPage";

vi.setConfig({ testTimeout: 30_000 });

const row = (over: Record<string, unknown> = {}) => ({
  id: "t1",
  name: "Strong fit",
  uses: 3,
  status: "active",
  mergedInto: null,
  deactivatedAt: null,
  deactivationReason: "",
  createdAt: "2026-11-30T09:00:00Z",
  updatedAt: "2026-11-30T09:00:00Z",
  ...over,
});

const ROWS = [
  row(),
  row({ id: "t2", name: "Keen", uses: 1 }),
  row({
    id: "t3",
    name: "Seasonal",
    uses: 0,
    status: "inactive",
    deactivationReason: "Not used",
  }),
  row({
    id: "t4",
    name: "Old keen",
    uses: 0,
    status: "inactive",
    mergedInto: { id: "t2", name: "Keen" },
  }),
];

function mockList(results: unknown[] = ROWS) {
  server.use(
    http.get("*/api/v1/c/vdtc/tags/admin", () =>
      HttpResponse.json({ results, nextCursor: null, prevCursor: null, count: results.length }),
    ),
    http.get("*/api/v1/c/vdtc/tags", () =>
      HttpResponse.json({
        results: [
          { id: "t1", name: "Strong fit", uses: 3 },
          { id: "t2", name: "Keen", uses: 1 },
        ],
      }),
    ),
  );
}

function setup(permissions = ["applications.tags.manage"]) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(<TagsAdminPage />, {
    me,
    route: "/c/vdtc/settings/tags",
    path: "/c/:company/settings/tags",
  });
}

async function settledDialog(name: string) {
  const dialog = await screen.findByRole("dialog", { name });
  const first = dialog.querySelector<HTMLElement>(
    'input:not([type="hidden"]), textarea:not([aria-hidden="true"])',
  );
  if (!first) throw new Error("The dialog has no field");
  await waitFor(() => expect(first).toHaveFocus(), { timeout: 8000 });
  return dialog;
}

beforeEach(() => window.localStorage.clear());

describe("TagsAdminPage", () => {
  it("lists tags with uses and status, and shows where a merged tag went", async () => {
    mockList();
    setup();
    expect(await screen.findByText("Strong fit")).toBeInTheDocument();
    expect(screen.getByText("merged into Keen")).toBeInTheDocument();
    expect(screen.getAllByText("Inactive").length).toBeGreaterThan(0);
    // Merge is offered for every tag that is not already merged (the API allows a switched-off
    // source too); an inactive tag also offers "Reactivate", a merged one neither.
    expect(screen.getByRole("button", { name: "Merge tag Strong fit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Merge tag Seasonal" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Merge tag Old keen" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reactivate tag Seasonal" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Reactivate tag Old keen" }),
    ).not.toBeInTheDocument();
  });

  it("links the Uses count to the applicants list filtered by that tag", async () => {
    mockList();
    window.sessionStorage.clear();
    setup();
    const user = userEvent.setup();
    const link = await screen.findByRole("link", { name: /3 uses of Strong fit/ });
    expect(link).toHaveAttribute("href", "/c/vdtc/applicants?tags=t1");
    expect(screen.queryByRole("link", { name: /of Seasonal/ })).not.toBeInTheDocument();
    link.addEventListener("click", (e) => e.preventDefault());
    await user.click(link);
    expect(JSON.parse(window.sessionStorage.getItem("dt:applicants:labels") ?? "{}")).toEqual({
      "tags:t1": "Strong fit",
    });
  });

  it("is not available without the manage key", async () => {
    mockList();
    setup(["applications.tags"]);
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
    expect(screen.queryByText("Strong fit")).not.toBeInTheDocument();
  });

  it("renames a tag, sends the clean name with an idempotency key", async () => {
    mockList();
    let body: Record<string, unknown> = {};
    let key: string | null = null;
    server.use(
      http.patch("*/api/v1/c/vdtc/tags/t1", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json(row({ name: "Very strong" }));
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Rename tag Strong fit" }));
    const dialog = await settledDialog("Rename tag");
    const field = within(dialog).getByLabelText(/^Tag name/);
    await user.clear(field);
    await user.type(field, "  Very   strong ");
    await user.click(within(dialog).getByRole("button", { name: "Rename tag" }));
    await waitFor(() => expect(body).toEqual({ name: "Very strong" }), { timeout: 8000 });
    expect(key).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
  });

  it("shows the server's message when the new name is taken", async () => {
    mockList();
    server.use(
      http.patch("*/api/v1/c/vdtc/tags/t1", () =>
        problem(400, "TAG_NAME_TAKEN", "A tag with this name already exists.", {
          fieldErrors: { name: ["A tag with this name already exists."] },
        }),
      ),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Rename tag Strong fit" }));
    const dialog = await settledDialog("Rename tag");
    const field = within(dialog).getByLabelText(/^Tag name/);
    await user.clear(field);
    await user.type(field, "KEEN");
    await user.click(within(dialog).getByRole("button", { name: "Rename tag" }));
    expect(
      await within(dialog).findByText("A tag with this name already exists."),
    ).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Rename tag" })).toBeInTheDocument();
  });

  it("merges into a tag picked from the list and never offers the tag itself", async () => {
    mockList();
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/tags/t1/merge", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          row({ status: "inactive", mergedInto: { id: "t2", name: "Keen" } }),
        );
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Merge tag Strong fit" }));
    const dialog = await settledDialog(`Merge "Strong fit"`);
    await user.click(within(dialog).getByRole("button", { name: "Merge" }));
    expect(await within(dialog).findByText("Pick the tag to merge into.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("combobox", { name: /Merge into/ }));
    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Keen (1)"]);
    await user.click(options[0] as HTMLElement);
    await user.click(within(dialog).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(body).toEqual({ targetId: "t2" }), { timeout: 8000 });
  });

  it("asks for a reason before switching a tag off and sends it", async () => {
    mockList();
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/tags/t2/deactivate", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(row({ id: "t2", status: "inactive" }));
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Deactivate tag Keen" }));
    const dialog = await settledDialog(`Deactivate "Keen"`);
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await within(dialog).findByText(/at least 3 characters/)).toBeInTheDocument();
    expect(body).toEqual({});
    await user.type(within(dialog).getByLabelText(/^Reason/), "Not needed");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(body).toEqual({ reason: "Not needed" }), { timeout: 8000 });
  });

  it("switches a tag back on", async () => {
    mockList();
    let called = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/tags/t3/activate", () => {
        called += 1;
        return HttpResponse.json(row({ id: "t3", status: "active" }));
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Reactivate tag Seasonal" }));
    await waitFor(() => expect(called).toBe(1), { timeout: 8000 });
  });

  it("has no serious accessibility violations, page or dialog", async () => {
    mockList();
    const { container } = setup();
    const user = userEvent.setup();
    await screen.findByText("Strong fit");
    expect(await axeViolations(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Deactivate tag Keen" }));
    const dialog = await settledDialog(`Deactivate "Keen"`);
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

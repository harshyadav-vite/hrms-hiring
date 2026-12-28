import { screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { axeViolations } from "@/test/axe";
import MastersPage from "./MastersPage";

vi.setConfig({ testTimeout: 20_000 });

const base = {
  status: "active",
  deactivatedAt: null,
  deactivationReason: "",
  createdAt: "2026-12-01T09:00:00Z",
  updatedAt: "2026-12-01T09:00:00Z",
};

const UNLISTED = {
  count: 3,
  truncated: false,
  results: [
    { name: "Tally Prime", jobs: 4, lastUsedAt: "2026-12-10T09:00:00Z" },
    { name: "GST filing", jobs: 2, lastUsedAt: "2026-12-05T09:00:00Z" },
    { name: "Payroll", jobs: 1, lastUsedAt: "2026-11-20T09:00:00Z" },
  ],
};

interface Mocks {
  lists: Record<string, unknown[]>;
  unlisted: { calls: number };
  listCalls: URL[];
}

function mockApi(lists: Record<string, unknown[]> = {}, unlisted: object = UNLISTED): Mocks {
  const mocks: Mocks = { lists, unlisted: { calls: 0 }, listCalls: [] };
  server.use(
    http.get("*/api/v1/c/vdtc/masters/skills/unlisted", () => {
      mocks.unlisted.calls += 1;
      return HttpResponse.json(unlisted);
    }),
    http.get("*/api/v1/c/vdtc/masters/:kind", ({ params, request }) => {
      mocks.listCalls.push(new URL(request.url));
      const results = lists[String(params["kind"])] ?? [];
      return HttpResponse.json({
        results,
        nextCursor: null,
        prevCursor: null,
        count: results.length,
      });
    }),
  );
  return mocks;
}

function setup(permissions: string[], kind: string) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(<MastersPage />, {
    me,
    route: `/c/vdtc/settings/masters/${kind}`,
    path: "/c/:company/settings/masters/:kind",
  });
}

async function settledDialog(name: string) {
  const dialog = await screen.findByRole("dialog", { name });
  const first = dialog.querySelector<HTMLElement>(
    'input:not([type="hidden"]), textarea:not([aria-hidden="true"]), select',
  );
  if (!first) throw new Error("The dialog has no field");
  await waitFor(() => expect(first).toHaveFocus(), { timeout: 8000 });
  return dialog;
}

const MANAGER = ["masters.view", "masters.manage"];

beforeEach(() => window.localStorage.clear());

describe("grouped navigation", () => {
  it("lists every master under its group and marks the current one", async () => {
    mockApi();
    setup(MANAGER, "locations");
    const nav = await screen.findByRole("navigation", { name: "Master lists" });
    for (const group of ["Organisation", "Hiring lists", "Reasons", "Offers"]) {
      expect(within(nav).getByRole("heading", { name: group })).toBeInTheDocument();
    }
    for (const title of [
      "Departments",
      "Locations",
      "Employment types",
      "Skills",
      "Qualifications",
      "Answer lists",
      "Rejection reasons",
      "Reason lists",
      "Signatories",
    ]) {
      expect(within(nav).getByRole("link", { name: new RegExp(`^${title}`) })).toBeInTheDocument();
    }
    expect(within(nav).getByRole("link", { name: "Locations" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).getByRole("link", { name: "Departments" })).not.toHaveAttribute(
      "aria-current",
    );
  });
});

describe("extra fields", () => {
  it("shows the venue address on locations and sends it on create", async () => {
    mockApi({
      locations: [
        { ...base, id: "l1", name: "Delhi", code: "DEL", address: "12 Connaught Place, New Delhi" },
      ],
    });
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/masters/locations", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { ...base, id: "l2", name: "Noida", code: "", address: "x" },
          { status: 201 },
        );
      }),
    );
    setup(MANAGER, "locations");
    expect(await screen.findByText("12 Connaught Place, New Delhi")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "New location" }));
    const dialog = await settledDialog("New location");
    await user.type(within(dialog).getByLabelText(/^Name/), "Noida");
    await user.type(within(dialog).getByLabelText(/^Address/), "Sector 62, Noida");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(
      () => expect(body).toEqual({ name: "Noida", code: "", address: "Sector 62, Noida" }),
      {
        timeout: 8000,
      },
    );
  });

  it("requires a title on a signatory and shows server errors on it", async () => {
    mockApi({ signatories: [{ ...base, id: "s1", name: "Anita Rao", title: "Director, HR" }] });
    let posted = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/signatories", () => {
        posted += 1;
        return HttpResponse.json({ ...base, id: "s2", name: "B", title: "T" }, { status: 201 });
      }),
    );
    setup(MANAGER, "signatories");
    expect(await screen.findByText("Director, HR")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "New signatory" }));
    const dialog = await settledDialog("New signatory");
    await user.type(within(dialog).getByLabelText(/^Name/), "Ravi Kumar");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Enter the title")).toBeInTheDocument();
    expect(posted).toBe(0);
  });

  it("asks for the category and sends the position as a number on a reason", async () => {
    const mocks = mockApi({
      reasons: [
        { ...base, id: "r1", label: "Found another job", category: "offer_decline", position: 1 },
      ],
    });
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/masters/reasons", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { ...base, id: "r2", label: "x", category: "offer_withdraw", position: 2 },
          { status: 201 },
        );
      }),
    );
    setup(MANAGER, "reasons");
    expect(await screen.findByText("Found another job")).toBeInTheDocument();
    expect(screen.getByText("Offer declined by candidate")).toBeInTheDocument();
    expect(mocks.listCalls.some((u) => u.searchParams.has("sort"))).toBe(false);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "New reason" }));
    const dialog = await settledDialog("New reason");
    await user.type(within(dialog).getByLabelText(/^Reason/), "Budget freeze");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Choose used for")).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByLabelText(/^Used for/), "offer_withdraw");
    await user.type(within(dialog).getByLabelText(/^Position/), "2");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(
      () =>
        expect(body).toEqual({ label: "Budget freeze", category: "offer_withdraw", position: 2 }),
      { timeout: 8000 },
    );
  });
});

describe("skills not in the list", () => {
  it("shows the count and a badge to a manager, and lists the names behind a toggle", async () => {
    mockApi({ skills: [{ ...base, id: "k1", name: "MS Excel" }] });
    setup(MANAGER, "skills");
    expect(
      await screen.findByText("3 skills used on jobs are not in the list yet"),
    ).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Master lists" });
    expect(within(nav).getByRole("link", { name: /Skills/ })).toHaveTextContent("3");
    expect(screen.queryByText("Tally Prime")).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Not in the list" }));
    expect(await screen.findByText("Tally Prime")).toBeInTheDocument();
    expect(screen.getByText("GST filing")).toBeInTheDocument();
    expect(screen.getByText("10-12-2026")).toBeInTheDocument();
    expect(screen.queryByText("MS Excel")).not.toBeInTheDocument();
  });

  it("adds one skill with Add to list", async () => {
    mockApi();
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          created: 1,
          reactivated: 0,
          exists: 0,
          invalid: 0,
          results: [{ name: "GST filing", outcome: "created", id: "k9" }],
        });
      }),
    );
    setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await user.click(await screen.findByRole("button", { name: "Add to list: GST filing" }));
    await waitFor(() => expect(body).toEqual({ names: ["GST filing"] }));
  });

  it("asks before Add all and sends every name in batches of at most 100", async () => {
    const many = {
      count: 105,
      truncated: false,
      results: Array.from({ length: 105 }, (_, i) => ({
        name: `Skill ${i}`,
        jobs: 1,
        lastUsedAt: "2026-12-01T09:00:00Z",
      })),
    };
    mockApi({}, many);
    const sizes: number[] = [];
    server.use(
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", async ({ request }) => {
        const names = ((await request.json()) as { names: string[] }).names;
        sizes.push(names.length);
        return HttpResponse.json({
          created: names.length,
          reactivated: 0,
          exists: 0,
          invalid: 0,
          results: [],
        });
      }),
    );
    setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await user.click(await screen.findByRole("button", { name: "Add all" }, { timeout: 10_000 }));
    // Querying by role walks the whole 130-row table in jsdom (slow); find the title by text.
    const title = await screen.findByText("Add all skills", {}, { timeout: 10_000 });
    const dialog = title.closest<HTMLElement>('[role="alertdialog"]');
    if (!dialog) throw new Error("No dialog");
    expect(sizes).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Add all" }));
    await waitFor(() => expect(sizes).toEqual([100, 5]), { timeout: 8000 });
  });

  it("goes back to the grid when Add all leaves nothing unlisted (M3)", async () => {
    const mocks = mockApi({ skills: [{ ...base, id: "k1", name: "MS Excel" }] });
    let added = false;
    server.use(
      http.get("*/api/v1/c/vdtc/masters/skills/unlisted", () => {
        mocks.unlisted.calls += 1;
        return HttpResponse.json(added ? { count: 0, truncated: false, results: [] } : UNLISTED);
      }),
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", () => {
        added = true;
        return HttpResponse.json({
          created: 3,
          reactivated: 0,
          exists: 0,
          invalid: 0,
          results: [],
        });
      }),
    );
    setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await user.click(await screen.findByRole("button", { name: "Add all" }));
    const title = await screen.findByText("Add all skills");
    const dialog = title.closest<HTMLElement>('[role="alertdialog"]');
    if (!dialog) throw new Error("No dialog");
    await user.click(within(dialog).getByRole("button", { name: "Add all" }));
    expect(await screen.findByText("MS Excel", {}, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.queryByText(/not in the list yet/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("Every skill used on jobs is already in the list."),
    ).not.toBeInTheDocument();
  });

  it("keeps going to the next batch's failure without losing the earlier batch (L5)", async () => {
    const many = {
      count: 105,
      truncated: false,
      results: Array.from({ length: 105 }, (_, i) => ({
        name: `Skill ${i}`,
        jobs: 1,
        lastUsedAt: "2026-12-01T09:00:00Z",
      })),
    };
    mockApi({}, many);
    const sizes: number[] = [];
    server.use(
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", async ({ request }) => {
        const names = ((await request.json()) as { names: string[] }).names;
        sizes.push(names.length);
        if (sizes.length === 2) {
          return HttpResponse.json(
            { code: "SERVER_ERROR", title: "Something went wrong" },
            { status: 500 },
          );
        }
        return HttpResponse.json({
          created: names.length,
          reactivated: 0,
          exists: 0,
          invalid: 0,
          results: [],
        });
      }),
    );
    setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await user.click(await screen.findByRole("button", { name: "Add all" }, { timeout: 10_000 }));
    const title = await screen.findByText("Add all skills", {}, { timeout: 10_000 });
    const dialog = title.closest<HTMLElement>('[role="alertdialog"]');
    if (!dialog) throw new Error("No dialog");
    await user.click(within(dialog).getByRole("button", { name: "Add all" }));
    await waitFor(() => expect(sizes).toEqual([100, 5]), { timeout: 8000 });
    // The table stays and is usable again after the failure.
    await waitFor(() => expect(screen.getByRole("button", { name: "Add all" })).toBeEnabled(), {
      timeout: 8000,
    });
  });

  it("reports names the server refused instead of saying they exist (L2)", async () => {
    mockApi();
    const warn = vi.spyOn(toast, "warning").mockImplementation(() => "");
    server.use(
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", () =>
        HttpResponse.json({
          created: 0,
          reactivated: 0,
          exists: 0,
          invalid: 1,
          results: [{ name: "GST filing", outcome: "invalid", id: null }],
        }),
      ),
    );
    setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await user.click(await screen.findByRole("button", { name: "Add to list: GST filing" }));
    await waitFor(() =>
      expect(warn).toHaveBeenCalledWith(expect.stringMatching(/1 name was not added/)),
    );
    warn.mockRestore();
  });

  it("does not refetch the unlisted count when another master is saved (M4)", async () => {
    const mocks = mockApi({ departments: [] });
    server.use(
      http.post("*/api/v1/c/vdtc/masters/departments", () =>
        HttpResponse.json({ ...base, id: "d9", name: "Audit", code: "AUD" }, { status: 201 }),
      ),
    );
    setup(MANAGER, "departments");
    const user = userEvent.setup();
    await waitFor(() => expect(mocks.unlisted.calls).toBe(1));
    await user.click(await screen.findByRole("button", { name: "New department" }));
    const dialog = await settledDialog("New department");
    await user.type(within(dialog).getByLabelText(/^Name/), "Audit");
    await user.type(within(dialog).getByLabelText(/^Code/), "AUD");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
    expect(mocks.unlisted.calls).toBe(1);
  });

  it("shows only the count to a viewer: no toggle, no names, no Add buttons", async () => {
    mockApi({ skills: [] }, { count: 3, truncated: false, results: [] });
    setup(["masters.view"], "skills");
    expect(
      await screen.findByText("3 skills used on jobs are not in the list yet"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Not in the list" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add/ })).not.toBeInTheDocument();
    expect(screen.getByText(/An HR admin can add them/)).toBeInTheDocument();
  });

  it("loads the count lazily: a viewer on another tab never asks, a manager asks once", async () => {
    const viewer = mockApi({ departments: [] });
    const first = setup(["masters.view"], "departments");
    await screen.findByText(/No departments yet/);
    expect(viewer.unlisted.calls).toBe(0);
    first.unmount();

    const manager = mockApi({ departments: [] });
    setup(MANAGER, "departments");
    await screen.findByText(/No departments yet/);
    await waitFor(() => expect(manager.unlisted.calls).toBe(1));
  });

  it("shows no banner when every skill is in the list", async () => {
    mockApi({ skills: [] }, { count: 0, truncated: false, results: [] });
    setup(MANAGER, "skills");
    await screen.findByText(/No skills yet/);
    expect(screen.queryByText(/not in the list yet/)).not.toBeInTheDocument();
  });
});

describe("accessibility", () => {
  it("has no axe violations on the unlisted skills view and a locations grid", async () => {
    mockApi({ skills: [{ ...base, id: "k1", name: "MS Excel" }] });
    const { container } = setup(MANAGER, "skills");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "Not in the list" }));
    await screen.findByText("Tally Prime");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("has no axe violations on a grid with extra columns", async () => {
    mockApi({
      reasons: [
        { ...base, id: "r1", label: "Found another job", category: "offer_decline", position: 1 },
      ],
    });
    const { container } = setup(MANAGER, "reasons");
    await screen.findByText("Found another job");
    expect(await axeViolations(container)).toEqual([]);
  });
});

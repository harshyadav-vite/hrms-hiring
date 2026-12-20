import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { getQueryClient } from "@/app/queryClient";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { axeViolations } from "@/test/axe";
import MastersPage from "../pages/MastersPage";

vi.setConfig({ testTimeout: 30_000 });

const base = {
  status: "active",
  deactivatedAt: null,
  deactivationReason: "",
  createdAt: "2026-12-01T09:00:00Z",
  updatedAt: "2026-12-01T09:00:00Z",
};
const LIST = { ...base, id: "al1", name: "Notice period", description: "How soon", itemCount: 3 };
const ITEMS = {
  id: "al1",
  updatedAt: "2026-12-01T09:00:00Z",
  items: [
    { id: "i1", label: "Immediate", position: 0 },
    { id: "i2", label: "15 days", position: 1 },
    { id: "i3", label: "30 days", position: 2 },
  ],
};

function setup(lists: unknown[] = [LIST]) {
  server.use(
    http.get("*/api/v1/c/vdtc/masters/skills/unlisted", () =>
      HttpResponse.json({ count: 0, truncated: false, results: [] }),
    ),
    http.get("*/api/v1/c/vdtc/masters/answer-lists/:id/items", () => HttpResponse.json(ITEMS)),
    http.get("*/api/v1/c/vdtc/masters/:kind", () =>
      HttpResponse.json({
        results: lists,
        nextCursor: null,
        prevCursor: null,
        count: lists.length,
      }),
    ),
  );
  const me = makeMe({
    companies: [makeCompany({ permissions: ["masters.view", "masters.manage"] })],
  });
  return renderWithProviders(<MastersPage />, {
    me,
    route: "/c/vdtc/settings/masters/answer-lists",
    path: "/c/:company/settings/masters/:kind",
  });
}

const labels = (dialog: HTMLElement) =>
  within(dialog)
    .getAllByLabelText(/^Item \d+$/)
    .map((el) => (el as HTMLInputElement).value);

async function openEdit() {
  const user = userEvent.setup();
  await user.click(await screen.findByText("Notice period"));
  const dialog = await screen.findByRole("dialog", { name: "Edit answer list" });
  await waitFor(() => expect(labels(dialog)).toEqual(["Immediate", "15 days", "30 days"]), {
    timeout: 8000,
  });
  // The dialog moves focus to Name when its open transition ends; wait for that before typing.
  await waitFor(() => expect(within(dialog).getByLabelText(/^Name/)).toHaveFocus(), {
    timeout: 8000,
  });
  return { user, dialog };
}

describe("AnswerListDialog", () => {
  it("shows the item count column and loads the ordered items into the editor", async () => {
    setup();
    expect(await screen.findByText("How soon")).toBeInTheDocument();
    await openEdit();
  });

  it("moves an item with the buttons, keeps focus on it, and saves the new order with the same ids", async () => {
    setup();
    let put: { items: Array<{ id?: string; label: string }>; expectedUpdatedAt?: string } | null =
      null;
    let patched = 0;
    server.use(
      http.patch("*/api/v1/c/vdtc/masters/answer-lists/al1", () => {
        patched += 1;
        return HttpResponse.json(LIST);
      }),
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", async ({ request }) => {
        put = (await request.json()) as typeof put;
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("button", { name: "Move item 3 up" }));
    expect(labels(dialog)).toEqual(["Immediate", "30 days", "15 days"]);
    expect(within(dialog).getByRole("button", { name: "Move item 2 up" })).toHaveFocus();
    expect(screen.getByText("Item moved to position 2 of 3.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(put).not.toBeNull(), { timeout: 8000 });
    expect(put).toEqual({
      items: [
        { id: "i1", label: "Immediate" },
        { id: "i3", label: "30 days" },
        { id: "i2", label: "15 days" },
      ],
      expectedUpdatedAt: "2026-12-01T09:00:00Z",
    });
    expect(patched).toBe(0);
  });

  it("disables Move up on the first item and Move down on the last", async () => {
    setup();
    const { dialog } = await openEdit();
    expect(within(dialog).getByRole("button", { name: "Move item 1 up" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Move item 3 down" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Move item 2 up" })).toBeEnabled();
  });

  it("exposes a keyboard drag handle for every item", async () => {
    setup();
    const { dialog } = await openEdit();
    const grips = within(dialog).getAllByRole("button", { name: /^Reorder item \d\. Press space/ });
    expect(grips).toHaveLength(3);
  });

  it("adds an item with Enter, renames, removes, and drops blank rows on save", async () => {
    setup();
    let put: { items: Array<{ id?: string; label: string }> } | null = null;
    server.use(
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", async ({ request }) => {
        put = (await request.json()) as typeof put;
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByLabelText("Item 3"));
    await user.keyboard("{Enter}");
    const fourth = within(dialog).getByLabelText("Item 4");
    expect(fourth).toHaveFocus();
    await user.keyboard("{Enter}"); // a fifth, left blank
    await user.type(within(dialog).getByLabelText("Item 4"), "60 days");
    await user.click(within(dialog).getByRole("button", { name: "Remove item 1" }));
    expect(labels(dialog)).toEqual(["15 days", "30 days", "60 days", ""]);
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(put).not.toBeNull(), { timeout: 8000 });
    expect(put).toMatchObject({
      items: [{ id: "i2", label: "15 days" }, { id: "i3", label: "30 days" }, { label: "60 days" }],
    });
  });

  it("marks a repeated item and does not save until it is fixed", async () => {
    setup();
    let puts = 0;
    server.use(
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", () => {
        puts += 1;
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    const second = within(dialog).getByLabelText("Item 2");
    await user.clear(second);
    await user.type(second, "immediate");
    expect(within(dialog).getByText("Same as item 1")).toBeInTheDocument();
    expect(second).toHaveAttribute("aria-invalid", "true");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("Fix the items marked in red first."),
    ).toBeInTheDocument();
    expect(puts).toBe(0);
  });

  it("stops at 100 items", async () => {
    setup();
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists/:id/items", () =>
        HttpResponse.json({
          ...ITEMS,
          items: Array.from({ length: 100 }, (_, i) => ({
            id: `u${i}`,
            label: `Opt ${i}`,
            position: i,
          })),
        }),
      ),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByText("Notice period"));
    const dialog = await screen.findByRole("dialog", { name: "Edit answer list" });
    await waitFor(() => expect(within(dialog).getAllByLabelText(/^Item \d+$/)).toHaveLength(100), {
      timeout: 8000,
    });
    expect(within(dialog).getByRole("button", { name: "Add item" })).toBeDisabled();
    expect(within(dialog).getByText(/at most 100 items/)).toBeInTheDocument();
  });

  it("creates the list, then its items with the new list's id", async () => {
    setup([]);
    const calls: string[] = [];
    let items: unknown = null;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/answer-lists", async ({ request }) => {
        calls.push(`POST ${JSON.stringify(await request.json())}`);
        return HttpResponse.json(
          { ...LIST, id: "new1", name: "Experience", updatedAt: "2026-12-02T09:00:00Z" },
          { status: 201 },
        );
      }),
      http.put("*/api/v1/c/vdtc/masters/answer-lists/new1/items", async ({ request }) => {
        calls.push("PUT");
        items = await request.json();
        return HttpResponse.json({ ...ITEMS, id: "new1" });
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New answer list" }));
    const dialog = await screen.findByRole("dialog", { name: "New answer list" });
    await waitFor(() => expect(within(dialog).getByLabelText(/^Name/)).toHaveFocus(), {
      timeout: 8000,
    });
    await user.type(within(dialog).getByLabelText(/^Name/), "Experience");
    await user.type(within(dialog).getByLabelText("Item 1"), "Fresher");
    await user.keyboard("{Enter}");
    await user.keyboard("1-3 years");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls).toHaveLength(2), { timeout: 8000 });
    expect(calls[0]).toBe('POST {"name":"Experience","description":""}');
    expect(items).toEqual({
      items: [{ label: "Fresher" }, { label: "1-3 years" }],
      expectedUpdatedAt: "2026-12-02T09:00:00Z",
    });
  });

  it("keeps the dialog open on the saved list when the items step fails, and retries only the items", async () => {
    setup([]);
    let posts = 0;
    let puts = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/answer-lists", () => {
        posts += 1;
        return HttpResponse.json({ ...LIST, id: "new1", name: "Experience" }, { status: 201 });
      }),
      http.put("*/api/v1/c/vdtc/masters/answer-lists/new1/items", () => {
        puts += 1;
        if (puts === 1) {
          return HttpResponse.json(
            {
              code: "VALIDATION_ERROR",
              title: "Invalid",
              fieldErrors: { items: ["Item 1 is empty."] },
            },
            { status: 400 },
          );
        }
        return HttpResponse.json({ ...ITEMS, id: "new1" });
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New answer list" }));
    const dialog = await screen.findByRole("dialog", { name: "New answer list" });
    await user.type(within(dialog).getByLabelText(/^Name/), "Experience");
    await user.type(within(dialog).getByLabelText("Item 1"), "Fresher");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText(/The list was saved, but its items were not/),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
    expect(posts).toBe(1);
    expect(puts).toBe(2);
  });

  it("has no axe violations with the editor open", async () => {
    setup();
    const { dialog } = await openEdit();
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("sends an edited name again when the items step failed before (H1) and says the list was saved (M1)", async () => {
    setup();
    const patches: Array<{ name: string; expectedUpdatedAt: string }> = [];
    let puts = 0;
    const putStamps: Array<string | undefined> = [];
    server.use(
      http.patch("*/api/v1/c/vdtc/masters/answer-lists/al1", async ({ request }) => {
        const body = (await request.json()) as { name: string; expectedUpdatedAt: string };
        patches.push(body);
        return HttpResponse.json({
          ...LIST,
          name: body.name,
          updatedAt: `2026-12-02T09:00:0${patches.length}Z`,
        });
      }),
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", async ({ request }) => {
        puts += 1;
        putStamps.push(
          ((await request.json()) as { expectedUpdatedAt?: string }).expectedUpdatedAt,
        );
        if (puts === 1) {
          return HttpResponse.json(
            { code: "VALIDATION_ERROR", title: "Invalid", fieldErrors: { items: ["Try again."] } },
            { status: 400 },
          );
        }
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    const name = within(dialog).getByLabelText(/^Name/);
    await user.clear(name);
    await user.type(name, "Notice");
    await user.click(within(dialog).getByRole("button", { name: "Move item 3 up" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText(/The list was saved, but its items were not\. Try again\./),
    ).toBeInTheDocument();
    await user.clear(name);
    await user.type(name, "Notice v2");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
    expect(patches.map((p) => p.name)).toEqual(["Notice", "Notice v2"]);
    expect(patches[0]?.expectedUpdatedAt).toBe("2026-12-01T09:00:00Z");
    expect(patches[1]?.expectedUpdatedAt).toBe("2026-12-02T09:00:01Z");
    expect(putStamps).toEqual(["2026-12-02T09:00:01Z", "2026-12-02T09:00:02Z"]);
  });

  it("keeps the baseline from when the dialog opened if the items are refetched meanwhile (M2)", async () => {
    setup();
    let stamp: string | undefined;
    server.use(
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", async ({ request }) => {
        stamp = ((await request.json()) as { expectedUpdatedAt?: string }).expectedUpdatedAt;
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    let refetched = 0;
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists/:id/items", () => {
        refetched += 1;
        return HttpResponse.json({ ...ITEMS, updatedAt: "2026-12-03T10:00:00Z" });
      }),
    );
    // Any masters write invalidates the ["masters", company] prefix, which refetches the open items.
    await getQueryClient().invalidateQueries({ queryKey: ["masters", "vdtc"] });
    await waitFor(() => expect(refetched).toBeGreaterThan(0), { timeout: 8000 });
    await user.click(within(dialog).getByRole("button", { name: "Move item 3 up" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(stamp).toBeDefined(), { timeout: 8000 });
    expect(stamp).toBe("2026-12-01T09:00:00Z");
  });

  it("marks an over-long item, focuses it and does not save (L5, L4)", async () => {
    setup();
    let puts = 0;
    server.use(
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", () => {
        puts += 1;
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    const second = within(dialog).getByLabelText("Item 2");
    fireEvent.change(second, { target: { value: "x".repeat(201) } });
    expect(within(dialog).getByText("Use 200 characters or fewer")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("Fix the items marked in red first."),
    ).toBeInTheDocument();
    expect(second).toHaveFocus();
    expect(puts).toBe(0);
  });

  it("cannot be cancelled while a save is running (L3)", async () => {
    setup();
    server.use(
      http.put("*/api/v1/c/vdtc/masters/answer-lists/al1/items", async () => {
        await delay(600);
        return HttpResponse.json(ITEMS);
      }),
    );
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("button", { name: "Move item 3 up" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled(),
    );
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "Edit answer list" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), {
      timeout: 8000,
    });
  });

  it("moves focus to Add item when the last item is removed (L4)", async () => {
    setup();
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists/:id/items", () =>
        HttpResponse.json({ ...ITEMS, items: [{ id: "i1", label: "Only", position: 0 }] }),
      ),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByText("Notice period"));
    const dialog = await screen.findByRole("dialog", { name: "Edit answer list" });
    await waitFor(() => expect(labels(dialog)).toEqual(["Only"]), { timeout: 8000 });
    await waitFor(() => expect(within(dialog).getByLabelText(/^Name/)).toHaveFocus(), {
      timeout: 8000,
    });
    await user.click(within(dialog).getByRole("button", { name: "Remove item 1" }));
    expect(within(dialog).getByRole("button", { name: "Add item" })).toHaveFocus();
  });

  it("uses a single-line description (L1)", async () => {
    setup();
    const { dialog } = await openEdit();
    expect(within(dialog).getByLabelText("Description").tagName).toBe("INPUT");
  });
});

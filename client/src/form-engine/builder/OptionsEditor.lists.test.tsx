import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { flatQuestions } from "./ops";
import type { BuilderLists } from "./lists";
import { listOptionId, QUALIFICATIONS_SOURCE_ID } from "./optionSource";
import { addQuestion, addSectionWithTitle, emitted, mountBuilder, type Harness } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

const LIST_ID = "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b";
const row = (n: number) => `0193a1b2-0000-7000-8000-aaaaaaaaaa0${n}`;

function fakeLists(overrides: Partial<BuilderLists> = {}) {
  let items = [
    { id: row(1), label: "Immediate" },
    { id: row(2), label: "15 days" },
    { id: row(3), label: "30 days" },
  ];
  const lists: BuilderLists = {
    answerLists: {
      loading: false,
      failed: false,
      lists: [{ id: LIST_ID, name: "Notice period", itemCount: 3 }],
    },
    fetchItems: vi.fn(async (source) => ({
      name: source.type === "qualifications" ? "Qualifications" : "Notice period",
      items,
    })),
    fetchQualificationNames: vi.fn(async () => ["B.Com", "M.Com", "MBA"]),
    ...overrides,
  };
  return { lists, setItems: (next: typeof items) => (items = next) };
}

async function build(
  lists: BuilderLists | undefined,
  type: "dropdown" | "education" = "dropdown",
): Promise<Harness> {
  const h = mountBuilder(lists ? { lists } : {});
  await addSectionWithTitle(h, "Extra");
  await addQuestion(h, "Extra", type, "Notice period");
  return h;
}
const lastQ = async (h: Harness) => {
  const q = flatQuestions(await emitted(h)).at(-1);
  if (!q) throw new Error("no question");
  return q;
};
const fill = async (h: Harness, name: RegExp | string) => {
  await h.user.click(screen.getByRole("button", { name: "Fill from a list" }));
  await h.user.click(await screen.findByRole("menuitem", { name }));
};

describe("Fill from a list", () => {
  it("is not offered without a list provider", async () => {
    await build(undefined);
    expect(screen.queryByRole("button", { name: "Fill from a list" })).not.toBeInTheDocument();
  });

  it("lists Qualifications first, then the active answer lists", async () => {
    const { lists } = fakeLists();
    const h = await build(lists);
    await h.user.click(screen.getByRole("button", { name: "Fill from a list" }));
    const items = (await screen.findAllByRole("menuitem")).map((m) => m.textContent);
    expect(items).toEqual(["Qualifications", "Notice period (3 items)"]);
  });

  it("copies an answer list into the options with stable ids and shows the link", async () => {
    const { lists } = fakeLists();
    const h = await build(lists);
    await h.user.clear(screen.getByRole("textbox", { name: "Option 1" })); // nothing typed: no confirm
    await fill(h, /^Notice period/);
    expect(await screen.findByText(/From list:/)).toHaveTextContent("Notice period");
    expect(screen.getByRole("textbox", { name: "Option 3" })).toHaveValue("30 days");
    const q = await lastQ(h);
    expect(q.optionSource).toEqual({ type: "answerList", id: LIST_ID, name: "Notice period" });
    expect(q.options?.map((o) => o.id)).toEqual([row(1), row(2), row(3)].map(listOptionId));
  });

  it("fills from Qualifications with the fixed source id", async () => {
    const { lists } = fakeLists();
    const h = await build(lists);
    await fill(h, "Qualifications");
    await screen.findByText(/From list:/);
    expect((await lastQ(h)).optionSource).toEqual({
      type: "qualifications",
      id: QUALIFICATIONS_SOURCE_ID,
      name: "Qualifications",
    });
  });

  it("asks before replacing options that have text, and keeps them on Cancel", async () => {
    const { lists } = fakeLists();
    const h = await build(lists);
    await h.user.type(screen.getByRole("textbox", { name: "Option 1" }), "My own");
    await fill(h, /^Notice period/);
    const dialog = await screen.findByRole("alertdialog");
    await h.user.click(within(dialog).getByRole("button", { name: /cancel/i }));
    expect(screen.getByRole("textbox", { name: "Option 1" })).toHaveValue("My own");
    expect(lists.fetchItems).not.toHaveBeenCalled();
    await fill(h, /^Notice period/);
    await h.user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Replace options",
      }),
    );
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "Option 1" })).toHaveValue("Immediate"),
    );
  });

  it("says so when the list cannot be loaded and leaves the options alone", async () => {
    const { lists } = fakeLists({ fetchItems: vi.fn().mockRejectedValue(new Error("403")) });
    const h = await build(lists);
    await fill(h, /^Notice period/);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not load that list/i);
    expect(screen.queryByText(/From list:/)).not.toBeInTheDocument();
    expect((await lastQ(h)).optionSource).toBeUndefined();
  });

  it("an empty list is refused with a reason", async () => {
    const { lists } = fakeLists({
      fetchItems: vi.fn(async () => ({ name: "Notice period", items: [] })),
    });
    const h = await build(lists);
    await fill(h, /^Notice period/);
    expect(await screen.findByRole("alert")).toHaveTextContent(/no items yet/i);
  });
});

describe("Refresh and Unlink", () => {
  async function linked() {
    const kit = fakeLists();
    const h = await build(kit.lists);
    await fill(h, /^Notice period/);
    await screen.findByText(/From list:/);
    return { ...kit, h };
  }

  it("Refresh re-copies the list and keeps the ids of items that are still there", async () => {
    const { h, setItems } = await linked();
    const before = (await lastQ(h)).options ?? [];
    setItems([
      { id: row(3), label: "One month" },
      { id: row(1), label: "Immediate" },
      { id: row(9), label: "60 days" },
    ]);
    await h.user.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "Option 1" })).toHaveValue("One month"),
    );
    const after = (await lastQ(h)).options ?? [];
    expect(after.map((o) => o.label)).toEqual(["One month", "Immediate", "60 days"]);
    expect(after[0]?.id).toBe(before[2]?.id);
    expect(after[1]?.id).toBe(before[0]?.id);
    expect(screen.getByText(/From list:/)).toBeInTheDocument();
  });

  it("a failed Refresh keeps the options and the link", async () => {
    const { h, lists } = await linked();
    vi.mocked(lists.fetchItems).mockRejectedValueOnce(new Error("gone"));
    await h.user.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/your options were not changed/i);
    expect(screen.getByRole("textbox", { name: "Option 1" })).toHaveValue("Immediate");
    expect(screen.getByText(/From list:/)).toBeInTheDocument();
  });

  it("typing in an option unlinks the question and keeps the text", async () => {
    const { h } = await linked();
    await h.user.type(screen.getByRole("textbox", { name: "Option 2" }), "!");
    await waitFor(() => expect(screen.queryByText(/From list:/)).not.toBeInTheDocument());
    expect(screen.getByRole("textbox", { name: "Option 2" })).toHaveValue("15 days!");
    expect((await lastQ(h)).optionSource).toBeUndefined();
  });

  it("Unlink keeps the options", async () => {
    const { h } = await linked();
    await h.user.click(screen.getByRole("button", { name: "Unlink" }));
    await waitFor(() => expect(screen.queryByText(/From list:/)).not.toBeInTheDocument());
    const q = await lastQ(h);
    expect(q.optionSource).toBeUndefined();
    expect(q.options).toHaveLength(3);
  });

  it("hides Refresh (but keeps Unlink) when the question is linked and there is no list provider", async () => {
    const source = { type: "answerList" as const, id: LIST_ID, name: "Notice period" };
    const kit = fakeLists();
    const h = await build(kit.lists);
    await fill(h, /^Notice period/);
    await screen.findByText(/From list:/);
    const linkedSchema = await emitted(h);
    h.result.unmount();
    const bare = mountBuilder({ initial: linkedSchema });
    const outline = await screen.findByRole("navigation", { name: "Form outline" });
    await bare.user.click(within(outline).getByText("Notice period"));
    await screen.findByText(/From list:/);
    expect(flatQuestions(await emitted(bare)).at(-1)?.optionSource).toEqual(source);
    expect(screen.queryByRole("button", { name: "Refresh" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unlink" })).toBeInTheDocument();
  });

  it("is axe-clean with the menu closed and open", async () => {
    const { h } = await linked();
    expect(await axeViolations(h.result.container)).toEqual([]);
    await h.user.click(screen.getByRole("button", { name: "Fill from a list" }));
    await screen.findByRole("menu");
    expect(await axeViolations(document.body)).toEqual([]);
  });
});

describe("Suggest degrees", () => {
  it("copies the qualification names into the education question and can be turned off", async () => {
    const { lists } = fakeLists();
    const h = await build(lists, "education");
    await h.user.click(screen.getByRole("switch", { name: /suggest degrees/i }));
    await waitFor(() => expect(screen.getByText(/3 degrees are suggested/)).toBeInTheDocument());
    expect((await lastQ(h)).degreeSuggestions).toEqual(["B.Com", "M.Com", "MBA"]);
    expect(await axeViolations(h.result.container)).toEqual([]);
    await h.user.click(screen.getByRole("switch", { name: /suggest degrees/i }));
    await waitFor(() => expect(screen.queryByText(/are suggested/)).not.toBeInTheDocument());
    expect((await lastQ(h)).degreeSuggestions).toBeUndefined();
  });

  it("Refresh picks up changes to the Qualifications list", async () => {
    const { lists } = fakeLists();
    const h = await build(lists, "education");
    await h.user.click(screen.getByRole("switch", { name: /suggest degrees/i }));
    await screen.findByText(/3 degrees are suggested/);
    vi.mocked(lists.fetchQualificationNames).mockResolvedValueOnce(["CA", "CS"]);
    await h.user.click(screen.getByRole("button", { name: "Refresh" }));
    await screen.findByText(/2 degrees are suggested/);
    expect((await lastQ(h)).degreeSuggestions).toEqual(["CA", "CS"]);
  });

  it("stays off and explains when the Qualifications list is empty", async () => {
    const { lists } = fakeLists({ fetchQualificationNames: vi.fn(async () => []) });
    const h = await build(lists, "education");
    await h.user.click(screen.getByRole("switch", { name: /suggest degrees/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/list is empty/i);
    expect(screen.getByRole("switch", { name: /suggest degrees/i })).not.toBeChecked();
  });

  it("is not offered without a list provider", async () => {
    await build(undefined, "education");
    expect(screen.queryByRole("switch", { name: /suggest degrees/i })).not.toBeInTheDocument();
  });
});

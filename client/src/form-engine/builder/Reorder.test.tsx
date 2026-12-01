import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FormSchema, Question, QuestionType } from "../schema";
import { defaultApplicationSchema } from "./defaults";
import { resolveDrop } from "./nav";
import { mountBuilder, emitted } from "./testkit";

vi.setConfig({ testTimeout: 30000 });

function q(id: string, label: string, type: QuestionType = "short_text"): Question {
  return { id, type, label, required: false, pii: "none" };
}
function twoSections(): FormSchema {
  const base = defaultApplicationSchema();
  return {
    ...base,
    sections: [
      ...base.sections,
      { id: "sone111", title: "Skills", items: [q("qaaaaa1", "Alpha"), q("qaaaaa2", "Beta"), q("qaaaaa3", "Gamma")] },
      { id: "stwo111", title: "Extras", items: [q("qaaaaa4", "Delta")] },
    ],
  };
}
const order = (s: FormSchema) => s.sections.map((x) => `${x.id}:${x.items.map((i) => i.id).join(",")}`);
const grip = (name: RegExp) => screen.getByRole("button", { name });
const liveText = () => screen.getAllByRole("status").map((n) => n.textContent).join(" | ");

describe("resolveDrop", () => {
  const schema = twoSections();
  it("question onto question takes its place, in the same or another section", () => {
    expect(resolveDrop(schema, "qaaaaa1", "qaaaaa3")).toEqual({ kind: "question", sectionId: "sone111", index: 2 });
    expect(resolveDrop(schema, "qaaaaa1", "qaaaaa4")).toEqual({ kind: "question", sectionId: "stwo111", index: 0 });
  });
  it("question onto a section header goes to the end of that section", () => {
    expect(resolveDrop(schema, "qaaaaa1", "stwo111")).toEqual({ kind: "question", sectionId: "stwo111", index: 1 });
  });
  it("section onto a section or one of its questions takes that section's place", () => {
    expect(resolveDrop(schema, "stwo111", "sone111")).toEqual({ kind: "section", index: 1 });
    expect(resolveDrop(schema, "sone111", "qaaaaa4")).toEqual({ kind: "section", index: 2 });
  });
  it("never targets the locked default block", () => {
    expect(resolveDrop(schema, "qaaaaa1", "qfullname").kind).toBe("refuse");
    expect(resolveDrop(schema, "qaaaaa1", "sdefault").kind).toBe("refuse");
    expect(resolveDrop(schema, "sone111", "sdefault").kind).toBe("refuse");
  });
});

describe("keyboard reorder (Alt+Arrow on the grip)", () => {
  it("moves a question within its section and announces the new position", async () => {
    const h = mountBuilder({ initial: twoSections() });
    const handle = grip(/Reorder question 1 of 3 in Skills: Alpha/);
    handle.focus();
    await h.user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    const schema = await emitted(h);
    expect(order(schema)[1]).toBe("sone111:qaaaaa2,qaaaaa1,qaaaaa3");
    expect(liveText()).toMatch(/Moved to position 2 of 3 in Skills/);
  });

  it("crosses into the next section at the edge, never into the default block", async () => {
    const h = mountBuilder({ initial: twoSections() });
    grip(/Reorder question 3 of 3 in Skills: Gamma/).focus();
    await h.user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    let schema = await emitted(h);
    expect(order(schema).slice(1)).toEqual(["sone111:qaaaaa1,qaaaaa2", "stwo111:qaaaaa3,qaaaaa4"]);
    // the first question of the first free section cannot move up into the locked block
    grip(/Reorder question 1 of 2 in Skills: Alpha/).focus();
    await h.user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    schema = await emitted(h);
    expect(order(schema)[0]).toMatch(/^sdefault:qfullname,qemail,qphone,qresume,qdeclaration$/);
    expect(liveText()).toMatch(/Already at the top/);
  });

  it("moves a section up and down but not above the default block", async () => {
    const h = mountBuilder({ initial: twoSections() });
    grip(/Reorder section 3: Extras/).focus();
    await h.user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    expect((await emitted(h)).sections.map((s) => s.id)).toEqual(["sdefault", "stwo111", "sone111"]);
    grip(/Reorder section 2: Extras/).focus();
    await h.user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    expect((await emitted(h)).sections.map((s) => s.id)).toEqual(["sdefault", "stwo111", "sone111"]);
    expect(liveText()).toMatch(/Already at the top/);
  });

  it("the default block has no grip, only a lock", () => {
    mountBuilder({ initial: twoSections() });
    expect(screen.queryByRole("button", { name: /Reorder question .* Full name/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Reorder section 1/ })).toBeNull();
  });

  it("the centre pane has Move up / Move down buttons and Move to section for the open question", async () => {
    const h = mountBuilder({ initial: twoSections() });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Beta/ }));
    await h.user.click(screen.getByRole("button", { name: "Move question down" }));
    expect(order(await emitted(h))[1]).toBe("sone111:qaaaaa1,qaaaaa3,qaaaaa2");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Move to section" }), "Extras");
    expect(order(await emitted(h)).slice(1)).toEqual(["sone111:qaaaaa1,qaaaaa3", "stwo111:qaaaaa4,qaaaaa2"]);
  });

  it("Alt+Arrow on a collapsed question row moves it too", async () => {
    const h = mountBuilder({ initial: twoSections() });
    screen.getByRole("button", { name: /Edit question: Beta/ }).focus();
    await h.user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    expect(order(await emitted(h))[1]).toBe("sone111:qaaaaa2,qaaaaa1,qaaaaa3");
  });
});

describe("drag and drop sensors", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lifts with Space, announces, moves with arrows and drops with Space", async () => {
    // jsdom has no layout: give sortable nodes stacked rectangles in document order.
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const nodes = Array.from(document.querySelectorAll("[data-sortable-node]"));
      const i = nodes.indexOf(this);
      const top = i < 0 ? 0 : i * 40;
      const height = i < 0 ? 0 : 30;
      return { x: 0, y: top, top, left: 0, right: 200, bottom: top + height, width: i < 0 ? 0 : 200, height, toJSON: () => ({}) } as DOMRect;
    });
    const h = mountBuilder({ initial: twoSections() });
    const handle = grip(/Reorder question 1 of 3 in Skills: Alpha/);
    expect(handle).toHaveAttribute("aria-roledescription", "sortable");
    handle.focus();
    await h.user.keyboard("[Space]");
    await waitFor(() => expect(document.body.textContent).toMatch(/question Alpha is over/));
    await act(async () => {
      await h.user.keyboard("[ArrowDown]");
    });
    await act(async () => {
      await h.user.keyboard("[Space]");
    });
    const schema = await emitted(h);
    expect(order(schema)[1]).toBe("sone111:qaaaaa2,qaaaaa1,qaaaaa3");
    expect(document.body.textContent).toMatch(/Dropped question Alpha/);
  });

  it("Escape cancels a lift and leaves the order alone", async () => {
    const h = mountBuilder({ initial: twoSections() });
    const handle = grip(/Reorder question 1 of 3 in Skills: Alpha/);
    handle.focus();
    await h.user.keyboard("[Space]");
    await h.user.keyboard("[Escape]");
    expect(document.body.textContent).toMatch(/Move cancelled/);
    expect(order(h.latest())[1]).toBe("sone111:qaaaaa1,qaaaaa2,qaaaaa3");
  });

  it("explains the keys to screen reader users", () => {
    mountBuilder({ initial: twoSections() });
    expect(document.body.textContent).toMatch(/press Space to pick the item up/);
  });
});

describe("readOnly", () => {
  it("shows no grips and no edit controls", () => {
    mountBuilder({ initial: twoSections(), readOnly: true });
    expect(screen.queryByRole("button", { name: /^Reorder/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /add section/i })).toBeNull();
    expect(within(screen.getByRole("toolbar")).getByText("Read only")).toBeInTheDocument();
  });
});

import { describe, expect, it } from "vitest";
import { validateSchemaAs } from "../engine/validateSchema";
import type { FormSchema, OptionSource } from "../schema";
import { defaultApplicationSchema } from "./defaults";
import * as ops from "./ops";
import { listOptionId, optionsFromItems, qualificationsSource } from "./optionSource";

const SRC: OptionSource = {
  type: "answerList",
  id: "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b",
  name: "Notice period",
};
const ITEMS = [
  { id: "0193a1b2-0000-7000-8000-aaaaaaaaaa01", label: "Immediate" },
  { id: "0193a1b2-0000-7000-8000-aaaaaaaaaa02", label: "15 days" },
  { id: "0193a1b2-0000-7000-8000-aaaaaaaaaa03", label: "30 days" },
];

function withQuestion(type: Parameters<typeof ops.addQuestion>[2] = "dropdown"): {
  schema: FormSchema;
  id: string;
} {
  const base = defaultApplicationSchema("I declare.");
  const sec = ops.addSection(base);
  if (!sec.ok) throw new Error(sec.reason);
  const q = ops.addQuestion(sec.schema, sec.section.id, type);
  if (!q.ok) throw new Error(q.reason);
  const titled = ops.updateSection(q.schema, sec.section.id, { title: "More" });
  if (!titled.ok) throw new Error(titled.reason);
  const labelled = ops.updateQuestion(titled.schema, q.question.id, { label: "Notice period" });
  if (!labelled.ok) throw new Error(labelled.reason);
  return { schema: labelled.schema, id: q.question.id };
}
const question = (schema: FormSchema, id: string) => {
  const found = ops.findQuestion(schema, id);
  if (!found) throw new Error("gone");
  return found.question;
};

describe("option ids from master rows", () => {
  it("are 'o' + the last 12 hex digits, the same every time", () => {
    expect(listOptionId("0193a1b2-0000-7000-8000-aaaaaaaaaa01")).toBe("oaaaaaaaaaa01");
    expect(listOptionId("0193a1b2-0000-7000-8000-aaaaaaaaaa01")).toBe(
      listOptionId("0193A1B2-0000-7000-8000-AAAAAAAAAA01"),
    );
  });

  it("differ for rows made in the same millisecond (the timestamp is not used)", () => {
    const ids = ITEMS.map((i) => listOptionId(i.id));
    expect(new Set(ids).size).toBe(3);
  });

  it("are valid schema ids, at most 100 options, and a clash gets a fresh id", () => {
    const many = Array.from({ length: 130 }, (_, i) => ({
      id: `0193a1b2-0000-7000-8000-${String(i).padStart(12, "0")}`,
      label: `L${i}`,
    }));
    const out = optionsFromItems(many);
    expect(out).toHaveLength(100);
    expect(out.every((o) => /^o[a-z0-9]{5,23}$/.test(o.id))).toBe(true);
    const clash = optionsFromItems([ITEMS[0]!, { ...ITEMS[0]!, label: "Twin" }]);
    expect(new Set(clash.map((o) => o.id)).size).toBe(2);
  });
});

describe("fill from a list", () => {
  it("copies the items as options, records the source and gives a valid form", () => {
    const { schema, id } = withQuestion();
    const res = ops.fillFromList(schema, id, SRC, ITEMS);
    if (!res.ok) throw new Error(res.reason);
    const q = question(res.schema, id);
    expect(q.options?.map((o) => o.label)).toEqual(["Immediate", "15 days", "30 days"]);
    expect(q.options?.map((o) => o.id)).toEqual(ITEMS.map((i) => listOptionId(i.id)));
    expect(q.optionSource).toEqual(SRC);
    expect(validateSchemaAs(res.schema, "application")).toEqual([]);
  });

  it("also works for the qualifications list and for checkboxes and multiple choice", () => {
    for (const type of ["checkboxes", "multiple_choice"] as const) {
      const { schema, id } = withQuestion(type);
      const res = ops.fillFromList(schema, id, qualificationsSource(), ITEMS);
      expect(res.ok).toBe(true);
      if (res.ok) expect(validateSchemaAs(res.schema, "application")).toEqual([]);
    }
  });

  it("refuses a question that is not a choice question and an empty list", () => {
    const text = withQuestion("short_text");
    expect(ops.fillFromList(text.schema, text.id, SRC, ITEMS).ok).toBe(false);
    const { schema, id } = withQuestion();
    const empty = ops.fillFromList(schema, id, SRC, []);
    expect(empty.ok).toBe(false);
    expect(question(schema, id).optionSource).toBeUndefined();
  });

  it("Refresh keeps the ids of unchanged items, renames in place, adds and removes", () => {
    const { schema, id } = withQuestion();
    const first = ops.fillFromList(schema, id, SRC, ITEMS);
    if (!first.ok) throw new Error(first.reason);
    const before = question(first.schema, id).options ?? [];
    const changed = [
      { ...ITEMS[2]!, label: "One month" }, // moved up and renamed
      ITEMS[0]!, // unchanged
      { id: "0193a1b2-0000-7000-8000-aaaaaaaaaa09", label: "60 days" }, // new; item 2 was removed
    ];
    const second = ops.fillFromList(first.schema, id, SRC, changed);
    if (!second.ok) throw new Error(second.reason);
    expect(second).toMatchObject({ added: 1, removed: 1, renamed: 1 });
    const after = question(second.schema, id).options ?? [];
    expect(after.map((o) => o.label)).toEqual(["One month", "Immediate", "60 days"]);
    expect(after[0]?.id).toBe(before[2]?.id);
    expect(after[1]?.id).toBe(before[0]?.id);
  });

  it("Refresh of an unchanged list changes nothing", () => {
    const { schema, id } = withQuestion();
    const first = ops.fillFromList(schema, id, SRC, ITEMS);
    if (!first.ok) throw new Error(first.reason);
    const again = ops.fillFromList(first.schema, id, SRC, ITEMS);
    if (!again.ok) throw new Error(again.reason);
    expect(again).toMatchObject({ added: 0, removed: 0, renamed: 0 });
    expect(question(again.schema, id)).toEqual(question(first.schema, id));
  });
});

describe("editing by hand unlinks", () => {
  const linked = () => {
    const { schema, id } = withQuestion();
    const res = ops.fillFromList(schema, id, SRC, ITEMS);
    if (!res.ok) throw new Error(res.reason);
    return { schema: res.schema, id };
  };
  const first = (schema: FormSchema, id: string) => question(schema, id).options?.[0]?.id ?? "";

  it.each([
    ["rename", (s: FormSchema, id: string) => ops.updateOption(s, id, first(s, id), "Right away")],
    ["add", (s: FormSchema, id: string) => ops.addOption(s, id, "Extra")],
    ["remove", (s: FormSchema, id: string) => ops.removeOption(s, id, first(s, id))],
    ["reorder", (s: FormSchema, id: string) => ops.moveOption(s, id, 0, 1)],
  ])("%s drops optionSource and keeps the options", (_name, edit) => {
    const { schema, id } = linked();
    const res = edit(schema, id);
    if (!res.ok) throw new Error(res.reason);
    const q = question(res.schema, id);
    expect(q.optionSource).toBeUndefined();
    expect(q.options?.length).toBeGreaterThan(0);
  });

  it("other edits (wording, required) keep the link", () => {
    const { schema, id } = linked();
    const res = ops.updateQuestion(schema, id, { label: "How soon can you join?", required: true });
    if (!res.ok) throw new Error(res.reason);
    expect(question(res.schema, id).optionSource).toEqual(SRC);
  });

  it("Unlink keeps the options; changing to a text type drops both; a copy keeps ids and link", () => {
    const { schema, id } = linked();
    const un = ops.unlinkList(schema, id);
    if (!un.ok) throw new Error(un.reason);
    expect(question(un.schema, id).optionSource).toBeUndefined();
    expect(question(un.schema, id).options).toHaveLength(3);

    const text = ops.changeQuestionType(schema, id, "short_text");
    if (!text.ok) throw new Error(text.reason);
    expect(question(text.schema, id).optionSource).toBeUndefined();
    expect(question(text.schema, id).options).toBeUndefined();

    const checkbox = ops.changeQuestionType(schema, id, "checkboxes");
    if (!checkbox.ok) throw new Error(checkbox.reason);
    expect(question(checkbox.schema, id).optionSource).toEqual(SRC);

    const copy = ops.duplicateQuestion(schema, id);
    if (!copy.ok) throw new Error(copy.reason);
    const dup = question(copy.schema, copy.question.id);
    expect(dup.optionSource).toEqual(SRC);
    expect(dup.options?.map((o) => o.id)).toEqual(question(schema, id).options?.map((o) => o.id));
    expect(validateSchemaAs(copy.schema, "application")).toEqual([]);
  });
});

describe("degree suggestions", () => {
  it("are kept on an education question, removed when emptied or when the type changes", () => {
    const { schema, id } = withQuestion("education");
    const on = ops.updateQuestion(schema, id, { degreeSuggestions: ["B.Com", "MBA"] });
    if (!on.ok) throw new Error(on.reason);
    expect(question(on.schema, id).degreeSuggestions).toEqual(["B.Com", "MBA"]);
    expect(validateSchemaAs(on.schema, "application")).toEqual([]);
    const off = ops.updateQuestion(on.schema, id, { degreeSuggestions: [] });
    if (!off.ok) throw new Error(off.reason);
    expect("degreeSuggestions" in question(off.schema, id)).toBe(false);
    const other = ops.changeQuestionType(on.schema, id, "short_text");
    if (!other.ok) throw new Error(other.reason);
    expect(other.lost).toContain("the degree suggestions");
    expect(question(other.schema, id).degreeSuggestions).toBeUndefined();
  });

  it("are capped at 100", () => {
    const { schema, id } = withQuestion("education");
    const res = ops.updateQuestion(schema, id, {
      degreeSuggestions: Array.from({ length: 101 }, (_, i) => `D${i}`),
    });
    expect(res.ok).toBe(false);
  });
});

describe("templates and imports drop the link but keep the options (AS-279)", () => {
  const linkedSection = () => {
    const { schema, id } = withQuestion();
    const res = ops.fillFromList(schema, id, SRC, ITEMS);
    if (!res.ok) throw new Error(res.reason);
    const found = ops.findQuestion(res.schema, id);
    if (!found) throw new Error("gone");
    return { section: found.section, id };
  };

  it("a template's questions come back without optionSource, with their options", () => {
    const { section } = linkedSection();
    const template = { kind: "application", settings: { layout: "single" }, sections: [section] };
    const res = ops.replaceWithTemplate(defaultApplicationSchema("I declare."), template);
    if (!res.ok) throw new Error(res.reason);
    const loaded = ops.flatQuestions(res.schema).find((q) => q.label === "Notice period");
    expect(loaded?.options?.map((o) => o.label)).toEqual(["Immediate", "15 days", "30 days"]);
    expect(loaded?.optionSource).toBeUndefined();
  });

  it("an Excel import (appendSections) does the same", () => {
    const { section } = linkedSection();
    const res = ops.appendSections(defaultApplicationSchema("I declare."), [section]);
    if (!res.ok) throw new Error(res.reason);
    const added = ops.flatQuestions(res.schema).find((q) => q.label === "Notice period");
    expect(added?.options?.map((o) => o.label)).toEqual(["Immediate", "15 days", "30 days"]);
    expect(added?.optionSource).toBeUndefined();
    expect(validateSchemaAs(res.schema, "application")).toEqual([]);
  });
});

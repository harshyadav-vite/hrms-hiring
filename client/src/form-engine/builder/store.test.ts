import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FormSchema, Question } from "../schema";
import { defaultApplicationSchema, emptyChecklistSchema, DEFAULT_SECTION_ID } from "./defaults";
import { ID_PATTERN } from "./ids";
import { allIds, findQuestion, flatQuestions } from "./ops";
import { createBuilderStore } from "./store";

function app(onChange?: (s: FormSchema) => void) {
  return createBuilderStore({ value: defaultApplicationSchema(), kind: "application", ...(onChange ? { onChange } : {}) });
}
const state = (s: ReturnType<typeof app>) => s.getState();
function seeded() {
  const store = app();
  const s1 = state(store).addSection();
  const s2 = state(store).addSection();
  if (!s1.ok || !s2.ok) throw new Error("setup");
  const q1 = state(store).addQuestion(s1.section.id, "multiple_choice");
  const q2 = state(store).addQuestion(s1.section.id, "number");
  const q3 = state(store).addQuestion(s2.section.id, "short_text");
  if (!q1.ok || !q2.ok || !q3.ok) throw new Error("setup");
  return { store, s1: s1.section.id, s2: s2.section.id, q1: q1.question.id, q2: q2.question.id, q3: q3.question.id };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("builder store: sections", () => {
  it("adds, duplicates (new ids), moves and deletes sections", () => {
    const { store, s1, s2, q1 } = seeded();
    state(store).updateQuestion(q1, { label: "Pick" });
    state(store).addOption(q1, "A");
    const dup = state(store).duplicateSection(s1);
    expect(dup.ok).toBe(true);
    if (!dup.ok) return;
    const copy = state(store).schema.sections[2];
    expect(copy?.id).toBe(dup.section.id);
    expect(copy?.title).toBe("");
    const original = state(store).schema.sections[1];
    expect(copy?.items.map((q) => q.id)).not.toEqual(original?.items.map((q) => q.id));
    expect(copy?.items[0]?.options?.map((o) => o.id)).not.toEqual(original?.items[0]?.options?.map((o) => o.id));
    const ids = flatQuestions(state(store).schema).map((q) => q.id);
    expect(new Set(ids).size).toBe(ids.length);

    expect(state(store).moveSection(s2, 1).ok).toBe(true);
    expect(state(store).schema.sections[1]?.id).toBe(s2);
    expect(state(store).moveSection(s2, 0).ok).toBe(true); // clamps below the locked block
    expect(state(store).schema.sections[0]?.id).toBe(DEFAULT_SECTION_ID);

    const del = state(store).deleteSection(s1);
    expect(del.ok).toBe(true);
    expect(state(store).schema.sections.find((s) => s.id === s1)).toBeUndefined();
  });

  it("copies conditions and knockout values to the new option ids", () => {
    const store = app();
    const s = state(store).addSection();
    if (!s.ok) throw new Error("setup");
    const a = state(store).addQuestion(s.section.id, "multiple_choice");
    const b = state(store).addQuestion(s.section.id, "short_text");
    if (!a.ok || !b.ok) throw new Error("setup");
    const optId = findQuestion(state(store).schema, a.question.id)?.question.options?.[0]?.id ?? "";
    state(store).updateQuestion(a.question.id, { knockout: { op: "equals", value: optId, label: "Flag" } });
    state(store).updateQuestion(b.question.id, { conditions: { all: [{ questionId: a.question.id, op: "equals", value: optId }] } });
    const dup = state(store).duplicateSection(s.section.id);
    if (!dup.ok) throw new Error("dup");
    const [qa, qb] = dup.section.items as [Question, Question];
    const newOpt = qa.options?.[0]?.id;
    expect(newOpt).not.toBe(optId);
    expect(qa.knockout?.value).toBe(newOpt);
    expect(qb.conditions?.all[0]).toMatchObject({ questionId: qa.id, value: newOpt });
  });

  it("refuses to delete, move, duplicate or edit the default block", () => {
    const store = app();
    const reasons = [
      state(store).deleteSection(DEFAULT_SECTION_ID),
      state(store).moveSection(DEFAULT_SECTION_ID, 3),
      state(store).duplicateSection(DEFAULT_SECTION_ID),
      state(store).updateSection(DEFAULT_SECTION_ID, { title: "x" }),
      state(store).addQuestion(DEFAULT_SECTION_ID, "short_text"),
    ];
    for (const r of reasons) expect(r.ok).toBe(false);
    expect(state(store).schema.sections).toHaveLength(1);
    expect(state(store).notice?.text).toMatch(/default block/);
  });
});

describe("builder store: questions", () => {
  it("adds with defaults per type and ids that match the contract", () => {
    const { store, s1 } = seeded();
    const p = state(store).addQuestion(s1, "paragraph");
    const f = state(store).addQuestion(s1, "file");
    const c = state(store).addQuestion(s1, "compensation");
    if (!p.ok || !f.ok || !c.ok) throw new Error("add");
    const sch = state(store).schema;
    expect(findQuestion(sch, p.question.id)?.question.validation?.maxLength).toBe(2000);
    expect(findQuestion(sch, f.question.id)?.question.validation).toEqual({ accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 });
    expect(findQuestion(sch, c.question.id)?.question.pii).toBe("sensitive_pii");
    for (const id of allIds(sch)) expect(ID_PATTERN.test(id)).toBe(true);
    for (const s of sch.sections) for (const q of s.items) expect(q.id).not.toMatch(/[_A-Z]/);
  });

  it("duplicates with new ids for the copy and its options", () => {
    const { store, q1 } = seeded();
    state(store).updateQuestion(q1, { label: "Pick one" });
    const res = state(store).duplicateQuestion(q1);
    if (!res.ok) throw new Error("dup");
    const sch = state(store).schema;
    const orig = findQuestion(sch, q1);
    const copy = findQuestion(sch, res.question.id);
    expect(copy?.index).toBe((orig?.index ?? 0) + 1);
    expect(copy?.question.label).toBe("Pick one (copy)");
    expect(copy?.question.options?.[0]?.id).not.toBe(orig?.question.options?.[0]?.id);
    expect(state(store).selection).toEqual({ type: "question", id: res.question.id });
  });

  it("moves within a section and across sections, and updates fields", () => {
    const { store, s1, s2, q1, q2, q3 } = seeded();
    expect(state(store).moveQuestion(q1, s1, 1).ok).toBe(true);
    expect(findQuestion(state(store).schema, q1)?.index).toBe(1);
    expect(state(store).moveQuestion(q3, s1, 0).ok).toBe(true);
    const sec = state(store).schema.sections.find((s) => s.id === s1);
    expect(sec?.items.map((q) => q.id)).toEqual([q3, q2, q1]);
    expect(state(store).schema.sections.find((s) => s.id === s2)?.items).toHaveLength(0);
    state(store).updateQuestion(q2, { label: "Years", required: true, help: "Whole years" });
    expect(findQuestion(state(store).schema, q2)?.question).toMatchObject({ label: "Years", required: true, help: "Whole years" });
  });

  it("deletes and restores a question where it was", () => {
    const { store, s1, q1, q2 } = seeded();
    const del = state(store).deleteQuestion(q1);
    if (!del.ok) throw new Error("del");
    expect(findQuestion(state(store).schema, q1)).toBeNull();
    expect(state(store).selection).toEqual({ type: "question", id: q2 });
    expect(state(store).restoreDeleted(del.deleted).ok).toBe(true);
    const sec = state(store).schema.sections.find((s) => s.id === s1);
    expect(sec?.items[0]?.id).toBe(q1);
  });

  it("refuses locked-block changes: delete, move out, retype, edits (declaration label allowed)", () => {
    const { store, s1 } = seeded();
    const sys = ["qfullname", "qemail", "qphone", "qresume", "qdeclaration"];
    for (const id of sys) {
      expect(state(store).deleteQuestion(id).ok).toBe(false);
      expect(state(store).moveQuestion(id, s1, 0).ok).toBe(false);
      expect(state(store).changeQuestionType(id, "paragraph").ok).toBe(false);
      expect(state(store).duplicateQuestion(id).ok).toBe(false);
      expect(state(store).updateQuestion(id, { required: false }).ok).toBe(false);
    }
    expect(state(store).moveQuestion(flatQuestions(state(store).schema).at(-1)?.id ?? "", DEFAULT_SECTION_ID, 0).ok).toBe(false);
    expect(state(store).updateQuestion("qdeclaration", { label: "I confirm everything is true." }).ok).toBe(true);
    expect(findQuestion(state(store).schema, "qdeclaration")?.question.label).toBe("I confirm everything is true.");
    expect(state(store).updateQuestion("qdeclaration", { required: false }).ok).toBe(false);
    expect(findQuestion(state(store).schema, "qfullname")).not.toBeNull();
  });

  it("changes type keeping compatible fields", () => {
    const { store, q2 } = seeded();
    state(store).updateQuestion(q2, { label: "Years", validation: { min: 0, max: 40, decimals: 1 } });
    const res = state(store).changeQuestionType(q2, "short_text");
    expect(res.ok && res.lost).toEqual(['validation "min"', 'validation "max"', 'validation "decimals"']);
    expect(findQuestion(state(store).schema, q2)?.question.validation).toEqual({ maxLength: 500 }); // the short answer default (AS-104)
    expect(findQuestion(state(store).schema, q2)?.question.label).toBe("Years");
  });

  it("edits options", () => {
    const { store, q1 } = seeded();
    const added = state(store).addOption(q1, "B");
    if (!added.ok) throw new Error("opt");
    const opts = () => findQuestion(state(store).schema, q1)?.question.options ?? [];
    expect(opts()).toHaveLength(2);
    state(store).updateOption(q1, added.option.id, "Bee");
    expect(opts()[1]?.label).toBe("Bee");
    state(store).moveOption(q1, 1, 0);
    expect(opts()[0]?.id).toBe(added.option.id);
    state(store).removeOption(q1, added.option.id);
    expect(opts()).toHaveLength(1);
  });
});

describe("builder store: checklist, append, replace", () => {
  it("has no default block in checklist mode and refuses application-only types", () => {
    const store = createBuilderStore({ value: emptyChecklistSchema(), kind: "checklist" });
    expect(state(store).schema.sections).toHaveLength(0);
    const s = state(store).addSection();
    if (!s.ok) throw new Error("s");
    expect(state(store).addQuestion(s.section.id, "paragraph").ok).toBe(false);
    expect(state(store).addQuestion(s.section.id, "file").ok).toBe(true);
  });

  it("adds the default block when an application value lacks it", () => {
    const onChange = vi.fn();
    const store = createBuilderStore({
      value: { schemaVersion: 1, kind: "application", settings: { layout: "single" }, sections: [] },
      kind: "application",
      onChange,
    });
    expect(state(store).schema.sections[0]?.id).toBe(DEFAULT_SECTION_ID);
    vi.advanceTimersByTime(300);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("appends imported sections with safe ids and skips disallowed types", () => {
    const store = createBuilderStore({ value: emptyChecklistSchema(), kind: "checklist" });
    const res = state(store).appendSections([
      {
        id: "bad_id",
        title: "Imported",
        items: [
          { id: "q_one", type: "file", label: "PAN", required: true, pii: "none" },
          { id: "q_two", type: "paragraph", label: "Nope", required: false, pii: "none" },
        ],
      },
    ]);
    expect(res.ok && res.added).toBe(1);
    expect(res.ok && res.skipped).toBe(1);
    for (const id of allIds(state(store).schema)) expect(ID_PATTERN.test(id)).toBe(true);
  });

  it("replaces the content (template load)", () => {
    const { store } = seeded();
    const tpl = defaultApplicationSchema("Different declaration");
    state(store).replaceSchema(tpl);
    expect(state(store).schema.sections).toHaveLength(1);
    expect(state(store).undo()).toBe(true);
    expect(state(store).schema.sections.length).toBeGreaterThan(1);
  });
});

describe("builder store: onChange and history", () => {
  it("debounces onChange by 300 ms and emits the latest schema once", () => {
    const onChange = vi.fn();
    const store = app(onChange);
    const s = state(store).addSection();
    if (!s.ok) throw new Error("s");
    vi.advanceTimersByTime(200);
    state(store).updateSection(s.section.id, { title: "Education" });
    vi.advanceTimersByTime(299);
    expect(onChange).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange.mock.calls[0]?.[0].sections[1].title).toBe("Education");
  });

  it("flush emits immediately and dispose emits what is pending", () => {
    const onChange = vi.fn();
    const store = app(onChange);
    state(store).addSection();
    state(store).flush();
    expect(onChange).toHaveBeenCalledTimes(1);
    state(store).addSection();
    state(store).dispose();
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it("does not emit for refused actions or for load()", () => {
    const onChange = vi.fn();
    const store = app(onChange);
    state(store).deleteSection(DEFAULT_SECTION_ID);
    state(store).load(defaultApplicationSchema("Other"));
    vi.advanceTimersByTime(1000);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("undoes and redoes; typing in one field is one undo step", () => {
    const { store, q2 } = seeded();
    vi.advanceTimersByTime(1000);
    for (const label of ["Y", "Ye", "Yea", "Year", "Years"]) state(store).updateQuestion(q2, { label });
    expect(findQuestion(state(store).schema, q2)?.question.label).toBe("Years");
    state(store).undo();
    expect(findQuestion(state(store).schema, q2)?.question.label).toBe("");
    state(store).redo();
    expect(findQuestion(state(store).schema, q2)?.question.label).toBe("Years");
  });
});

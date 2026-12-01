import { describe, expect, it } from "vitest";
import type { FormSchema, Section } from "../schema";
import { checkSchema } from "./check";
import { structuralErrors } from "./contract";
import { defaultApplicationSchema, emptyChecklistSchema } from "./defaults";
import { ID_PATTERN } from "./ids";
import { allIds, appendSections, findQuestion, flatQuestions, replaceWithTemplate } from "./ops";
import { LIMITS } from "./rules";
import { sanitizeSections, sanitizeValidation } from "./sanitize";

const app = () => defaultApplicationSchema();

/** Two questions that reuse the same option ids and a condition/knockout pointing at them. */
function clashing(): unknown[] {
  return [
    {
      id: "sbad",
      title: "Imported",
      items: [
        {
          id: "q_pick",
          type: "multiple_choice",
          label: "Pick",
          required: false,
          pii: "none",
          options: [
            { id: "o_same", label: "A" },
            { id: "o_other", label: "B" },
          ],
          knockout: { op: "equals", value: "o_other", label: "Chose B" },
        },
        {
          id: "q_pick2",
          type: "dropdown",
          label: "Pick again",
          required: false,
          pii: "none",
          options: [
            { id: "o_same", label: "X" },
            { id: "o_y", label: "Y" },
          ],
          conditions: { all: [{ questionId: "q_pick", op: "in", value: ["o_same", "o_other"] }, { questionId: "q_pick", op: "equals", value: "o_same" }] },
        },
      ],
    },
  ];
}

describe("sanitizeSections", () => {
  it("re-ids questions and options and re-points condition and knockout values", () => {
    const taken = new Set<string>(["qfullname"]);
    const { sections } = sanitizeSections(clashing(), "application", taken);
    const [a, b] = sections[0]!.items;
    expect(a!.id).toMatch(ID_PATTERN);
    expect(b!.id).toMatch(ID_PATTERN);
    const aOpts = a!.options!.map((o) => o.id);
    const bOpts = b!.options!.map((o) => o.id);
    expect(new Set([...aOpts, ...bOpts]).size).toBe(4); // no clash between the two questions
    expect(a!.knockout?.value).toBe(aOpts[1]);
    expect(b!.conditions!.all[0]).toMatchObject({ questionId: a!.id, value: [aOpts[0], aOpts[1]] });
    expect(b!.conditions!.all[1]).toMatchObject({ questionId: a!.id, value: aOpts[0] });
  });

  it("keeps valid unique ids and leaves references to existing questions alone", () => {
    const input = [
      {
        id: "sgood01",
        title: "T",
        items: [{ id: "qgood01", type: "short_text", label: "L", required: true, pii: "none", conditions: { all: [{ questionId: "qemail", op: "is_answered" }] } }],
      },
    ];
    const { sections } = sanitizeSections(input, "application", new Set(["qemail"]));
    expect(sections[0]!.id).toBe("sgood01");
    expect(sections[0]!.items[0]!.id).toBe("qgood01");
    expect(sections[0]!.items[0]!.conditions!.all[0]!.questionId).toBe("qemail");
  });

  it("strips logic and application-only types in checklist mode", () => {
    const { sections, skipped } = sanitizeSections(
      [
        {
          id: "s1",
          title: "Docs",
          conditions: { all: [{ questionId: "qa", op: "is_answered" }] },
          items: [
            { id: "qfile01", type: "file", label: "PAN", required: true, pii: "none", knockout: { op: "is_answered", label: "x" }, conditions: { all: [{ questionId: "qa", op: "is_answered" }] } },
            { id: "qpara01", type: "paragraph", label: "No", required: false, pii: "none" },
            { id: "qcomp01", type: "compensation", label: "No", required: false, pii: "none" },
          ],
        },
      ],
      "checklist",
      new Set(),
    );
    expect(skipped).toBe(2);
    expect(sections[0]!.conditions).toBeUndefined();
    expect(sections[0]!.items).toHaveLength(1);
    expect(sections[0]!.items[0]!.knockout).toBeUndefined();
    expect(sections[0]!.items[0]!.conditions).toBeUndefined();
  });

  it("clamps validation to the plan's limits and known values", () => {
    expect(sanitizeValidation("file", { accept: ["pdf", "exe", "xlsx"], maxSizeMb: 99, maxFiles: 99 })).toEqual({ accept: ["pdf", "xlsx"], maxSizeMb: 10, maxFiles: 10 });
    expect(sanitizeValidation("file", { accept: [], maxSizeMb: 0 })).toEqual({ accept: ["pdf"], maxSizeMb: 1, maxFiles: 1 });
    expect(sanitizeValidation("file", undefined)).toEqual({ accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 });
    expect(sanitizeValidation("paragraph", { maxLength: 1e9 })).toEqual({ maxLength: LIMITS.textMaxLength });
    expect(sanitizeValidation("paragraph", {})).toEqual({ maxLength: 2000 });
    expect(sanitizeValidation("linear_scale", { scaleMax: 7, minLabel: "lo" })).toEqual({ scaleMax: 5, minLabel: "lo" });
    // a bad pattern is dropped; a short answer always carries the engine's default length (500, AS-104)
    expect(sanitizeValidation("short_text", { pattern: "[", maxLength: "x", format: "sql" })).toEqual({ maxLength: 500 });
    expect(sanitizeValidation("short_text", { pattern: "(a+)+", patternMessage: "no" })).toEqual({ maxLength: 500 }); // nested quantifier
    expect(sanitizeValidation("short_text", { pattern: "a".repeat(201) })).toEqual({ maxLength: 500 }); // over 200 characters
    expect(sanitizeValidation("short_text", { pattern: "^[A-Z]{5}[0-9]{4}[A-Z]$", patternMessage: "PAN" })).toEqual({
      maxLength: 500,
      pattern: "^[A-Z]{5}[0-9]{4}[A-Z]$",
      patternMessage: "PAN",
    });
    expect(sanitizeValidation("number", { min: 1e30, decimals: 99, maxLength: 5 })).toEqual({ min: LIMITS.numberAbs, decimals: 6 });
    expect(sanitizeValidation("date", { minDate: "01-01-2020", maxDate: "2020-01-01" })).toEqual({ maxDate: "2020-01-01" });
    expect(sanitizeValidation("yes_no", { mustBeTrue: true, min: 1 })).toBeUndefined(); // only keys the type owns
  });

  it("bounds sizes and string lengths", () => {
    const many = Array.from({ length: 80 }, (_, i) => ({
      id: `s${i}`,
      title: "t".repeat(500),
      items: Array.from({ length: 150 }, (_, j) => ({ id: `q${i}x${j}`, type: "short_text", label: "l".repeat(900), required: false, pii: "none" })),
    }));
    const { sections, trimmed } = sanitizeSections(many, "application", new Set());
    expect(sections).toHaveLength(LIMITS.sections);
    expect(sections.reduce((n, s) => n + s.items.length, 0)).toBe(LIMITS.questionsTotal);
    expect(sections[0]!.title).toHaveLength(LIMITS.label);
    expect(sections[0]!.items[0]!.label).toHaveLength(LIMITS.label);
    expect(trimmed).toBeGreaterThan(0);
    const limited = sanitizeSections(many, "application", new Set(), 7);
    expect(limited.sections.reduce((n, s) => n + s.items.length, 0)).toBe(7);
  });

  it("survives garbage without throwing", () => {
    for (const junk of [null, undefined, 5, "x", {}, [null, 3, "s", { items: "no" }, { items: [null, 1, { type: 4 }] }]]) {
      expect(() => sanitizeSections(junk, "application", new Set())).not.toThrow();
    }
    const { sections } = sanitizeSections([{ id: "s1", title: 5, items: [{ type: "short_text", label: {}, options: "x", validation: "y", conditions: [1], knockout: 7 }] }], "application", new Set());
    expect(sections[0]!.items[0]).toMatchObject({ type: "short_text", label: "", required: false });
  });

  it("never keeps an `sdefault` section from outside", () => {
    const { sections } = sanitizeSections([{ id: "sdefault", title: "Sneaky", items: [] }], "checklist", new Set());
    expect(sections[0]!.id).not.toBe("sdefault");
  });
});

describe("appendSections", () => {
  it("only adds what fits in the form-wide question limit", () => {
    let schema: FormSchema = emptyChecklistSchema();
    const batch = (n: number): Section[] => [
      { id: "sbatch1", title: "B", items: Array.from({ length: n }, (_, i) => ({ id: `qbatch${i}x`, type: "file" as const, label: `L${i}`, required: false, pii: "none" as const })) },
    ];
    for (let i = 0; i < 4; i++) {
      const res = appendSections(schema, [{ ...batch(100)[0]!, id: `sbatch${i}` }]);
      if (!res.ok) throw new Error("refused");
      schema = res.schema;
    }
    expect(flatQuestions(schema).length).toBeLessThanOrEqual(LIMITS.questionsTotal);
    expect(flatQuestions(schema)).toHaveLength(LIMITS.questionsTotal);
    for (const id of allIds(schema)) expect(id).toMatch(ID_PATTERN);
  });
});

describe("replaceWithTemplate", () => {
  const template = (): unknown => {
    const t = defaultApplicationSchema("Template wording");
    const first = t.sections[0]!;
    first.items = [
      { ...first.items[0]!, label: "Hacked name", pii: "none" },
      first.items[1]!,
      { ...first.items[3]!, validation: { accept: ["xlsx"], maxSizeMb: 10, maxFiles: 1 } },
      first.items[4]!,
      { id: "qsneak01", type: "short_text", label: "Smuggled into the default block", required: false, pii: "none" },
    ];
    return {
      ...t,
      settings: { layout: "stepper" },
      sections: [
        first,
        {
          id: "stpl0001",
          title: "From template",
          items: [
            { id: "qtpl0001", type: "yes_no", label: "Has email?", required: false, pii: "none", conditions: { all: [{ questionId: "qemail", op: "is_answered" }] } },
            { id: "qtpl0002", type: "file", label: "Doc", required: false, pii: "none", validation: { accept: ["pdf", "bat"], maxSizeMb: 500, maxFiles: 80 } },
          ],
        },
      ],
    };
  };

  it("keeps the current default block exactly, taking only the declaration wording", () => {
    const current = app();
    const res = replaceWithTemplate(current, template());
    if (!res.ok) throw new Error(res.reason);
    const first = res.schema.sections[0]!;
    expect(first.id).toBe("sdefault");
    expect(first.items.map((q) => q.id)).toEqual(["qfullname", "qemail", "qphone", "qresume", "qdeclaration"]);
    expect(first.items[0]!.label).toBe("Full name");
    expect(first.items[3]!.validation).toEqual({ accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 });
    expect(first.items[4]!.label).toBe("Template wording");
    expect({ ...first, items: first.items.map((q) => (q.system === "declaration" ? { ...q, label: "" } : q)) }).toEqual({
      ...current.sections[0]!,
      items: current.sections[0]!.items.map((q) => (q.system === "declaration" ? { ...q, label: "" } : q)),
    });
    expect(res.schema.settings.layout).toBe("stepper");
  });

  it("rebuilds the rest: clamped validation, references to default questions kept, contract-valid", () => {
    const res = replaceWithTemplate(app(), template());
    if (!res.ok) throw new Error(res.reason);
    const doc = flatQuestions(res.schema).find((q) => q.label === "Doc")!;
    expect(doc.validation).toEqual({ accept: ["pdf"], maxSizeMb: 10, maxFiles: 10 });
    expect(res.trimmed).toBeGreaterThan(0);
    const cond = flatQuestions(res.schema).find((q) => q.label === "Has email?")!;
    expect(cond.conditions!.all[0]!.questionId).toBe("qemail");
    expect(structuralErrors(res.schema)).toEqual([]);
    expect(checkSchema(res.schema).errors).toBe(0);
    expect(findQuestion(res.schema, "qsneak01")).toBeNull();
  });

  it("refuses a template of the other kind and tolerates garbage", () => {
    expect(replaceWithTemplate(app(), emptyChecklistSchema()).ok).toBe(false);
    expect(replaceWithTemplate(app(), null).ok).toBe(false);
    const res = replaceWithTemplate(emptyChecklistSchema(), { kind: "checklist", settings: "x", sections: "nope" });
    expect(res.ok && res.schema.sections).toEqual([]);
  });

  it("template sections never carry logic into a checklist", () => {
    const tpl = {
      kind: "checklist",
      schemaVersion: 1,
      settings: { layout: "single" },
      sections: [
        { id: "s0001a", title: "Docs", items: [{ id: "qdoc001", type: "file", label: "PAN", required: true, pii: "none", knockout: { op: "is_answered", label: "x" } }] },
      ],
    };
    const res = replaceWithTemplate(emptyChecklistSchema(), tpl);
    if (!res.ok) throw new Error(res.reason);
    expect(res.schema.sections[0]!.items[0]!.knockout).toBeUndefined();
    expect(structuralErrors(res.schema)).toEqual([]);
  });
});

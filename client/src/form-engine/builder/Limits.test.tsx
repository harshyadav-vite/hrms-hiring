// Round 2: the builder uses the engine's own limits, pattern checker and validateSchema (U07).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  CHECKLIST_TYPES as ENGINE_CHECKLIST_TYPES,
  FILE_KINDS as ENGINE_FILE_KINDS,
  FILE_MAX_FILES_LIMIT,
  FILE_MAX_MB_LIMIT,
  MAX_CONDITIONS,
  MAX_HELP,
  MAX_IN_VALUES,
  MAX_LABEL,
  MAX_OPTIONS,
  MAX_QUESTIONS,
  MAX_SECTIONS,
  PARAGRAPH_MAX,
  QUESTION_TYPES,
  SHORT_TEXT_MAX,
  TEXT_HARD_MAX,
} from "../engine/constants";
import { PATTERN_MAX } from "../engine/pattern";
import { validateSchema } from "../engine/validateSchema";
import type { FormSchema, Question, QuestionType, Section } from "../schema";
import { checkSchemaFull, FORM_KEY, patternError } from "./check";
import { structuralErrors } from "./contract";
import { defaultApplicationSchema } from "./defaults";
import { ID_PATTERN } from "./ids";
import { addOption, addQuestion, addSection, appendSections, duplicateQuestion, duplicateSection, updateQuestion, updateSection } from "./ops";
import { APPLICATION_TYPES, CHECKLIST_TYPES, FILE_KINDS, LIMITS, MAX_FILE_MB, defaultValidation } from "./rules";
import { repairWithEngine, sanitizeSections } from "./sanitize";
import { emitted, mountBuilder } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

const q = (id: string, label: string, type: QuestionType = "short_text", extra: Partial<Question> = {}): Question => ({ id, type, label, required: false, pii: "none", ...extra });
const unwrap = <T extends { ok: boolean }>(r: T): Extract<T, { ok: true }> => {
  if (!r.ok) throw new Error((r as { reason?: string }).reason ?? "refused");
  return r as Extract<T, { ok: true }>;
};
const qid = (i: number) => `qbig${String(i).padStart(4, "0")}`;
function withQuestions(n: number, sectionId = "sbig0001"): FormSchema {
  const b = defaultApplicationSchema();
  return { ...b, sections: [...b.sections, { id: sectionId, title: "Big", items: Array.from({ length: n }, (_, i) => q(qid(i), `Question ${i}`)) }] };
}
function manySections(n: number): FormSchema {
  const b = defaultApplicationSchema();
  return { ...b, sections: [...b.sections, ...Array.from({ length: n }, (_, i): Section => ({ id: `ssec${String(i).padStart(4, "0")}`, title: `S${i}`, items: [] }))] };
}

describe("the builder's numbers are the engine's", () => {
  it("LIMITS and the type, file and id rules come from the engine", () => {
    expect(LIMITS).toMatchObject({
      sections: MAX_SECTIONS,
      questionsTotal: MAX_QUESTIONS,
      options: MAX_OPTIONS,
      conditions: MAX_CONDITIONS,
      inValues: MAX_IN_VALUES,
      label: MAX_LABEL,
      help: MAX_HELP,
      textValue: SHORT_TEXT_MAX,
      textMaxLength: TEXT_HARD_MAX,
      maxFiles: FILE_MAX_FILES_LIMIT,
    });
    expect(MAX_FILE_MB).toBe(FILE_MAX_MB_LIMIT);
    expect(APPLICATION_TYPES).toEqual([...QUESTION_TYPES]);
    expect(CHECKLIST_TYPES).toEqual([...ENGINE_CHECKLIST_TYPES]);
    expect([...FILE_KINDS]).toEqual([...ENGINE_FILE_KINDS]);
    expect(defaultValidation("short_text")).toEqual({ maxLength: SHORT_TEXT_MAX });
    expect(defaultValidation("paragraph")).toEqual({ maxLength: PARAGRAPH_MAX });
  });

  it("ID_PATTERN agrees with the engine's id rule at every edge", () => {
    const ids = ["qabcde", "qabcd", `q${"a".repeat(23)}`, `q${"a".repeat(24)}`, "qABCDEF", "q_abcde", "sabcdef", "q-abcde", "q12345", "qabc de"];
    for (const id of ids) {
      const b = defaultApplicationSchema();
      const schema: FormSchema = { ...b, sections: [...b.sections, { id: "sprobe01", title: "P", items: [q(id, "L")] }] };
      const engineSaysBad = validateSchema(schema).some((e) => e.code === "bad_id" && e.path.endsWith(".id") && e.path.includes("items[0]"));
      const mine = ID_PATTERN.test(id) && id.startsWith("q");
      expect({ id, mine }).toEqual({ id, mine: !engineSaysBad });
    }
  });
});

describe("text length limits on the fields", () => {
  const field = (name: RegExp | string) => screen.getByRole("textbox", { name }) as HTMLInputElement;

  it("question wording, help, section title and description, option text, knockout label", async () => {
    const b = defaultApplicationSchema();
    const initial: FormSchema = {
      ...b,
      sections: [
        ...b.sections,
        {
          id: "sone0001",
          title: "One",
          items: [
            q("qchoice1", "Choice", "multiple_choice", { options: [{ id: "oaaaaaa1", label: "A" }], knockout: { op: "equals", value: "oaaaaaa1", label: "Flag" } }),
          ],
        },
      ],
    };
    const h = mountBuilder({ initial });
    expect(field(/Section title/).maxLength).toBe(MAX_LABEL);
    expect(field("Description").maxLength).toBe(MAX_HELP);
    await h.user.click(screen.getByRole("button", { name: /Edit question: Choice/ }));
    expect(field(/^Question/).maxLength).toBe(MAX_LABEL);
    expect(field("Help text").maxLength).toBe(MAX_HELP);
    expect(field("Option 1").maxLength).toBe(MAX_LABEL);
    expect(field(/^Flag label/).maxLength).toBe(MAX_LABEL);
  });

  it("pattern message, scale labels, domain hint and condition text values", async () => {
    const b = defaultApplicationSchema();
    const initial: FormSchema = {
      ...b,
      sections: [
        ...b.sections,
        {
          id: "sone0001",
          title: "One",
          items: [
            q("qtext001", "Text", "short_text", { validation: { pattern: "^a$" } }),
            q("qscale01", "Scale", "linear_scale", { validation: { scaleMax: 5 } }),
            q("qlink001", "Link", "link"),
            q("qdepend1", "Depends", "short_text", { conditions: { all: [{ questionId: "qtext001", op: "contains", value: "x" }] } }),
          ],
        },
      ],
    };
    const h = mountBuilder({ initial });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Text/ }));
    expect(field(/Message when the pattern/).maxLength).toBe(MAX_LABEL);
    expect(field(/Pattern \(regular expression\)/).maxLength).toBe(PATTERN_MAX);
    await h.user.click(screen.getByRole("button", { name: /Edit question: Scale/ }));
    expect(field("Label for 1").maxLength).toBe(MAX_LABEL);
    expect(field("Label for the top value").maxLength).toBe(MAX_LABEL);
    await h.user.click(screen.getByRole("button", { name: /Edit question: Link/ }));
    expect(field("Domain hint").maxLength).toBe(MAX_LABEL);
    await h.user.click(screen.getByRole("button", { name: /Edit question: Depends/ }));
    expect(field("Condition 1 value").maxLength).toBe(SHORT_TEXT_MAX);
  });

  it("number inputs stop at the engine's caps", async () => {
    const h = mountBuilder();
    await h.user.click(screen.getByRole("button", { name: /Add section/ }));
    const section = (await screen.findByRole("textbox", { name: /Section title/ })).closest("section")!;
    await h.user.click(within(section).getByRole("button", { name: "Add question" }));
    await h.user.selectOptions(await screen.findByRole("combobox", { name: "Type" }), "Paragraph");
    const max = screen.getByRole("spinbutton", { name: "Maximum length" });
    expect(max).toHaveAttribute("max", String(TEXT_HARD_MAX));
    await h.user.clear(max);
    await h.user.type(max, "99999");
    expect(max).toHaveValue(TEXT_HARD_MAX);
  });
});

describe("AS-104 defaults", () => {
  it("a new short answer starts at 500 and a new paragraph at 2000; changing between them follows the default", async () => {
    const h = mountBuilder();
    await h.user.click(screen.getByRole("button", { name: /Add section/ }));
    const section = (await screen.findByRole("textbox", { name: /Section title/ })).closest("section")!;
    await h.user.click(within(section).getByRole("button", { name: "Add question" }));
    await screen.findByRole("combobox", { name: "Type" });
    expect(screen.getByRole("spinbutton", { name: "Maximum length" })).toHaveValue(SHORT_TEXT_MAX);
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "Paragraph");
    expect(screen.queryByRole("alertdialog")).toBeNull(); // an untouched default is not "data lost"
    expect(screen.getByRole("spinbutton", { name: "Maximum length" })).toHaveValue(PARAGRAPH_MAX);
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "Short answer");
    expect(screen.getByRole("spinbutton", { name: "Maximum length" })).toHaveValue(SHORT_TEXT_MAX);
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "Number");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});

describe("count limits in the store ops", () => {
  it("sections", () => {
    const full = manySections(MAX_SECTIONS - 1);
    expect(full.sections).toHaveLength(MAX_SECTIONS);
    for (const res of [addSection(full), duplicateSection(full, "ssec0000")]) {
      expect(res.ok).toBe(false);
      expect(!res.ok && res.reason).toMatch(new RegExp(`at most ${MAX_SECTIONS} sections`));
    }
    expect(addSection(manySections(MAX_SECTIONS - 2)).ok).toBe(true);
  });

  it("questions: add, duplicate a question, duplicate a section", () => {
    const full = withQuestions(MAX_QUESTIONS - 5); // plus the 5 default questions = the cap
    for (const res of [addQuestion(full, "sbig0001"), duplicateQuestion(full, qid(0)), duplicateSection(full, "sbig0001")]) {
      expect(res.ok).toBe(false);
      expect(!res.ok && res.reason).toMatch(new RegExp(`at most ${MAX_QUESTIONS} questions`));
    }
    const almost = withQuestions(MAX_QUESTIONS - 6);
    expect(addQuestion(almost, "sbig0001").ok).toBe(true);
    // a section whose copy would not fit is refused even though one more question would
    const two = withQuestions(MAX_QUESTIONS - 6 - 2);
    const dup = duplicateSection({ ...two, sections: [...two.sections, { id: "ssmall01", title: "Small", items: [q("qsmall01", "a"), q("qsmall02", "b"), q("qsmall03", "c")] }] }, "ssmall01");
    expect(dup.ok).toBe(false);
  });

  it("options, conditions per group and `in` values", () => {
    const b = defaultApplicationSchema();
    const options = Array.from({ length: MAX_OPTIONS }, (_, i) => ({ id: `oopt${String(i).padStart(4, "0")}`, label: `O${i}` }));
    const schema: FormSchema = { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qchoice1", "C", "checkboxes", { options }), q("qdepend1", "D")] }] };
    const opt = addOption(schema, "qchoice1");
    expect(!opt.ok && opt.reason).toMatch(new RegExp(`at most ${MAX_OPTIONS} options`));
    const tooMany = { all: Array.from({ length: MAX_CONDITIONS + 1 }, () => ({ questionId: "qchoice1", op: "is_answered" as const })) };
    const cond = updateQuestion(schema, "qdepend1", { conditions: tooMany });
    expect(!cond.ok && cond.reason).toMatch(new RegExp(`at most ${MAX_CONDITIONS} conditions`));
    expect(updateSection(schema, "sone0001", { conditions: tooMany }).ok).toBe(false);
    const inList = Array.from({ length: MAX_IN_VALUES + 1 }, (_, i) => `v${i}`);
    const inRes = updateQuestion(schema, "qdepend1", { conditions: { all: [{ questionId: "qchoice1", op: "in", value: inList }] } });
    expect(!inRes.ok && inRes.reason).toMatch(new RegExp(`at most ${MAX_IN_VALUES} values`));
    const ko = updateQuestion(schema, "qchoice1", { knockout: { op: "in", value: inList, label: "x" } });
    expect(ko.ok).toBe(false);
    const fine = Array.from({ length: MAX_CONDITIONS }, () => ({ questionId: "qchoice1", op: "is_answered" as const }));
    expect(updateQuestion(schema, "qdepend1", { conditions: { all: fine } }).ok).toBe(true);
  });

  it("import and template take what fits and say what they left out", () => {
    const b = defaultApplicationSchema();
    const near: FormSchema = { ...b, sections: [...b.sections, { id: "sbig0001", title: "Big", items: Array.from({ length: MAX_QUESTIONS - 5 - 3 }, (_, i) => q(qid(i), `Q${i}`)) }] };
    const incoming: Section[] = [{ id: "simp0001", title: "Imported", items: Array.from({ length: 10 }, (_, i) => q(`qimp${String(i).padStart(4, "0")}`, `I${i}`)) }];
    const res = unwrap(appendSections(near, incoming));
    expect(res.added).toBe(3);
    expect(res.limited).toBe(7);
    expect(res.schema.sections.reduce((n, s) => n + s.items.length, 0)).toBe(MAX_QUESTIONS);
    // sections past the cap are counted too
    const full = manySections(MAX_SECTIONS - 1);
    const more = unwrap(appendSections(full, [{ id: "sx000001", title: "X", items: [q("qx000001", "a"), q("qx000002", "b")] }]));
    expect(more.added).toBe(0);
    expect(more.limited).toBe(2);
    expect(more.schema.sections).toHaveLength(MAX_SECTIONS);
  });
});

describe("count limits in the screen", () => {
  it("Add question, Duplicate question and Add section are disabled with a reason", async () => {
    const h = mountBuilder({ initial: withQuestions(MAX_QUESTIONS - 5) });
    const add = screen.getByRole("button", { name: "Add question" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription(new RegExp(`at most ${MAX_QUESTIONS} questions`));
    expect(screen.getByRole("button", { name: "Duplicate section 2" })).toBeDisabled();
    await h.user.click(screen.getByRole("button", { name: /Edit question: Question 0/ }));
    const dup = screen.getByRole("button", { name: "Duplicate question" });
    expect(dup).toBeDisabled();
    expect(dup).toHaveAccessibleDescription(new RegExp(`at most ${MAX_QUESTIONS} questions`));
  });

  it("Add section is disabled at the section cap", () => {
    mountBuilder({ initial: manySections(MAX_SECTIONS - 1) });
    const add = screen.getByRole("button", { name: "Add section" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription(new RegExp(`at most ${MAX_SECTIONS} sections`));
  });

  it("Add option and Add condition are disabled at their caps", async () => {
    const b = defaultApplicationSchema();
    const options = Array.from({ length: MAX_OPTIONS }, (_, i) => ({ id: `oopt${String(i).padStart(4, "0")}`, label: `O${i}` }));
    const conditions = { all: Array.from({ length: MAX_CONDITIONS }, () => ({ questionId: "qemail", op: "is_answered" as const })) };
    const initial: FormSchema = { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qchoice1", "C", "checkboxes", { options }), q("qdepend1", "D", "short_text", { conditions })] }] };
    const h = mountBuilder({ initial });
    await h.user.click(screen.getByRole("button", { name: /Edit question: C/ }));
    expect(screen.getByRole("button", { name: "Add option" })).toBeDisabled();
    expect(screen.getByText(new RegExp(`at most ${MAX_OPTIONS} options`))).toBeInTheDocument();
    await h.user.click(screen.getByRole("button", { name: /Edit question: D/ }));
    const editor = screen.getByRole("combobox", { name: "Type" }).closest("li")!;
    expect(within(editor).getByRole("button", { name: "Add another condition" })).toBeDisabled();
    expect(within(editor).getByText(new RegExp(`at most ${MAX_CONDITIONS} conditions`))).toBeInTheDocument();
  });

  it("the import dialog reports what was not added", async () => {
    const near: FormSchema = withQuestions(MAX_QUESTIONS - 5 - 2);
    const importQuestions = vi.fn().mockResolvedValue([{ id: "simp0001", title: "Imported", items: Array.from({ length: 6 }, (_, i) => q(`qimp${i}aaa`, `I${i}`)) }]);
    const h = mountBuilder({ initial: near, importQuestions });
    await h.user.click(screen.getByRole("button", { name: "Import from Excel" }));
    await userEvent.upload(await screen.findByLabelText("Excel file"), new File(["x"], "q.xlsx"));
    await h.user.click(screen.getByRole("button", { name: "Import" }));
    expect((await screen.findAllByText(new RegExp(`Added 2 questions.*4 not added because the form is full`))).length).toBeGreaterThan(0);
  });
});

describe("the engine's pattern checker", () => {
  it("accepts the shared dialect and refuses what it refuses, with its message", () => {
    expect(patternError("^[A-Z]{5}[0-9]{4}[A-Z]$")).toBeNull();
    expect(patternError("(a+)+")).toMatch(/not allowed/);
    expect(patternError("a".repeat(PATTERN_MAX + 1))).toMatch(/not allowed/);
    expect(patternError("(?<=a)b")).toMatch(/not allowed/); // lookbehind is outside the dialect
    expect(patternError("a*b*c*")).toMatch(/not allowed/); // more than 2 flexible quantifiers
  });

  it("the field stops at 200 characters and shows the engine's message", async () => {
    const b = defaultApplicationSchema();
    const initial: FormSchema = { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qtext001", "Text", "short_text", { validation: { pattern: "(a+)+" } })] }] };
    const h = mountBuilder({ initial });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Text/ }));
    const field = screen.getByRole("textbox", { name: /Pattern \(regular expression\)/ });
    expect(field).toHaveAttribute("maxlength", String(PATTERN_MAX));
    expect(screen.getAllByText("The pattern is not allowed.").length).toBeGreaterThan(0);
    expect(screen.getByText(/1 problem to fix/)).toBeInTheDocument();
    await h.user.clear(field);
    await h.user.click(field);
    await h.user.paste("^[a-z]+$");
    await waitFor(() => expect(screen.getByText("No problems found")).toBeInTheDocument());
  });
});

describe("the live problem count is the engine's verdict", () => {
  it("every fixture-like clean form: no problems here and none from validateSchema", () => {
    const s = withQuestions(3);
    expect(checkSchemaFull(s).errors).toBe(0);
    expect(validateSchema(s)).toEqual([]);
  });

  it("an engine-only rule (file size 11 MB) is counted, shown on the question, and clears when fixed", async () => {
    const b = defaultApplicationSchema();
    const initial: FormSchema = {
      ...b,
      sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qfile001", "Certificate", "file", { validation: { accept: ["pdf"], maxSizeMb: 11, maxFiles: 1 } })] }],
    };
    expect(validateSchema(initial).map((e) => e.code)).toEqual(["file_limit"]);
    const check = checkSchemaFull(initial);
    expect(check.errors).toBe(1);
    expect(check.byId.get("qfile001")?.[0]?.message).toMatch(/File limits are out of range/);
    const h = mountBuilder({ initial });
    expect(screen.getByText("1 problem to fix")).toBeInTheDocument();
    await h.user.click(screen.getByRole("button", { name: /Edit question: Certificate/ }));
    expect(screen.getAllByText(/File limits are out of range/).length).toBeGreaterThan(0);
    const size = screen.getByRole("spinbutton", { name: "Maximum size (MB)" });
    await h.user.clear(size);
    await h.user.type(size, "10");
    await waitFor(() => expect(screen.getByText("No problems found")).toBeInTheDocument());
    expect(validateSchema(await emitted(h))).toEqual([]);
  });

  it("form-level problems (too many sections) are listed and counted", () => {
    const s = manySections(MAX_SECTIONS + 1);
    const check = checkSchemaFull(s);
    expect(check.byId.get(FORM_KEY)?.[0]?.message).toMatch(/too large/);
    mountBuilder({ initial: s });
    expect(screen.getByRole("list", { name: "Problems with the form as a whole" })).toHaveTextContent(/too large/);
    expect(screen.queryByText("No problems found")).toBeNull();
  });

  it("is never cleaner than the engine: any schema the engine refuses shows at least one problem", () => {
    const b = defaultApplicationSchema();
    const cases: FormSchema[] = [
      { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qaaaaa1", "L", "paragraph", { validation: { maxLength: TEXT_HARD_MAX + 1 } })] }] },
      { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qaaaaa1", "L", "file", { validation: { accept: ["pdf"], maxFiles: 11 } })] }] },
      { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qaaaaa1", "L", "number", { knockout: { op: "gt", label: "no value" } })] }] },
      { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qaaaaa1", "L", "yes_no", { conditions: { all: [{ questionId: "qzzzzzz", op: "equals", value: true }] } })] }] },
      { ...b, sections: [...b.sections, { id: "sone0001", title: "x".repeat(MAX_LABEL + 1), items: [] }] },
    ];
    for (const s of cases) {
      expect(validateSchema(s).length).toBeGreaterThan(0);
      expect(checkSchemaFull(s).errors).toBeGreaterThan(0);
    }
  });
});

describe("the engine gate on imports and templates", () => {
  it("clears a condition the engine refuses (later question, wrong value shape) and a knockout it refuses", () => {
    const b = defaultApplicationSchema();
    const incoming = [
      {
        id: "simp0001",
        title: "Imported",
        items: [
          { id: "qfirst01", type: "short_text", label: "First", required: false, pii: "none", conditions: { all: [{ questionId: "qlater01", op: "equals", value: "x" }] } },
          { id: "qlater01", type: "number", label: "Later", required: false, pii: "none", conditions: { all: [{ questionId: "qfirst01", op: "equals", value: ["a", "b"] }] } },
          { id: "qko00001", type: "yes_no", label: "Flag me", required: false, pii: "none", knockout: { op: "gt", value: 3, label: "bad op value" } },
        ],
      },
    ];
    const res = unwrap(appendSections(b, incoming));
    const items = res.schema.sections[1]!.items;
    expect(items.map((i) => i.label)).toEqual(["First", "Later", "Flag me"]);
    expect(items[0]!.conditions ?? null).toBeNull(); // referred to a LATER question
    expect(items[1]!.conditions ?? null).toBeNull(); // equals with a list is not a valid condition
    expect(validateSchema(res.schema)).toEqual([]);
  });

  it("drops a question whose own rules the engine refuses and says so", () => {
    const b = defaultApplicationSchema();
    const bad: FormSchema = { ...b, sections: [...b.sections, { id: "sone0001", title: "One", items: [q("qaaaaa1", "Bad", "file", { validation: { accept: ["pdf"], maxSizeMb: 99, maxFiles: 1 } }), q("qaaaaa2", "Good")] }] };
    const fixed = repairWithEngine(bad, 1);
    expect(fixed.dropped).toBe(1);
    expect(fixed.schema.sections[1]!.items.map((i) => i.label)).toEqual(["Good"]);
    expect(validateSchema(fixed.schema)).toEqual([]);
  });

  it("blank texts are left for the author (not dropped) and an imported form still passes the builder's checks apart from them", () => {
    const b = defaultApplicationSchema();
    const res = unwrap(appendSections(b, [{ id: "simp0001", title: "", items: [{ id: "qblank01", type: "short_text", label: "", required: false, pii: "none" }] }]));
    expect(res.added).toBe(1);
    expect(res.schema.sections[1]!.items[0]!.label).toBe("");
    expect(structuralErrors(res.schema).join()).toMatch(/no label/);
  });

  it("sanitizeSections caps `in` lists at the engine's limit", () => {
    const list = Array.from({ length: MAX_IN_VALUES + 20 }, (_, i) => `v${i}`);
    const { sections, trimmed } = sanitizeSections(
      [{ id: "s1", title: "T", items: [{ id: "qa", type: "short_text", label: "A", required: false, pii: "none", conditions: { all: [{ questionId: "qemail", op: "in", value: list }] } }] }],
      "application",
      new Set(),
    );
    expect((sections[0]!.items[0]!.conditions!.all[0]!.value as string[]).length).toBe(MAX_IN_VALUES);
    expect(trimmed).toBeGreaterThan(0);
  });
});

import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { axeViolations } from "@/test/axe";
import type { FormSchema, Question, QuestionType } from "../schema";
import { checkSchema } from "./check";
import { defaultApplicationSchema } from "./defaults";
import { earlierQuestions } from "./LogicEditor";
import { deleteQuestion, findQuestion, flatQuestions, moveQuestion, updateQuestion } from "./ops";
import { opsFor, valueKind } from "./rules";
import { addQuestion, addSectionWithTitle, emitted, mountBuilder, type Harness } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

function q(id: string, type: QuestionType, label: string, extra: Partial<Question> = {}): Question {
  return { id, type, label, required: false, pii: "none", ...extra };
}
function form(sections: Array<{ id: string; title: string; items: Question[]; conditions?: FormSchema["sections"][number]["conditions"] }>): FormSchema {
  const base = defaultApplicationSchema();
  return { ...base, sections: [...base.sections, ...sections] };
}
const unwrap = <T extends { ok: boolean }>(r: T): Extract<T, { ok: true }> => {
  if (!r.ok) throw new Error("refused");
  return r as Extract<T, { ok: true }>;
};

describe("operator lists per type", () => {
  it("filters operators by the referenced question's type", () => {
    expect(opsFor("yes_no")).toEqual(["equals", "not_equals", "is_answered", "is_empty"]);
    expect(opsFor("number")).toEqual(["equals", "not_equals", "gt", "gte", "lt", "lte", "is_answered", "is_empty"]);
    expect(opsFor("checkboxes")).toEqual(["contains", "is_answered", "is_empty"]);
    expect(opsFor("multiple_choice")).toContain("in");
    expect(opsFor("short_text")).not.toContain("gt");
    expect(opsFor("file")).toEqual(["is_answered", "is_empty"]);
    expect(opsFor("compensation")).not.toContain("equals");
  });
  it("picks the value input from type and operator", () => {
    expect(valueKind("yes_no", "equals")).toBe("boolean");
    expect(valueKind("multiple_choice", "in")).toBe("options");
    expect(valueKind("multiple_choice", "equals")).toBe("option");
    expect(valueKind("number", "gte")).toBe("number");
    expect(valueKind("date", "lt")).toBe("date");
    expect(valueKind("short_text", "contains")).toBe("text");
    expect(valueKind("number", "is_answered")).toBe("none");
  });
});

describe("only earlier questions can be referenced", () => {
  const schema = form([
    { id: "sone111", title: "One", items: [q("qaaaaa1", "number", "A"), q("qaaaaa2", "short_text", "B"), q("qaaaaa3", "yes_no", "C")] },
    { id: "stwo111", title: "Two", items: [q("qaaaaa4", "date", "D")] },
  ]);
  it("for a question: everything before it", () => {
    const ids = earlierQuestions(schema, { question: "qaaaaa3" }).map((x) => x.id);
    expect(ids).toEqual(["qfullname", "qemail", "qphone", "qresume", "qdeclaration", "qaaaaa1", "qaaaaa2"]);
  });
  it("for a section: questions of earlier sections only", () => {
    expect(earlierQuestions(schema, { section: "stwo111" }).map((x) => x.id)).toContain("qaaaaa3");
    expect(earlierQuestions(schema, { section: "sone111" }).map((x) => x.id)).not.toContain("qaaaaa1");
  });
});

describe("warnings for broken references", () => {
  const base = form([
    {
      id: "sone111",
      title: "One",
      items: [
        q("qaaaaa1", "yes_no", "Has visa"),
        q("qaaaaa2", "short_text", "Visa details", { conditions: { all: [{ questionId: "qaaaaa1", op: "equals", value: true }] } }),
      ],
    },
  ]);

  it("is clean when the reference is earlier and complete", () => {
    expect(checkSchema(base).byId.get("qaaaaa2")).toBeUndefined();
  });

  it("flags dependants when the referenced question is deleted", () => {
    const res = unwrap(deleteQuestion(base, "qaaaaa1"));
    const issues = checkSchema(res.schema).byId.get("qaaaaa2");
    expect(issues?.[0]).toMatchObject({ code: "condition_missing", severity: "error" });
  });

  it("flags dependants when the referenced question is moved after them", () => {
    const res = unwrap(moveQuestion(base, "qaaaaa1", "sone111", 1));
    expect(checkSchema(res.schema).byId.get("qaaaaa2")?.[0]?.code).toBe("condition_later");
  });

  it("flags a section whose condition now points at a later or deleted question", () => {
    const withSection = form([
      { id: "sone111", title: "One", items: [q("qaaaaa1", "yes_no", "Has visa")] },
      { id: "stwo111", title: "Two", items: [], conditions: { all: [{ questionId: "qaaaaa1", op: "equals", value: true }] } },
    ]);
    expect(checkSchema(withSection).byId.get("stwo111")?.some((i) => i.code.startsWith("condition_"))).toBe(false);
    const swapped = {
      ...withSection,
      sections: [withSection.sections[0]!, withSection.sections[2]!, withSection.sections[1]!],
    };
    expect(checkSchema(swapped).byId.get("stwo111")?.map((i) => i.code)).toContain("condition_later");
  });

  it("warns when a type change makes the operator meaningless, and when a value is missing", () => {
    const changed = unwrap(updateQuestion(base, "qaaaaa2", { conditions: { all: [{ questionId: "qaaaaa1", op: "gt", value: 3 }] } }));
    expect(checkSchema(changed.schema).byId.get("qaaaaa2")?.[0]).toMatchObject({ code: "condition_op", severity: "warning" });
    const noValue = unwrap(updateQuestion(base, "qaaaaa2", { conditions: { all: [{ questionId: "qaaaaa1", op: "equals" }] } }));
    expect(checkSchema(noValue.schema).byId.get("qaaaaa2")?.[0]?.code).toBe("condition_value");
  });

  it("flags a knockout rule with no label or no value", () => {
    const k = unwrap(updateQuestion(base, "qaaaaa1", { knockout: { op: "equals", label: "" } }));
    const codes = checkSchema(k.schema).byId.get("qaaaaa1")?.map((i) => i.code);
    expect(codes).toEqual(expect.arrayContaining(["knockout_label", "knockout_value"]));
    expect(findQuestion(k.schema, "qaaaaa1")?.question.knockout?.label).toBe("");
  });

  it("clean schemas report zero problems", () => {
    expect(checkSchema(defaultApplicationSchema()).errors).toBe(0);
  });
});

const editor = (): HTMLElement => screen.getByRole("combobox", { name: "Type" }).closest("li")!;

async function setup(): Promise<Harness> {
  const h = mountBuilder();
  await addSectionWithTitle(h, "Eligibility");
  await addQuestion(h, "Eligibility", "multiple_choice", "Work authorisation");
  await h.user.type(screen.getByRole("textbox", { name: "Option 1" }), "Citizen");
  await h.user.click(screen.getByRole("button", { name: "Add option" }));
  await h.user.type(screen.getByRole("textbox", { name: "Option 2" }), "Visa holder");
  await h.user.click(screen.getByRole("button", { name: "Done" }));
  await addQuestion(h, "Eligibility", "short_text", "Visa details");
  return h;
}

describe("logic editor", () => {
  it("builds an AND group: earlier questions only, operators and values follow the type", async () => {
    const h = await setup();
    await h.user.click(within(editor()).getByRole("button", { name: "Add a condition" }));
    expect(screen.getByText("All of these are true:")).toBeInTheDocument();
    const picker = screen.getByRole("combobox", { name: "Condition 1 question" });
    const labels = within(picker).getAllByRole("option").map((o) => o.textContent ?? "");
    expect(labels.some((l) => l.startsWith("Visa details"))).toBe(false); // itself is not offered
    expect(labels.some((l) => l.startsWith("Work authorisation"))).toBe(true);
    await h.user.selectOptions(picker, labels.find((l) => l.startsWith("Work authorisation"))!);

    const op = screen.getByRole("combobox", { name: "Condition 1 test" });
    expect(within(op).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "is",
      "is not",
      "is any of",
      "is none of",
      "is answered",
      "is empty",
    ]);
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Condition 1 value" }), "Visa holder");

    // a second condition on a number-like reference uses number operators
    await h.user.click(screen.getByRole("button", { name: "Add another condition" }));
    expect(screen.getByRole("combobox", { name: "Condition 2 question" })).toBeInTheDocument();
    const schema = await emitted(h);
    const visa = flatQuestions(schema).find((x) => x.label === "Visa details");
    const authId = flatQuestions(schema).find((x) => x.label === "Work authorisation");
    expect(visa?.conditions?.all[0]).toMatchObject({ questionId: authId?.id, op: "equals", value: authId?.options?.[1]?.id });
    expect(visa?.conditions?.all).toHaveLength(2);
  });

  it("removing the last condition clears the rule", async () => {
    const h = await setup();
    await h.user.click(within(editor()).getByRole("button", { name: "Add a condition" }));
    await h.user.click(screen.getByRole("button", { name: "Remove condition 1" }));
    const schema = await emitted(h);
    expect(flatQuestions(schema).find((x) => x.label === "Visa details")?.conditions ?? null).toBeNull();
  });

  it("deleting the referenced question flags the dependant", async () => {
    const h = await setup();
    await h.user.click(within(editor()).getByRole("button", { name: "Add a condition" }));
    await h.user.selectOptions(
      screen.getByRole("combobox", { name: "Condition 1 question" }),
      within(screen.getByRole("combobox", { name: "Condition 1 question" })).getAllByRole("option").find((o) => o.textContent?.startsWith("Work authorisation"))!.textContent!,
    );
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Condition 1 value" }), "Citizen");
    await h.user.click(screen.getByRole("button", { name: "Done" }));
    await h.user.click(screen.getByRole("button", { name: /Edit question: Work authorisation/ }));
    await h.user.click(screen.getByRole("button", { name: "Delete question" }));
    expect(await screen.findByRole("button", { name: /Visa details.*Has problems/ })).toBeInTheDocument();
    // the editor collapses after a delete (focus goes to the neighbour row); open the dependant to read the problem
    await h.user.click(screen.getByRole("button", { name: /Edit question: Visa details.*1 problem/ }));
    expect(screen.getAllByText(/points at a question that was deleted/).length).toBeGreaterThan(0);
    expect(screen.getByRole("combobox", { name: "Condition 1 question" })).toHaveDisplayValue("Question was deleted");
  });

  it("offers section conditions on application sections", async () => {
    const h = await setup();
    await addSectionWithTitle(h, "Visa section");
    const section = screen.getByDisplayValue("Visa section").closest("section")!;
    await h.user.click(within(section).getByRole("button", { name: "Add a condition" }));
    expect(within(section).getByRole("combobox", { name: "Condition 1 question" })).toBeInTheDocument();
    expect(within(section).getByText("All of these are true:")).toBeInTheDocument();
  });

  it("is axe clean with a condition and a knockout rule open", async () => {
    const h = await setup();
    await h.user.click(within(editor()).getByRole("button", { name: "Add a condition" }));
    await h.user.click(screen.getByRole("switch", { name: "Flag the application if the answer…" }));
    expect(await axeViolations(h.result.container)).toEqual([]);
  });
});

describe("knockout editor", () => {
  it("flags only: wording, operator by type, value and a required label", async () => {
    const h = mountBuilder();
    await addSectionWithTitle(h, "Basics");
    await addQuestion(h, "Basics", "number", "Years of experience");
    await h.user.click(screen.getByRole("switch", { name: "Flag the application if the answer…" }));
    const op = screen.getByRole("combobox", { name: "Flag when the answer" });
    expect(within(op).getAllByRole("option").map((o) => o.textContent)).toContain("is less than");
    await h.user.selectOptions(op, "is less than");
    await h.user.type(screen.getByRole("spinbutton", { name: "Knockout value" }), "2");
    expect(screen.getAllByText(/Give the knockout flag a label/).length).toBeGreaterThan(0);
    await h.user.type(screen.getByRole("textbox", { name: /^Flag label/ }), "Under 2 years");
    expect(screen.queryByText(/reject|automatic(ally)? (move|reject)/i)).toBeNull();
    expect(screen.getByText(/nothing happens automatically/i)).toBeInTheDocument();
    const schema = await emitted(h);
    expect(flatQuestions(schema).find((x) => x.label === "Years of experience")?.knockout).toEqual({
      op: "lt",
      value: 2,
      label: "Under 2 years",
    });
    await h.user.click(screen.getByRole("switch", { name: "Flag the application if the answer…" }));
    expect(flatQuestions(await emitted(h)).find((x) => x.label === "Years of experience")?.knockout).toBeNull();
  });

  it("is not offered for file, education and experience", async () => {
    for (const type of ["file", "education", "experience"] as const) {
      const h = mountBuilder();
      await addSectionWithTitle(h, "Basics");
      await addQuestion(h, "Basics", type, "Thing");
      expect(screen.queryByRole("switch", { name: "Flag the application if the answer…" })).toBeNull();
      h.result.unmount();
    }
  });

  it("neither logic nor knockout appears in checklist mode", async () => {
    const h = mountBuilder({ kind: "checklist" });
    await addSectionWithTitle(h, "IDs");
    await addQuestion(h, "IDs", "file", "PAN card");
    expect(screen.queryByRole("button", { name: /add a condition/i })).toBeNull();
    expect(screen.queryByRole("switch", { name: /Flag the application/ })).toBeNull();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Question, QuestionType } from "../schema";
import { findQuestion, flatQuestions } from "./ops";
import { TYPE_LABEL } from "./rules";
import { axeViolations } from "@/test/axe";
import { addQuestion, addSectionWithTitle, emitted, mountBuilder, type Harness } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

async function build(type: QuestionType, label = "Q"): Promise<Harness> {
  const h = mountBuilder();
  await addSectionWithTitle(h, "Extra");
  await addQuestion(h, "Extra", type, label);
  return h;
}
async function lastQuestion(h: Harness): Promise<Question> {
  const schema = await emitted(h);
  const q = flatQuestions(schema).at(-1);
  if (!q) throw new Error("no question");
  return q;
}

describe("type picker", () => {
  it("offers the 14 application types", async () => {
    await build("short_text");
    const select = screen.getByRole("combobox", { name: "Type" });
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names).toHaveLength(14);
    expect(names).toContain("Education block");
    expect(names).toContain("Compensation");
  });

  it("offers only file, short answer, date and yes/no in checklist mode", async () => {
    const h = mountBuilder({ kind: "checklist" });
    await addSectionWithTitle(h, "Certificates");
    await h.user.click(screen.getByRole("button", { name: /add item/i }));
    const select = await screen.findByRole("combobox", { name: "Type" });
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names).toEqual(["File upload", "Short answer", "Date", "Yes / No"]);
  });
});

describe("common fields", () => {
  it("edits label, help text and required, and emits them", async () => {
    const h = await build("short_text", "Current CTC band");
    await h.user.type(screen.getByRole("textbox", { name: "Help text" }), "Last drawn");
    await h.user.click(screen.getByRole("switch", { name: "Required" }));
    const q = await lastQuestion(h);
    expect(q).toMatchObject({ label: "Current CTC band", help: "Last drawn", required: true, type: "short_text" });
  });

  it("flags an empty label and shows the count", async () => {
    const h = mountBuilder();
    await addSectionWithTitle(h, "Extra");
    await h.user.click(screen.getAllByRole("button", { name: /add question/i })[0]!);
    expect(await screen.findAllByText("Write the question.")).not.toHaveLength(0);
    expect(screen.getByText(/problems? to fix/)).toBeInTheDocument();
  });
});

describe("options editor", () => {
  it("adds, edits, reorders, removes options and toggles Other", async () => {
    const h = await build("multiple_choice", "Notice period");
    await h.user.type(screen.getByRole("textbox", { name: "Option 1" }), "Immediate");
    await h.user.click(screen.getByRole("button", { name: "Add option" }));
    const second = await screen.findByRole("textbox", { name: "Option 2" });
    await waitFor(() => expect(second).toHaveFocus());
    await h.user.type(second, "30 days");
    await h.user.click(screen.getByRole("button", { name: "Move option 2 up" }));
    await waitFor(() =>
      expect((screen.getByRole("textbox", { name: "Option 1" }) as HTMLInputElement).value).toBe("30 days"),
    );
    await h.user.click(screen.getByRole("switch", { name: 'Allow "Other"' }));
    let q = await lastQuestion(h);
    expect(q.options?.map((o) => o.label)).toEqual(["30 days", "Immediate"]);
    expect(q.allowOther).toBe(true);
    await h.user.click(screen.getByRole("button", { name: "Remove option 1" }));
    q = await lastQuestion(h);
    expect(q.options?.map((o) => o.label)).toEqual(["Immediate"]);
    expect(screen.getByRole("button", { name: "Remove option 1" })).toBeDisabled(); // keeps at least one
  });

  it("has no Other switch for dropdown or checkboxes", async () => {
    const h = await build("dropdown");
    expect(screen.queryByRole("switch", { name: 'Allow "Other"' })).toBeNull();
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.checkboxes);
    expect(await screen.findByRole("spinbutton", { name: "Minimum selections" })).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: 'Allow "Other"' })).toBeNull();
  });
});

describe("validation per type", () => {
  const fields: Array<[QuestionType, string[]]> = [
    ["short_text", ["Format", "Minimum length", "Maximum length", "Pattern (regular expression)"]],
    ["paragraph", ["Maximum length"]],
    ["multiple_choice", []],
    ["checkboxes", ["Minimum selections", "Maximum selections"]],
    ["dropdown", []],
    ["yes_no", []],
    ["number", ["Minimum value", "Maximum value", "Decimal places"]],
    ["date", ["Earliest date", "Latest date"]],
    ["linear_scale", ["Scale goes from 1 to", "Label for 1", "Label for the top value"]],
    ["file", ["Maximum size (MB)", "Maximum files"]],
    ["link", ["Domain hint"]],
    ["education", ["At least this many rows"]],
    ["experience", ["At least this many rows"]],
    ["compensation", []],
  ];
  it.each(fields)("%s shows exactly its own rules", async (type, labels) => {
    await build(type);
    for (const l of labels) expect(screen.getByLabelText(l)).toBeInTheDocument();
    const rules = screen.queryByRole("group", { name: /answer rules|scale|upload rules/i });
    expect(Boolean(rules)).toBe(labels.length > 0);
  });

  it("short answer: format, min/max length and regex (invalid regex is flagged)", async () => {
    const h = await build("short_text");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Format" }), "Email address");
    await h.user.type(screen.getByRole("spinbutton", { name: "Minimum length" }), "3");
    await h.user.clear(screen.getByRole("spinbutton", { name: "Maximum length" })); // starts at the 500 default
    await h.user.type(screen.getByRole("spinbutton", { name: "Maximum length" }), "40");
    await h.user.click(screen.getByRole("textbox", { name: "Pattern (regular expression)" }));
    await h.user.paste("^[a-z]+$");
    await h.user.type(screen.getByRole("textbox", { name: /Message when the pattern/ }), "Letters only");
    const q = await lastQuestion(h);
    expect(q.validation).toEqual({ format: "email", minLength: 3, maxLength: 40, pattern: "^[a-z]+$", patternMessage: "Letters only" });
    await h.user.clear(screen.getByRole("textbox", { name: "Pattern (regular expression)" }));
    await h.user.click(screen.getByRole("textbox", { name: "Pattern (regular expression)" }));
    await h.user.paste("[");
    expect((await screen.findAllByText(/pattern is not allowed/i)).length).toBeGreaterThan(0);
  });

  it("paragraph: maximum length defaults to 2000", async () => {
    const h = await build("paragraph");
    expect((screen.getByRole("spinbutton", { name: "Maximum length" }) as HTMLInputElement).value).toBe("2000");
    expect((await lastQuestion(h)).validation).toEqual({ maxLength: 2000 });
  });

  it("checkboxes: min and max selections", async () => {
    const h = await build("checkboxes");
    await h.user.type(screen.getByRole("spinbutton", { name: "Minimum selections" }), "1");
    await h.user.type(screen.getByRole("spinbutton", { name: "Maximum selections" }), "3");
    expect((await lastQuestion(h)).validation).toEqual({ minSelected: 1, maxSelected: 3 });
  });

  it("number: min, max and decimals", async () => {
    const h = await build("number");
    await h.user.type(screen.getByRole("spinbutton", { name: "Minimum value" }), "0");
    await h.user.type(screen.getByRole("spinbutton", { name: "Maximum value" }), "40");
    await h.user.type(screen.getByRole("spinbutton", { name: "Decimal places" }), "1");
    expect((await lastQuestion(h)).validation).toEqual({ min: 0, max: 40, decimals: 1 });
  });

  it("date: DD-MM-YYYY text becomes an ISO bound", async () => {
    const h = await build("date");
    await h.user.type(screen.getByRole("textbox", { name: "Earliest date" }), "01-04-2020");
    await h.user.type(screen.getByRole("textbox", { name: "Latest date" }), "31-03-2026");
    expect((await lastQuestion(h)).validation).toEqual({ minDate: "2020-04-01", maxDate: "2026-03-31" });
  });

  it("linear scale: 5 or 10 and end labels", async () => {
    const h = await build("linear_scale");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Scale goes from 1 to" }), "10");
    await h.user.type(screen.getByRole("textbox", { name: "Label for 1" }), "Poor");
    await h.user.type(screen.getByRole("textbox", { name: "Label for the top value" }), "Excellent");
    expect((await lastQuestion(h)).validation).toEqual({ scaleMax: 10, minLabel: "Poor", maxLabel: "Excellent" });
  });

  it("file: format checkboxes, size 1 to 10 MB (default 5), max files (default 1)", async () => {
    const h = await build("file");
    expect((screen.getByRole("checkbox", { name: "PDF" }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole("spinbutton", { name: "Maximum size (MB)" }) as HTMLInputElement).value).toBe("5");
    expect((screen.getByRole("spinbutton", { name: "Maximum files" }) as HTMLInputElement).value).toBe("1");
    await h.user.click(screen.getByRole("checkbox", { name: "JPG" }));
    await h.user.click(screen.getByRole("checkbox", { name: "PNG" }));
    await h.user.click(screen.getByRole("checkbox", { name: "PDF" }));
    const size = screen.getByRole("spinbutton", { name: "Maximum size (MB)" });
    await h.user.clear(size);
    await h.user.type(size, "25");
    await h.user.clear(screen.getByRole("spinbutton", { name: "Maximum files" }));
    await h.user.type(screen.getByRole("spinbutton", { name: "Maximum files" }), "4");
    const q = await lastQuestion(h);
    expect(q.validation).toEqual({ accept: ["jpg", "png"], maxSizeMb: 10, maxFiles: 4 });
  });

  it("file with no format ticked is a problem", async () => {
    const h = await build("file");
    await h.user.click(screen.getByRole("checkbox", { name: "PDF" }));
    expect(await screen.findAllByText("Choose at least one allowed file format.")).not.toHaveLength(0);
  });

  it("link: domain hint; education and experience: minimum rows", async () => {
    const h = await build("link");
    await h.user.type(screen.getByRole("textbox", { name: "Domain hint" }), "linkedin.com");
    expect((await lastQuestion(h)).validation).toEqual({ domainHint: "linkedin.com" });
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.education);
    await h.user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Change type" }));
    await h.user.type(screen.getByRole("spinbutton", { name: "At least this many rows" }), "1");
    const q = await lastQuestion(h);
    expect(q.type).toBe("education");
    expect(q.validation).toEqual({ minRows: 1 });
  });

  it("compensation is sensitive and says so", async () => {
    const h = await build("compensation");
    expect(screen.getByText("Sensitive — hidden from most viewers")).toBeInTheDocument();
    expect((await lastQuestion(h)).pii).toBe("sensitive_pii");
  });
});

describe("changing type", () => {
  it("keeps compatible fields silently", async () => {
    const h = await build("short_text", "Name");
    await h.user.clear(screen.getByRole("spinbutton", { name: "Maximum length" }));
    await h.user.type(screen.getByRole("spinbutton", { name: "Maximum length" }), "50");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.paragraph);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    const q = await lastQuestion(h);
    expect(q).toMatchObject({ type: "paragraph", label: "Name", validation: { maxLength: 50 } });
  });

  it("asks first when data would be lost, and cancel keeps the question as it was", async () => {
    const h = await build("number", "Years");
    await h.user.type(screen.getByRole("spinbutton", { name: "Minimum value" }), "2");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.short_text);
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(/validation "min"/);
    await h.user.click(within(dialog).getByRole("button", { name: /cancel/i }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect((await lastQuestion(h)).type).toBe("number");
    expect((screen.getByRole("combobox", { name: "Type" }) as HTMLSelectElement).value).toBe("number");

    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.short_text);
    await h.user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Change type" }));
    const q = await lastQuestion(h);
    expect(q.type).toBe("short_text");
    expect(q.validation).toEqual({ maxLength: 500 }); // short answer default (AS-104)
  });
});

describe("default block", () => {
  it("shows five locked questions with no delete, move or type controls", async () => {
    const h = mountBuilder();
    const rows = screen.getAllByRole("button", { name: /^Edit question:/ });
    expect(rows).toHaveLength(5);
    expect(screen.getAllByText("Always included").length).toBeGreaterThanOrEqual(5);
    await h.user.click(screen.getByRole("button", { name: /Edit question: Full name/ }));
    expect(screen.getByRole("combobox", { name: "Type" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: /^Question/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Delete question" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete section 1" })).toBeNull();
  });

  it("lets the declaration wording change but nothing else", async () => {
    const h = mountBuilder();
    await h.user.click(screen.getByRole("button", { name: /Edit question: The information I have given/ }));
    const label = screen.getByRole("textbox", { name: /^Question/ });
    expect(label).toBeEnabled();
    expect(screen.getByRole("combobox", { name: "Type" })).toBeDisabled();
    await h.user.clear(label);
    await h.user.type(label, "I declare this is true.");
    const schema = await emitted(h);
    expect(findQuestion(schema, "qdeclaration")?.question.label).toBe("I declare this is true.");
  });
});

describe("accessibility", () => {
  it.each<QuestionType>(["short_text", "multiple_choice", "file", "date", "linear_scale"])("axe is clean with a %s editor open", async (type) => {
    const h = await build(type, "Something to ask");
    expect(await axeViolations(h.result.container)).toEqual([]);
  });
});

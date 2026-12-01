import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, type Mock } from "vitest";
import type { FormSchema, Question } from "../schema";
import { axeViolations } from "@/test/axe";
import { defaultApplicationSchema, emptyChecklistSchema } from "./defaults";
import { ID_PATTERN } from "./ids";
import { allIds, flatQuestions } from "./ops";
import { addQuestion, addSectionWithTitle, emitted, mountBuilder } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

const q = (id: string, label: string): Question => ({ id, type: "short_text", label, required: false, pii: "none" });
function templateSchema(): FormSchema {
  const base = defaultApplicationSchema("Template declaration");
  return { ...base, sections: [...base.sections, { id: "stpl111", title: "From template", items: [q("qtpl111", "Template question")] }] };
}
type Listed = { id: string; name: string }[];
interface Api {
  list: Mock<() => Promise<Listed>>;
  load: Mock<(id: string) => Promise<FormSchema>>;
  save: Mock<(name: string, s: FormSchema) => Promise<void>>;
}
function api(overrides: Partial<Api> = {}): Api {
  return {
    list: vi.fn<() => Promise<Listed>>().mockResolvedValue([
      { id: "t1", name: "Audit associate" },
      { id: "t2", name: "Interns" },
    ]),
    load: vi.fn<(id: string) => Promise<FormSchema>>().mockResolvedValue(templateSchema()),
    save: vi.fn<(name: string, s: FormSchema) => Promise<void>>().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("start from template", () => {
  it("loads straight in when only the default block exists (no confirm)", async () => {
    const templates = api();
    const h = mountBuilder({ templates });
    await h.user.click(screen.getByRole("button", { name: "Start from template" }));
    await h.user.click(await screen.findByRole("radio", { name: "Audit associate" }));
    await h.user.click(screen.getByRole("button", { name: "Use template" }));
    await waitFor(() => expect(templates.load).toHaveBeenCalledWith("t1"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    const schema = await emitted(h);
    expect(schema.sections.map((s) => s.id)).toEqual(["sdefault", "stpl111"]);
  });

  it("asks before replacing built content; cancel keeps it, confirm replaces it (undo restores)", async () => {
    const templates = api();
    const h = mountBuilder({ templates });
    await addSectionWithTitle(h, "Mine");
    await addQuestion(h, "Mine", "short_text", "My question");

    await h.user.click(screen.getByRole("button", { name: "Start from template" }));
    await h.user.click(await screen.findByRole("radio", { name: "Interns" }));
    await h.user.click(screen.getByRole("button", { name: "Use template" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent(/replaces your 1 section and 1 question/);
    await h.user.click(within(confirm).getByRole("button", { name: /cancel/i }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(flatQuestions(await emitted(h)).some((x) => x.label === "My question")).toBe(true);

    await h.user.click(screen.getByRole("button", { name: "Use template" }));
    await h.user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Replace" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    let schema = await emitted(h);
    expect(flatQuestions(schema).map((x) => x.label)).toContain("Template question");
    expect(flatQuestions(schema).some((x) => x.label === "My question")).toBe(false);

    await h.user.click(screen.getByRole("button", { name: "Undo" }));
    schema = await emitted(h);
    expect(flatQuestions(schema).some((x) => x.label === "My question")).toBe(true);
  });

  it("shows loading failures and empty lists, and refuses a template of the wrong kind", async () => {
    const failing = api({ list: vi.fn<() => Promise<Listed>>().mockRejectedValue(new Error("Templates are down")) });
    const h = mountBuilder({ templates: failing });
    await h.user.click(screen.getByRole("button", { name: "Start from template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Templates are down");
    h.result.unmount();

    const empty = mountBuilder({ templates: api({ list: vi.fn<() => Promise<Listed>>().mockResolvedValue([]) }) });
    await empty.user.click(screen.getByRole("button", { name: "Start from template" }));
    expect(await screen.findByText(/no saved templates yet/i)).toBeInTheDocument();
    empty.result.unmount();

    const wrong = mountBuilder({ templates: api({ load: vi.fn<(id: string) => Promise<FormSchema>>().mockResolvedValue(emptyChecklistSchema()) }) });
    await wrong.user.click(screen.getByRole("button", { name: "Start from template" }));
    await wrong.user.click(await screen.findByRole("radio", { name: "Audit associate" }));
    await wrong.user.click(screen.getByRole("button", { name: "Use template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/document checklist, not for this tab/);
  });

  it("is axe clean with the dialog open", async () => {
    const h = mountBuilder({ templates: api() });
    await h.user.click(screen.getByRole("button", { name: "Start from template" }));
    await screen.findByRole("radio", { name: "Audit associate" });
    expect(await axeViolations(document.body)).toEqual([]);
  });
});

describe("save as template", () => {
  it("is offered only when templates.save exists, asks for a name, and sends the current schema", async () => {
    const without = mountBuilder({ templates: { list: vi.fn<() => Promise<Listed>>(), load: vi.fn<(id: string) => Promise<FormSchema>>() } });
    expect(screen.queryByRole("button", { name: "Save as template" })).toBeNull();
    without.result.unmount();

    const templates = api();
    const h = mountBuilder({ templates });
    await addSectionWithTitle(h, "Mine");
    await h.user.click(screen.getByRole("button", { name: "Save as template" }));
    await h.user.click(screen.getByRole("button", { name: "Save template" }));
    expect(await screen.findAllByText("Enter a name for the template.")).not.toHaveLength(0);
    await h.user.type(screen.getByRole("textbox", { name: /Template name/ }), "Associate form");
    await h.user.click(screen.getByRole("button", { name: "Save template" }));
    await waitFor(() => expect(templates.save).toHaveBeenCalledTimes(1));
    const [name, schema] = templates.save.mock.calls[0] as [string, FormSchema];
    expect(name).toBe("Associate form");
    expect(schema.sections.map((s) => s.title)).toContain("Mine");
  });

  it("keeps the dialog open with the server's message when saving fails", async () => {
    const h = mountBuilder({ templates: api({ save: vi.fn<(name: string, s: FormSchema) => Promise<void>>().mockRejectedValue(new Error("Name already used")) }) });
    await h.user.click(screen.getByRole("button", { name: "Save as template" }));
    await h.user.type(screen.getByRole("textbox", { name: /Template name/ }), "X");
    await h.user.keyboard("{Control>}{Enter}{/Control}"); // Ctrl+Enter saves
    expect(await screen.findAllByText("Name already used")).not.toHaveLength(0);
  });
});

describe("import from Excel", () => {
  const sections = (): FormSchema["sections"] => [
    {
      id: "sbad_id",
      title: "Imported",
      items: [
        { id: "q_one", type: "multiple_choice", label: "Notice period", required: true, pii: "none", options: [{ id: "o_a", label: "Now" }, { id: "o_b", label: "Later" }] },
        { id: "q_two", type: "number", label: "Years", required: false, pii: "none" },
      ],
    },
  ];
  const file = () => new File(["x"], "questions.xlsx", { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });

  it("is offered only when importQuestions is given and documents the sheet format", async () => {
    const without = mountBuilder();
    expect(screen.queryByRole("button", { name: "Import from Excel" })).toBeNull();
    without.result.unmount();

    const h = mountBuilder({ importQuestions: vi.fn() });
    await h.user.click(screen.getByRole("button", { name: "Import from Excel" }));
    const table = await screen.findByRole("table", { name: "Import sheet columns" });
    for (const col of ["section", "type", "label", "required", "options", "help", "validation"]) {
      expect(within(table).getByText(col)).toBeInTheDocument();
    }
    expect(within(table).getByText(/separated by ;/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("appends the returned sections with safe ids and shows the count", async () => {
    const importQuestions = vi.fn().mockResolvedValue(sections());
    const h = mountBuilder({ importQuestions });
    await addSectionWithTitle(h, "Mine");
    await h.user.click(screen.getByRole("button", { name: "Import from Excel" }));
    const input = await screen.findByLabelText("Excel file");
    await userEvent.upload(input, file());
    await h.user.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findAllByText("Added 2 questions in 1 section.")).not.toHaveLength(0);
    expect(importQuestions).toHaveBeenCalledTimes(1);
    const schema = await emitted(h);
    expect(schema.sections.map((s) => s.title)).toEqual(["Your details", "Mine", "Imported"]);
    for (const id of allIds(schema)) expect(ID_PATTERN.test(id)).toBe(true);
    const imported = flatQuestions(schema).find((x) => x.label === "Notice period");
    expect(imported?.options?.map((o) => o.label)).toEqual(["Now", "Later"]);
  });

  it("shows the server's message when the file is rejected", async () => {
    const h = mountBuilder({ importQuestions: vi.fn().mockRejectedValue(new Error("Row 4: unknown type 'dropdwn'")) });
    await h.user.click(screen.getByRole("button", { name: "Import from Excel" }));
    await userEvent.upload(await screen.findByLabelText("Excel file"), file());
    await h.user.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Row 4: unknown type 'dropdwn'");
  });

  it("in checklist mode skips application-only types and says so", async () => {
    const importQuestions = vi.fn().mockResolvedValue(sections());
    const h = mountBuilder({ kind: "checklist", importQuestions });
    await h.user.click(screen.getByRole("button", { name: "Import from Excel" }));
    await userEvent.upload(await screen.findByLabelText("Excel file"), file());
    await h.user.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findAllByText(/Added 0 questions.*2 skipped/)).not.toHaveLength(0);
  });
});

describe("checklist mode", () => {
  it("has no default block, the item wording, and only the four types", async () => {
    const h = mountBuilder({ kind: "checklist" });
    expect(screen.queryByText("Always included")).toBeNull();
    expect(screen.getByRole("button", { name: "Add upload section" })).toBeInTheDocument();
    expect(screen.getByText(/No documents asked for yet/)).toBeInTheDocument();
    await addSectionWithTitle(h, "Educational certificates");
    await addQuestion(h, "Educational certificates", "file", "Class 12 marksheet");
    const schema = await emitted(h);
    expect(schema.kind).toBe("checklist");
    expect(schema.sections[0]?.items[0]?.validation).toEqual({ accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 });
  });
});

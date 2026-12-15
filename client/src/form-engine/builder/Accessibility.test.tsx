import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { axeViolations } from "@/test/axe";
import type { FormSchema, Question, QuestionType } from "../schema";
import { checkSchema } from "./check";
import { structuralErrors } from "./contract";
import { defaultApplicationSchema } from "./defaults";
import { APPLICATION_TYPES, TYPE_LABEL } from "./rules";
import { emitted, mountBuilder, type Harness } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

/** Activate a control the way a keyboard user does: focus it, press Enter. */
async function press(h: Harness, el: HTMLElement) {
  el.focus();
  await h.user.keyboard("{Enter}");
}
async function typeInto(h: Harness, el: HTMLElement, text: string) {
  el.focus();
  await h.user.keyboard(text);
}

describe("keyboard-only build", () => {
  it("builds a two-section form without a pointer and the result satisfies the contract", async () => {
    const h = mountBuilder();

    // section 1
    await press(h, screen.getByRole("button", { name: "Add section" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: /Section title/ })).toHaveFocus());
    await h.user.keyboard("Education");
    let section = screen.getByDisplayValue("Education").closest("section")!;
    await press(h, within(section).getByRole("button", { name: "Add question" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: /^Question/ })).toHaveFocus());
    await h.user.keyboard("Highest qualification");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.dropdown);
    await typeInto(h, screen.getByRole("textbox", { name: "Option 1" }), "Graduate");
    await press(h, screen.getByRole("button", { name: "Add option" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Option 2" })).toHaveFocus());
    await h.user.keyboard("Post graduate");
    screen.getByRole("switch", { name: "Required" }).focus();
    await h.user.keyboard("[Space]");
    await h.user.keyboard("{Control>}{Enter}{/Control}"); // Ctrl+Enter = done
    await waitFor(() => expect(screen.getByRole("button", { name: /Edit question: Highest qualification/ })).toHaveFocus());

    // section 2 with a conditional follow-up
    await press(h, screen.getByRole("button", { name: "Add section" }));
    await waitFor(() => expect(screen.getAllByRole("textbox", { name: /Section title/ })).toHaveLength(2));
    const titles = screen.getAllByRole("textbox", { name: /Section title/ });
    await typeInto(h, titles[titles.length - 1]!, "Experience");
    section = screen.getByDisplayValue("Experience").closest("section")!;
    await press(h, within(section).getByRole("button", { name: "Add question" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: /^Question/ })).toHaveFocus());
    await h.user.keyboard("Years of experience");
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Type" }), TYPE_LABEL.number);
    await press(h, within(screen.getByRole("combobox", { name: "Type" }).closest("li")!).getByRole("button", { name: "Add a condition" }));
    const picker = screen.getByRole("combobox", { name: "Condition 1 question" });
    await h.user.selectOptions(picker, within(picker).getAllByRole("option").find((o) => o.textContent?.startsWith("Highest qualification"))!.textContent!);
    await h.user.selectOptions(screen.getByRole("combobox", { name: "Condition 1 test" }), "is answered");
    await h.user.keyboard("{Control>}{Enter}{/Control}");

    // reorder the second section above the first with Alt+ArrowUp on its grip
    screen.getByRole("button", { name: /Reorder section 3: Experience/ }).focus();
    await h.user.keyboard("{Alt>}{ArrowUp}{/Alt}");

    const schema = await emitted(h);
    expect(schema.sections.map((s) => s.title)).toEqual(["Your details", "Experience", "Education"]);
    // the condition now points at a LATER question: the builder says so instead of hiding it
    expect(checkSchema(schema).byId.get(schema.sections[1]!.items[0]!.id)?.[0]?.code).toBe("condition_later");
    // move it back and the form is clean and contract-valid
    screen.getByRole("button", { name: /Reorder section 2: Experience/ }).focus();
    await h.user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    const fixed = await emitted(h);
    expect(fixed.sections.map((s) => s.title)).toEqual(["Your details", "Education", "Experience"]);
    expect(structuralErrors(fixed)).toEqual([]);
    expect(checkSchema(fixed).errors).toBe(0);
    expect(fixed.sections[1]?.items[0]).toMatchObject({ label: "Highest qualification", type: "dropdown", required: true });
  });
});

function allTypesSchema(): FormSchema {
  const base = defaultApplicationSchema();
  const items: Question[] = APPLICATION_TYPES.map((type: QuestionType, i) => ({
    id: `qtype${String(i).padStart(2, "0")}aa`,
    type,
    label: `Sample ${TYPE_LABEL[type]}`,
    required: i % 2 === 0,
    pii: type === "compensation" ? "sensitive_pii" : "none",
    ...(["multiple_choice", "checkboxes", "dropdown"].includes(type)
      ? { options: [{ id: `otype${i}aaa`, label: "One" }, { id: `otype${i}bbb`, label: "Two" }] }
      : {}),
    ...(type === "file" ? { validation: { accept: ["pdf" as const], maxSizeMb: 5, maxFiles: 1 } } : {}),
  }));
  return { ...base, sections: [...base.sections, { id: "sallty1", title: "All types", items }] };
}

describe("axe", () => {
  it("is clean for every question type's editor", async () => {
    const h = mountBuilder({ initial: allTypesSchema(), renderPreview: () => <p>Preview here</p> });
    expect(await axeViolations(h.result.container)).toEqual([]); // nothing open
    for (const type of APPLICATION_TYPES) {
      await h.user.click(screen.getByRole("button", { name: new RegExp(`Edit question: Sample ${TYPE_LABEL[type]}`) }));
      const editor = screen.getByRole("combobox", { name: "Type" }).closest("li")!;
      expect((screen.getByRole("combobox", { name: "Type" }) as HTMLSelectElement).value).toBe(type);
      const found = await axeViolations(editor);
      expect({ type, found }).toEqual({ type, found: [] });
    }
  });

  it("is clean in checklist mode and read-only mode", async () => {
    const h = mountBuilder({ kind: "checklist", readOnly: true });
    expect(await axeViolations(h.result.container)).toEqual([]);
    h.result.unmount();
    const ro = mountBuilder({ initial: allTypesSchema(), readOnly: true });
    expect(await axeViolations(ro.result.container)).toEqual([]);
  });
});

describe("layout and read-only", () => {
  it("has outline, editor and a preview slot that is hidden until the person shows it", async () => {
    window.localStorage.clear();
    const h = mountBuilder({ initial: allTypesSchema(), renderPreview: (s) => <p>Preview of {s.sections.length} sections</p> });
    expect(screen.getByRole("navigation", { name: "Form outline" })).toBeInTheDocument();
    expect(screen.queryByText(/Preview of 2 sections/)).toBeNull();
    const toggle = screen.getByRole("button", { name: "Show form preview" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await h.user.click(toggle);
    expect(screen.getByRole("button", { name: "Hide form preview" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("complementary", { name: "Live preview" })).toHaveTextContent("Preview of 2 sections");
    // without renderPreview there is no preview pane or toggle
    h.result.unmount();
    mountBuilder();
    expect(screen.queryByRole("button", { name: /preview/i })).toBeNull();
    window.localStorage.clear();
  });

  it("the preview follows edits", async () => {
    window.localStorage.clear();
    const h = mountBuilder({ renderPreview: (s) => <p>Sections: {s.sections.length}</p> });
    await h.user.click(screen.getByRole("button", { name: "Show form preview" }));
    expect(screen.getByText("Sections: 1")).toBeInTheDocument();
    await h.user.click(screen.getByRole("button", { name: "Add section" }));
    await waitFor(() => expect(screen.getByText("Sections: 2")).toBeInTheDocument());
    window.localStorage.clear();
  });

  it("readOnly disables every editing control and emits nothing", async () => {
    const h = mountBuilder({ initial: allTypesSchema(), readOnly: true });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Sample Short answer/ }));
    const editor = screen.getByRole("combobox", { name: "Type" }).closest("li")!;
    const controls = editor.querySelectorAll<HTMLElement>("input, select, textarea");
    expect(controls.length).toBeGreaterThan(0);
    for (const c of controls) expect(c).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Delete question|Duplicate question|Move question/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Add (question|section)/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Reorder/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    await h.user.keyboard("{Control>}z{/Control}");
    expect(h.latest()).toEqual(allTypesSchema());
  });

  it("Ctrl+Z undoes the last structural change outside text fields", async () => {
    const h = mountBuilder();
    await h.user.click(screen.getByRole("button", { name: "Add section" }));
    await emitted(h);
    expect(h.latest().sections).toHaveLength(2);
    screen.getByRole("button", { name: "Add section" }).focus();
    await h.user.keyboard("{Control>}z{/Control}");
    expect((await emitted(h)).sections).toHaveLength(1);
    await h.user.keyboard("{Control>}y{/Control}");
    expect((await emitted(h)).sections).toHaveLength(2);
  });
});

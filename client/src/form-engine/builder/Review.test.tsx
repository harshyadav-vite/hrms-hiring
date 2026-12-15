// Round-1 review fixes: echo handling, option-id checks, focus after delete/undo, announcements, keys.
import { ThemeProvider } from "@mui/material/styles";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { Toaster } from "sonner";
import { describe, expect, it, vi } from "vitest";
import { ConfirmProvider } from "@/shared/components/confirm/ConfirmProvider";
import { muiTheme } from "@/theme/muiTheme";
import type { FormSchema, Question, QuestionType } from "../schema";
import { checkSchema } from "./check";
import { defaultApplicationSchema } from "./defaults";
import { FormBuilder } from "./FormBuilder";
import { changeQuestionType, removeOption, updateQuestion } from "./ops";
import { mountBuilder, emitted } from "./testkit";

vi.setConfig({ testTimeout: 90000 });

function q(id: string, label: string, type: QuestionType = "short_text", extra: Partial<Question> = {}): Question {
  return { id, type, label, required: false, pii: "none", ...extra };
}
function base(): FormSchema {
  const b = defaultApplicationSchema();
  return {
    ...b,
    sections: [
      ...b.sections,
      { id: "sone111", title: "Skills", items: [q("qaaaaa1", "Alpha"), q("qaaaaa2", "Beta"), q("qaaaaa3", "Gamma")] },
      { id: "stwo111", title: "Extras", items: [q("qaaaaa4", "Delta")] },
    ],
  };
}
const unwrap = <T extends { ok: boolean }>(r: T): Extract<T, { ok: true }> => {
  if (!r.ok) throw new Error("refused");
  return r as Extract<T, { ok: true }>;
};
const wrapper = ({ children }: { children: ReactNode }) => (
  <ThemeProvider theme={muiTheme}>
    <ConfirmProvider>{children}</ConfirmProvider>
  </ThemeProvider>
);

describe("M3: rules whose option no longer exists are flagged", () => {
  function withChoice(): FormSchema {
    const b = defaultApplicationSchema();
    return {
      ...b,
      sections: [
        ...b.sections,
        {
          id: "sone111",
          title: "One",
          items: [
            q("qchoice1", "Visa", "multiple_choice", {
              options: [
                { id: "oyes0001", label: "Yes" },
                { id: "ono00001", label: "No" },
              ],
              allowOther: true,
              knockout: { op: "equals", value: "ono00001", label: "No visa" },
            }),
            q("qdepend1", "Details", "short_text", { conditions: { all: [{ questionId: "qchoice1", op: "equals", value: "oyes0001" }] } }),
            q("qdepend2", "More", "short_text", { conditions: { all: [{ questionId: "qchoice1", op: "in", value: ["oyes0001", "other"] }] } }),
          ],
        },
      ],
    };
  }
  const codes = (s: FormSchema, id: string) => checkSchema(s).byId.get(id)?.map((i) => i.code) ?? [];

  it("is clean while the options exist (and `other` while Other is on)", () => {
    const s = withChoice();
    expect(codes(s, "qdepend1")).toEqual([]);
    expect(codes(s, "qdepend2")).toEqual([]);
    expect(codes(s, "qchoice1")).toEqual([]);
  });

  it("flags dependants and the knockout after an option is deleted", () => {
    const s = unwrap(removeOption(withChoice(), "qchoice1", "oyes0001")).schema;
    expect(codes(s, "qdepend1")).toContain("condition_option");
    expect(codes(s, "qdepend2")).toContain("condition_option");
    const s2 = unwrap(removeOption(withChoice(), "qchoice1", "ono00001")).schema;
    expect(codes(s2, "qchoice1")).toContain("knockout_option");
  });

  it("flags `other` once Other is switched off", () => {
    const s = unwrap(updateQuestion(withChoice(), "qchoice1", { allowOther: false })).schema;
    expect(codes(s, "qdepend2")).toContain("condition_option");
  });

  it("a type change that makes the value meaningless drops it and the check says so", () => {
    const asText = unwrap(changeQuestionType(withChoice(), "qchoice1", "short_text")).schema;
    expect(asText.sections[1]!.items[1]!.conditions!.all[0]!.value).toBeUndefined();
    expect(codes(asText, "qdepend1")).toContain("condition_value");
    const asChecks = unwrap(changeQuestionType(withChoice(), "qchoice1", "checkboxes")).schema;
    expect(codes(asChecks, "qdepend1")).toContain("condition_op"); // `is` no longer exists for checkboxes
  });

  it("L4: a paragraph maximum above the limit is flagged", () => {
    const b = defaultApplicationSchema();
    const s: FormSchema = { ...b, sections: [...b.sections, { id: "sone111", title: "One", items: [q("qpara001", "Why", "paragraph", { validation: { maxLength: 50000 } })] }] };
    expect(codes(s, "qpara001")).toContain("range");
    expect(checkSchema({ ...s, sections: [b.sections[0]!, { ...s.sections[1]!, items: [q("qpara001", "Why", "paragraph", { validation: { maxLength: 10000 } })] }] }).errors).toBe(0);
  });
});

describe("M1: an echo of our own value is not a reload", () => {
  it("keeps typing, pending edits and undo history when the host hands back a cloned copy", async () => {
    let received = 0;
    function Host() {
      const [value, setValue] = useState(defaultApplicationSchema());
      return (
        <FormBuilder
          kind="application"
          value={value}
          onChange={(n) => {
            received++;
            setValue(structuredClone(n)); // a copy, not the same object
          }}
        />
      );
    }
    render(<Host />, { wrapper });
    const user = userEvent.setup({ delay: null });
    await user.click(screen.getByRole("button", { name: "Add section" }));
    const title = await screen.findByRole("textbox", { name: /Section title/ });
    await user.type(title, "Edu");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 450)); // the debounce fires mid-typing, the host echoes a clone
    });
    expect(received).toBeGreaterThan(0);
    await user.type(screen.getByRole("textbox", { name: /Section title/ }), "cation");
    expect(screen.getByRole("textbox", { name: /Section title/ })).toHaveValue("Education");
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled(); // history survived the echo
  });

  it("a stale echo does not drop edits that were not sent yet; a different value still loads", async () => {
    const onChange = vi.fn();
    const initial = defaultApplicationSchema();
    const ui = (value: FormSchema) => <FormBuilder kind="application" value={value} onChange={onChange} />;
    const view = render(ui(initial), { wrapper });
    const user = userEvent.setup({ delay: null });
    await user.click(screen.getByRole("button", { name: "Add section" }));
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1), { timeout: 3000 });
    const first = onChange.mock.calls[0]![0] as FormSchema;
    await user.click(screen.getByRole("button", { name: "Add section" })); // pending, not sent
    view.rerender(ui(structuredClone(first))); // stale echo of the first emission
    expect(screen.getAllByRole("textbox", { name: /Section title/ })).toHaveLength(2);
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(2), { timeout: 3000 });
    expect((onChange.mock.calls[1]![0] as FormSchema).sections).toHaveLength(3);

    // nothing pending now: a genuinely different value replaces the content
    const external: FormSchema = { ...initial, sections: [...initial.sections, { id: "sext0001", title: "External", items: [] }] };
    view.rerender(ui(external));
    expect(await screen.findByDisplayValue("External")).toBeInTheDocument();
    expect(screen.getAllByRole("textbox", { name: /Section title/ })).toHaveLength(1);
  });
});

describe("M4: focus after delete and undo", () => {
  it("Delete on a row moves focus to the next question, else the previous, else Add question", async () => {
    const h = mountBuilder({ initial: base() });
    screen.getByRole("button", { name: /Edit question: Beta/ }).focus();
    await h.user.keyboard("{Delete}");
    await waitFor(() => expect(screen.getByRole("button", { name: /Edit question: Gamma/ })).toHaveFocus());
    await h.user.keyboard("{Delete}");
    await waitFor(() => expect(screen.getByRole("button", { name: /Edit question: Alpha/ })).toHaveFocus());
    await h.user.keyboard("{Delete}");
    const skills = screen.getByDisplayValue("Skills").closest("section")!;
    await waitFor(() => expect(within(skills).getByRole("button", { name: "Add question" })).toHaveFocus());
  });

  it("deleting from the open editor focuses the neighbouring row and collapses the editor", async () => {
    const h = mountBuilder({ initial: base() });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Alpha/ }));
    await h.user.click(screen.getByRole("button", { name: "Delete question" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Edit question: Beta/ })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "Delete question" })).toBeNull();
  });

  it("deleting a section focuses its neighbour's title, else Add section", async () => {
    const h = mountBuilder({ initial: base() });
    await h.user.click(screen.getByRole("button", { name: "Delete section 3" }));
    await waitFor(() => expect(screen.getByDisplayValue("Skills")).toHaveFocus());
    await h.user.click(screen.getByRole("button", { name: "Delete section 2" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Add section" })).toHaveFocus()); // only the locked block is left
  });

  it("undo that disables the Undo button leaves focus on a usable control", async () => {
    const h = mountBuilder();
    await h.user.click(screen.getByRole("button", { name: "Add section" }));
    await h.user.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
    await waitFor(() => expect(screen.getByRole("button", { name: "Redo" })).toHaveFocus());
    await h.user.click(screen.getByRole("button", { name: "Redo" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());
  });

  it("the Undo toast restores the question and puts focus on it", async () => {
    render(<Toaster />);
    const h = mountBuilder({ initial: base() });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Beta/ }));
    await h.user.click(screen.getByRole("button", { name: "Delete question" }));
    await waitFor(() => expect(document.querySelector("[data-sonner-toast]")).not.toBeNull(), { timeout: 5000 });
    const toastUndo = Array.from(document.querySelectorAll<HTMLButtonElement>("[data-sonner-toast] button")).find((b) => b.textContent === "Undo");
    expect(toastUndo).toBeTruthy();
    await act(async () => {
      toastUndo!.click();
    });
    const schema = await emitted(h);
    expect(schema.sections[1]!.items.map((i) => i.label)).toEqual(["Alpha", "Beta", "Gamma"]);
    await waitFor(() => expect(screen.getByRole("textbox", { name: /^Question/ })).toHaveFocus());
  });
});

describe("L1-L3", () => {
  it("L1: after a keyboard drag the announcement gives the NEW position", async () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const nodes = Array.from(document.querySelectorAll("[data-sortable-node]"));
      const i = nodes.indexOf(this);
      const top = i < 0 ? 0 : i * 40;
      return { x: 0, y: top, top, left: 0, right: 200, bottom: top + (i < 0 ? 0 : 30), width: i < 0 ? 0 : 200, height: i < 0 ? 0 : 30, toJSON: () => ({}) } as DOMRect;
    });
    const h = mountBuilder({ initial: base() });
    screen.getByRole("button", { name: /Reorder question 1 of 3 in Skills: Alpha/ }).focus();
    await h.user.keyboard("[Space]");
    await act(async () => {
      await h.user.keyboard("[ArrowDown]");
    });
    await act(async () => {
      await h.user.keyboard("[Space]");
    });
    await waitFor(() => expect(document.body.textContent).toMatch(/Moved to position 2 of 3 in Skills/));
    vi.restoreAllMocks();
  });

  it("L2: changing a condition's question keeps focus on that control", async () => {
    const h = mountBuilder({ initial: base() });
    await h.user.click(screen.getByRole("button", { name: /Edit question: Gamma/ }));
    const editor = screen.getByRole("combobox", { name: "Type" }).closest("li")!;
    await h.user.click(within(editor).getByRole("button", { name: "Add a condition" }));
    const picker = screen.getByRole("combobox", { name: "Condition 1 question" });
    await h.user.selectOptions(picker, within(picker).getAllByRole("option").find((o) => o.textContent?.startsWith("Beta"))!.textContent!);
    expect(picker.isConnected).toBe(true);
    expect(screen.getByRole("combobox", { name: "Condition 1 question" })).toBe(picker);
  });

  it("L3: two builders on one page do not share a preview id", () => {
    window.localStorage.clear();
    mountBuilder({ initial: base(), renderPreview: () => <p>A</p> });
    mountBuilder({ initial: base(), renderPreview: () => <p>B</p> });
    const ids = screen.getAllByRole("complementary", { name: "Live preview" }).map((a) => a.id);
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
    expect(ids.every((id) => id && id !== "u08-preview")).toBe(true);
  });
});

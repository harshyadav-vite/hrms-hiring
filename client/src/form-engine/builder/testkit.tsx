// Shared helpers for the builder's component tests.
import { render, screen, waitFor, type RenderResult } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeProvider } from "@mui/material/styles";
import { useState } from "react";
import { ConfirmProvider } from "@/shared/components/confirm/ConfirmProvider";
import { muiTheme } from "@/theme/muiTheme";
import type { FormSchema, QuestionType } from "../schema";
import { defaultApplicationSchema, emptyChecklistSchema } from "./defaults";
import { FormBuilder, type FormBuilderProps } from "./FormBuilder";
import { BuilderListsContext, type BuilderLists } from "./lists";
import { TYPE_LABEL } from "./rules";

export interface Harness {
  latest: () => FormSchema;
  user: ReturnType<typeof userEvent.setup>;
  result: RenderResult;
}

type Extra = Partial<Omit<FormBuilderProps, "value" | "onChange" | "kind">> & {
  kind?: FormBuilderProps["kind"];
  initial?: FormSchema;
  /** Master lists the host would provide (U55); omitted = the builder runs without them. */
  lists?: BuilderLists;
};

/** Mounts a controlled FormBuilder; `latest()` is the last schema it emitted (waits are the caller's job). */
export function mountBuilder(extra: Extra = {}): Harness {
  const kind = extra.kind ?? "application";
  const initial = extra.initial ?? (kind === "checklist" ? emptyChecklistSchema() : defaultApplicationSchema());
  let latest = initial;
  const { kind: _k, initial: _i, lists, ...rest } = extra;
  void _k;
  void _i;
  function Host() {
    const [value, setValue] = useState(initial);
    return (
      <ThemeProvider theme={muiTheme}>
        <ConfirmProvider>
          <BuilderListsContext.Provider value={lists ?? null}>
            <FormBuilder
              kind={kind}
              value={value}
              onChange={(next) => {
                latest = next;
                setValue(next);
              }}
              {...rest}
            />
          </BuilderListsContext.Provider>
        </ConfirmProvider>
      </ThemeProvider>
    );
  }
  const result = render(<Host />);
  return { latest: () => latest, user: userEvent.setup({ delay: null }), result };
}

export async function emitted(h: Harness): Promise<FormSchema> {
  // onChange is debounced by 300 ms
  await new Promise((r) => setTimeout(r, 350));
  return h.latest();
}

/** Click "Add section" (or the checklist wording), type its title, return nothing. */
export async function addSectionWithTitle(h: Harness, title: string): Promise<void> {
  const before = screen.queryAllByRole("textbox", { name: /section title/i }).length;
  const button = screen.getByRole("button", { name: /^add (upload )?section$/i });
  await h.user.click(button);
  await waitFor(() => expect(screen.getAllByRole("textbox", { name: /section title/i })).toHaveLength(before + 1));
  const inputs = screen.getAllByRole("textbox", { name: /section title/i });
  const input = inputs[inputs.length - 1];
  if (!input) throw new Error("no section title");
  await h.user.click(input);
  await h.user.type(input, title);
}

/** Add a question to the section whose title field currently holds `sectionTitle`, set its type and label. */
export async function addQuestion(h: Harness, sectionTitle: string, type: QuestionType, label: string): Promise<void> {
  const titleInput = screen.getByDisplayValue(sectionTitle);
  const section = titleInput.closest("section");
  if (!section) throw new Error("section not found");
  const add = Array.from(section.querySelectorAll("button")).find((b) => /^add (question|item)$/i.test(b.textContent ?? ""));
  if (!add) throw new Error("add button not found");
  await h.user.click(add);
  const typeSelect = await screen.findByRole("combobox", { name: "Type" });
  if (typeSelect instanceof HTMLSelectElement && typeSelect.value !== type) {
    await h.user.selectOptions(typeSelect, TYPE_LABEL[type]);
  }
  const labelInput = screen.getByRole("textbox", { name: /^Question/ });
  await h.user.click(labelInput);
  await h.user.type(labelInput, label);
}

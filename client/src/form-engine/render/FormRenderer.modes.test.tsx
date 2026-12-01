import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { defaultApplicationSchema } from "../engine/defaults";
import type { AnswerMap, FormSchema } from "../schema";
import { FormRenderer, type FormRendererHandle } from "./FormRenderer";
import { DECL, RESUME, everyType, harness, q, schemaWith, setup } from "./testUtils";

vi.setConfig({ testTimeout: 30000 });

const user = () => userEvent.setup({ delay: null });

describe("FormRenderer: readonly and preview", () => {
  it("readonly shows answers as text, compensation as Hidden when hideSensitive, and is axe-clean", async () => {
    const schema = schemaWith(everyType);
    const value: AnswerMap = {
      qfullname: "Asha Rao",
      qshort01: "Ash",
      qdrop001: "ono00001",
      qmulti01: { optionId: "other", other: "Something" },
      qchecks1: ["oyes0001", "omaybe01"],
      qdate001: "2026-11-30",
      qcomp001: { amount: 600000 },
      qyesno01: true,
      qlink001: "https://www.linkedin.com/in/asha",
    };
    const { container, rerender } = renderWithProviders(
      <FormRenderer schema={schema} mode="readonly" value={value} hideSensitive />,
    );
    expect(screen.getByText("Asha Rao")).toBeInTheDocument();
    expect(screen.getByText("No")).toBeInTheDocument();
    expect(screen.getByText("Other: Something")).toBeInTheDocument();
    expect(screen.getByText("Yes, Maybe")).toBeInTheDocument();
    expect(screen.getByText("30-11-2026")).toBeInTheDocument();
    expect(screen.getByText("Hidden")).toBeInTheDocument();
    expect(screen.queryByText(/6,00,000/)).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /linkedin.com\/in\/asha/ })).toHaveAttribute(
      "rel",
      "noopener noreferrer",
    );
    expect(await axeViolations(container)).toEqual([]);
    rerender(<FormRenderer schema={schema} mode="readonly" value={value} />);
    expect(screen.getByText("₹ 6,00,000")).toBeInTheDocument();
  });

  it("readonly never turns user text into HTML or a javascript link", () => {
    const schema = schemaWith([
      q({ id: "qlink001", type: "link", label: "Link" }),
      q({ id: "qshort01", type: "short_text", label: "Note" }),
    ]);
    renderWithProviders(
      <FormRenderer
        schema={schema}
        mode="readonly"
        value={{ qlink001: "javascript:alert(1)", qshort01: "<img src=x onerror=alert(1)>" }}
      />,
    );
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("javascript:alert(1)").closest("a")).toBeNull();
  });

  it("preview renders the form, has no submit and never calls onSubmitStep", () => {
    const onSubmitStep = vi.fn();
    renderWithProviders(
      <FormRenderer
        schema={schemaWith(everyType)}
        mode="preview"
        value={{}}
        onSubmitStep={onSubmitStep}
      />,
    );
    expect(screen.getByLabelText(/^Short answer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /submit/i })).not.toBeInTheDocument();
    expect(onSubmitStep).not.toHaveBeenCalled();
  });
});

describe("FormRenderer: conditions, locks and errors", () => {
  it("a hidden question is unmounted and its answer leaves the onChange output", async () => {
    const u = user();
    const schema = schemaWith([
      q({ id: "qgate001", type: "yes_no", label: "Do you drive" }),
      q({
        id: "qlicence1",
        type: "short_text",
        label: "Licence number",
        conditions: { all: [{ questionId: "qgate001", op: "equals", value: true }] },
      }),
    ]);
    setup({ schema, initial: { qgate001: true, qlicence1: "DL-1234" } });
    expect(screen.getByLabelText(/^Licence number/)).toHaveValue("DL-1234");
    await u.click(
      within(screen.getByRole("group", { name: /^Do you drive/ })).getByRole("radio", {
        name: "No",
      }),
    );
    expect(screen.queryByLabelText(/^Licence number/)).not.toBeInTheDocument();
    expect(harness.last).toEqual({ qgate001: false });
  });

  it("a hidden section is not shown", () => {
    const schema: FormSchema = schemaWith([q({ id: "qgate001", type: "yes_no", label: "Gate" })]);
    schema.sections.push({
      id: "sgated01",
      title: "Gated section",
      conditions: { all: [{ questionId: "qgate001", op: "equals", value: true }] },
      items: [q({ id: "qingate1", type: "short_text", label: "Inside" })],
    });
    setup({ schema, initial: { qgate001: false } });
    expect(screen.queryByRole("heading", { name: "Gated section" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^Inside/)).not.toBeInTheDocument();
  });

  it("a locked question (the verified email) is read-only with a hint", () => {
    setup({
      schema: defaultApplicationSchema(DECL),
      initial: { qemail: "asha@example.com", qresume: RESUME },
      lockedIds: ["qemail"],
    });
    const email = screen.getByLabelText(/^Email address/);
    expect(email).toHaveAttribute("readonly");
    expect(email).toHaveValue("asha@example.com");
    expect(screen.getByText("This is the email address you verified.")).toBeInTheDocument();
  });

  it("server errors show under the field and in the summary, and clear when the person edits", async () => {
    const u = user();
    setup({
      schema: schemaWith(everyType),
      initial: { qresume: RESUME },
      errors: { qshort01: ["That nickname is taken."] },
    });
    const input = screen.getByLabelText(/^Short answer/);
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getAllByText(/That nickname is taken./).length).toBe(2);
    await waitFor(() => expect(document.activeElement).toBe(input));
    await u.type(input, "x");
    expect(screen.queryByText(/That nickname is taken./)).not.toBeInTheDocument();
  });

  it("shows a field error after the person leaves it, not while typing", async () => {
    const u = user();
    const schema = schemaWith([
      q({
        id: "qmail0001",
        type: "short_text",
        label: "Work email",
        validation: { format: "email" },
      }),
    ]);
    setup({ schema });
    const input = screen.getByLabelText(/^Work email/);
    await u.type(input, "bad");
    expect(input).toHaveAttribute("aria-invalid", "false");
    await u.tab();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    await u.clear(input);
    await u.type(input, "ok@example.com");
    expect(input).toHaveAttribute("aria-invalid", "false");
  });

  it("uses the author's patternMessage and min/max wording", async () => {
    const u = user();
    const schema = schemaWith([
      q({
        id: "qcode0001",
        type: "short_text",
        label: "Code",
        validation: { pattern: "^[A-Z]{3}$", patternMessage: "Three capital letters." },
      }),
      q({ id: "qage00001", type: "number", label: "Age", validation: { min: 18, max: 60 } }),
    ]);
    setup({ schema });
    await u.type(screen.getByLabelText(/^Code/), "ab");
    await u.tab();
    expect(screen.getByText("Three capital letters.")).toBeInTheDocument();
    await u.type(screen.getByLabelText(/^Age/), "10");
    await u.tab();
    expect(screen.getByText("Enter a number of 18 or more.")).toBeInTheDocument();
  });

  it("the declaration is a checkbox that must be ticked", async () => {
    const u = user();
    const ref = createRef<FormRendererHandle>();
    setup({
      schema: defaultApplicationSchema(DECL),
      handleRef: ref,
      initial: { qfullname: "A", qemail: "a@b.co", qphone: "9876543210", qresume: RESUME },
    });
    const box = screen.getByRole("checkbox", { name: new RegExp(DECL.slice(0, 15)) });
    act(() => {
      expect(ref.current?.validate()).toBe(false);
    });
    await waitFor(() => expect(box).toHaveAttribute("aria-invalid", "true"));
    await u.click(box);
    expect(harness.last.qdeclaration).toBe(true);
    act(() => {
      expect(ref.current?.validate()).toBe(true);
    });
  });
});

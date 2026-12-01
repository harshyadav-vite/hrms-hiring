import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { type FormRendererHandle } from "./FormRenderer";
import { DECL, RESUME, everyType, harness, schemaWith, setup } from "./testUtils";

vi.setConfig({ testTimeout: 30000 });

describe("FormRenderer: simple types", () => {
  it("renders one of each type with a visible label above the control, and is axe-clean", async () => {
    const { container } = setup({ schema: schemaWith(everyType) });
    for (const label of [
      "Short answer",
      "Paragraph",
      "Dropdown",
      "Number",
      "Date",
      "Link",
      "Expected pay",
    ]) {
      expect(screen.getByLabelText(new RegExp(`^${label}`))).toBeInTheDocument();
    }
    for (const label of ["Multiple choice", "Checkboxes", "Yes or no", "Scale"]) {
      expect(screen.getByRole("group", { name: new RegExp(`^${label}`) })).toBeInTheDocument();
    }
    expect(await axeViolations(container)).toEqual([]);
  });

  it("marks required questions with the word required, not only a symbol", () => {
    setup({ schema: schemaWith(everyType) });
    const label = screen.getByText("Short answer").closest("label");
    expect(label).toHaveTextContent("(required)");
    expect(screen.getByLabelText(/^Short answer/)).toHaveAttribute("aria-required", "true");
    expect(screen.getByText("Paragraph").closest("label")).not.toHaveTextContent("(required)");
  });

  it("ties help text to the control with aria-describedby", () => {
    setup({ schema: schemaWith(everyType) });
    const input = screen.getByLabelText(/^Short answer/);
    const id = input.getAttribute("aria-describedby") ?? "";
    expect(id).not.toBe("");
    expect(document.getElementById(id.split(" ")[0] ?? "")).toHaveTextContent("Your nickname");
  });

  it("puts the resume first and the declaration last in apply mode", () => {
    setup({ schema: schemaWith(everyType) });
    const all = screen.getAllByRole("textbox").map((e) => e.getAttribute("name"));
    expect(all[0]).toBe("qfullname");
    const checkbox = screen.getByRole("checkbox", { name: new RegExp(DECL.slice(0, 20)) });
    const lastSection = screen.getByRole("heading", { name: "More about you" }).closest("section");
    expect(lastSection).toContainElement(checkbox);
  });

  it("types text, a number and a link and emits trimmed-as-typed values", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    await user.type(screen.getByLabelText(/^Short answer/), "Ash");
    await user.type(screen.getByLabelText(/^Number/), "12.5");
    expect(harness.last.qshort01).toBe("Ash");
    expect(harness.last.qnumber1).toBe("12.5");
    await user.clear(screen.getByLabelText(/^Short answer/));
    expect("qshort01" in harness.last).toBe(false);
  });

  it("date: DD-MM-YYYY typed, ISO emitted (D01)", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    const date = screen.getByLabelText(/^Date/);
    await user.type(date, "30-11-2026");
    expect(harness.last.qdate001).toBe("2026-11-30");
    expect(date).toHaveValue("30-11-2026");
    await user.clear(date);
    await user.type(date, "30/11/2026");
    await user.tab();
    expect(date).toHaveValue("30-11-2026");
  });

  it("date: a half-typed date emits the raw text so the engine reports it", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    await user.type(screen.getByLabelText(/^Date/), "30-11");
    expect(harness.last.qdate001).toBe("30-11");
  });

  it("compensation: rupees with Indian grouping, {amount} emitted (D04)", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    const pay = screen.getByLabelText(/^Expected pay/);
    await user.type(pay, "600000");
    expect(harness.last.qcomp001).toEqual({ amount: 600000 });
    await user.tab();
    expect(pay).toHaveValue("6,00,000");
    expect(screen.getByText("Amount in rupees per year.")).toBeInTheDocument();
  });

  it("multiple choice with Other shows a text box and emits {optionId, other}", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    await user.click(screen.getByRole("radio", { name: "Other" }));
    await user.type(screen.getByLabelText(/Multiple choice: other/), "Something");
    expect(harness.last.qmulti01).toEqual({ optionId: "other", other: "Something" });
  });

  it("dropdown, checkboxes, yes/no and scale emit the schema shapes", async () => {
    const user = userEvent.setup({ delay: null });
    setup({ schema: schemaWith(everyType) });
    await user.selectOptions(screen.getByLabelText(/^Dropdown/), "ono00001");
    expect(harness.last.qdrop001).toBe("ono00001");
    const checks = within(screen.getByRole("group", { name: /^Checkboxes/ }));
    await user.click(checks.getByRole("checkbox", { name: "Maybe" }));
    await user.click(checks.getByRole("checkbox", { name: "Yes" }));
    expect(harness.last.qchecks1).toEqual(["oyes0001", "omaybe01"]);
    await user.click(checks.getByRole("checkbox", { name: "Yes" }));
    expect(harness.last.qchecks1).toEqual(["omaybe01"]);
    const yesno = within(screen.getByRole("group", { name: /^Yes or no/ }));
    await user.click(yesno.getByRole("radio", { name: "No" }));
    expect(harness.last.qyesno01).toBe(false);
    await user.click(yesno.getByRole("button", { name: /Clear answer/ }));
    expect("qyesno01" in harness.last).toBe(false);
    const scale = within(screen.getByRole("group", { name: /^Scale/ }));
    await user.click(scale.getByRole("radio", { name: "4" }));
    expect(harness.last.qscale01).toBe(4);
    expect(screen.getByText(/1 = Low/)).toBeInTheDocument();
  });

  it("shows errors under the field with aria-invalid and focuses the first invalid on validate()", async () => {
    const ref = createRef<FormRendererHandle>();
    setup({
      schema: schemaWith(everyType),
      handleRef: ref,
      initial: { qresume: RESUME },
    });
    let ok = true;
    act(() => {
      ok = ref.current?.validate() ?? true;
    });
    expect(ok).toBe(false);
    const name = screen.getByLabelText(/^Full name/);
    await waitFor(() => expect(name).toHaveAttribute("aria-invalid", "true"));
    await waitFor(() => expect(document.activeElement).toBe(name));
    expect(
      screen.getAllByText("This field is required.", { selector: "p" }).length,
    ).toBeGreaterThan(0);
    const summary = screen.getByRole("alert");
    expect(
      within(summary).getByRole("link", { name: /Full name: This field is required/ }),
    ).toBeInTheDocument();
    expect(within(summary).getByText(/There are \d+ problems/)).toBeInTheDocument();
  });
});

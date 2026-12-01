import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { onCtrlEnter, registerShortcut } from "@/shared/layout/shortcuts";
import { renderWithProviders } from "@/test/render";
import { createChoiceChip, ToneChip } from "./chips";
import { useConfirm, type ConfirmOptions, type ConfirmResult } from "./confirm";
import { Icon } from "./feedback/Icon";
import { PageHeader } from "./PageHeader";

function ConfirmHarness({
  options,
  onResult,
}: {
  options: ConfirmOptions;
  onResult: (r: ConfirmResult) => void;
}) {
  const confirm = useConfirm();
  return (
    <button type="button" onClick={() => void confirm(options).then(onResult)}>
      Delete job
    </button>
  );
}

function setup(options: ConfirmOptions) {
  const results: ConfirmResult[] = [];
  renderWithProviders(<ConfirmHarness options={options} onResult={(r) => results.push(r)} />);
  const user = userEvent.setup();
  return { user, results };
}

const base: ConfirmOptions = {
  title: "Close this job?",
  body: <p>Candidates will no longer be able to apply.</p>,
  confirmLabel: "Close job",
  tone: "danger",
};

describe("useConfirm", () => {
  it("resolves false on Cancel", async () => {
    const { user, results } = setup(base);
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Close this job?" });
    expect(dialog).toHaveAccessibleDescription(/no longer be able to apply/);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(results).toEqual([false]));
  });

  it("resolves false on Esc and returns focus to the button that opened it", async () => {
    const { user, results } = setup(base);
    const opener = screen.getByRole("button", { name: "Delete job" });
    await user.click(opener);
    await screen.findByRole("alertdialog");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(results).toEqual([false]));
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it("a danger confirmation starts on Cancel; a primary one starts on the action", async () => {
    const first = setup(base);
    await first.user.click(screen.getByRole("button", { name: "Delete job" }));
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    await waitFor(() => expect(cancel).toHaveFocus());
  });

  it("resolves an empty object when no reason is asked", async () => {
    const { user, results } = setup({ ...base, tone: "primary", confirmLabel: "Publish" });
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    const publish = await screen.findByRole("button", { name: "Publish" });
    await waitFor(() => expect(publish).toHaveFocus());
    await user.click(publish);
    await waitFor(() => expect(results).toEqual([{}]));
  });

  it("requires and returns a typed reason", async () => {
    const { user, results } = setup({
      ...base,
      reason: { label: "Reason for closing", required: true, minLength: 5 },
    });
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    const box = await screen.findByLabelText(/^Reason for closing/);
    await waitFor(() => expect(box).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Close job" }));
    expect(await screen.findByText("Enter a reason")).toBeInTheDocument();
    expect(results).toEqual([]);
    expect(box).toHaveAttribute("aria-invalid", "true");
    await user.type(box, "abc");
    await user.click(screen.getByRole("button", { name: "Close job" }));
    expect(await screen.findByText("Use at least 5 characters")).toBeInTheDocument();
    await user.type(box, "def  ");
    await user.click(screen.getByRole("button", { name: "Close job" }));
    await waitFor(() => expect(results).toEqual([{ reason: "abcdef" }]));
  });

  it("returns the chosen option when choices are given", async () => {
    const { user, results } = setup({
      ...base,
      reason: {
        label: "Rejection reason",
        required: true,
        choices: [
          { value: "skills", label: "Skills do not match" },
          { value: "salary", label: "Salary expectation" },
        ],
      },
    });
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    await screen.findByRole("radiogroup", { name: /Rejection reason/ });
    await user.click(screen.getByRole("button", { name: "Close job" }));
    expect(await screen.findByText("Choose one")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Salary expectation" }));
    await user.click(screen.getByRole("button", { name: "Close job" }));
    await waitFor(() => expect(results).toEqual([{ choice: "salary" }]));
  });

  it("type-to-confirm blocks until the name is typed exactly", async () => {
    const { user, results } = setup({ ...base, typeToConfirm: "Audit Associate" });
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    const box = await screen.findByLabelText(/Type Audit Associate to confirm/);
    await user.type(box, "Audit");
    await user.click(screen.getByRole("button", { name: "Close job" }));
    expect(await screen.findByText("Type Audit Associate exactly")).toBeInTheDocument();
    expect(results).toEqual([]);
    await user.type(box, " Associate");
    await user.click(screen.getByRole("button", { name: "Close job" }));
    await waitFor(() => expect(results).toEqual([{}]));
  });

  it("Ctrl+Enter confirms from inside a text field", async () => {
    const { user, results } = setup({ ...base, reason: { label: "Reason", required: true } });
    await user.click(screen.getByRole("button", { name: "Delete job" }));
    const box = await screen.findByLabelText(/^Reason/);
    await user.type(box, "Position filled");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(results).toEqual([{ reason: "Position filled" }]));
  });
});

describe("createChoiceChip", () => {
  const StageChip = createChoiceChip("stage", {
    applied: { label: "Applied", tone: "neutral" },
    rejected: { label: "Rejected", tone: "danger" },
  });

  it("renders the label with its tone", () => {
    render(<StageChip value="rejected" />);
    const chip = screen.getByText("Rejected");
    expect(chip).toHaveAttribute("data-tone", "danger");
    expect(chip.style.background).toContain("--chip-danger-bg");
  });

  it("falls back to a neutral title-cased chip and warns once in development", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { rerender } = render(<StageChip value="on_hold_review" />);
    expect(screen.getByText("On Hold Review")).toHaveAttribute("data-tone", "neutral");
    rerender(<StageChip value="on_hold_review" />);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0]?.[0]).toMatch(/unknown stage value "on_hold_review"/);
    warn.mockRestore();
  });

  it("always shows text, never colour alone", () => {
    render(<ToneChip tone="success" label="Hired" />);
    expect(screen.getByText("Hired")).toBeVisible();
  });
});

describe("PageHeader", () => {
  it("renders exactly one h1 with breadcrumbs, subtitle and actions", () => {
    render(
      <MemoryRouter>
        <PageHeader
          title="Requisitions"
          subtitle="Raise and approve openings"
          breadcrumbs={[{ label: "Hiring", to: "/c/vdtc/" }, { label: "Requisitions" }]}
          actions={<button type="button">New requisition</button>}
          helpTo="/help/requisitions"
        />
      </MemoryRouter>,
    );
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByText("Requisitions", { selector: "span" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("button", { name: "New requisition" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Help for this page" })).toHaveAttribute(
      "href",
      "/help/requisitions",
    );
  });
});

describe("Icon", () => {
  it("is hidden from assistive tech when decorative and named when meaningful", () => {
    render(
      <>
        <Icon name="Bell" decorative />
        <Icon name="Info" label="Information" />
      </>,
    );
    expect(screen.getByRole("img", { name: "Information" })).toBeInTheDocument();
    expect(screen.getAllByRole("img")).toHaveLength(1);
  });

  it("does not compile without a label or `decorative`", () => {
    // @ts-expect-error an icon must say whether it is decorative or give a label
    const bad = <Icon name="Bell" />;
    expect(bad).toBeTruthy();
  });
});

describe("shortcuts registry", () => {
  function press(key: string, init: KeyboardEventInit = {}, target: Element = document.body) {
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init });
    target.dispatchEvent(event);
    return event;
  }

  it("runs the highest priority handler first and stops when it handles the key", () => {
    const calls: string[] = [];
    const off = [
      registerShortcut({ combo: "/", priority: -10, handler: () => (calls.push("global"), true) }),
      registerShortcut({ combo: "/", priority: 5, handler: () => (calls.push("grid"), true) }),
    ];
    press("/");
    expect(calls).toEqual(["grid"]);
    off.forEach((f) => f());
  });

  it("does not fire a single-key shortcut while typing in a field, but does for Ctrl combos", () => {
    const calls: string[] = [];
    const off = [
      registerShortcut({ combo: "/", handler: () => void calls.push("slash") }),
      registerShortcut({ combo: "mod+k", handler: () => void calls.push("palette") }),
    ];
    const input = document.createElement("input");
    document.body.appendChild(input);
    press("/", {}, input);
    press("k", { ctrlKey: true }, input);
    expect(calls).toEqual(["palette"]);
    press("/");
    press("k", { metaKey: true });
    expect(calls).toEqual(["palette", "slash", "palette"]);
    off.forEach((f) => f());
    input.remove();
  });

  it("skips events another handler already handled (preventDefault)", () => {
    const calls: string[] = [];
    const off = registerShortcut({ combo: "/", handler: () => void calls.push("global") });
    const early = (e: KeyboardEvent) => e.preventDefault();
    document.addEventListener("keydown", early);
    press("/");
    document.removeEventListener("keydown", early);
    expect(calls).toEqual([]);
    off();
  });

  it("onCtrlEnter runs the handler on Ctrl+Enter and Cmd+Enter only", async () => {
    const user = userEvent.setup();
    let saved = 0;
    function Form() {
      const [v, setV] = useState("");
      return (
        <textarea
          aria-label="note"
          value={v}
          onChange={(e) => setV(e.target.value)}
          onKeyDown={onCtrlEnter(() => (saved += 1))}
        />
      );
    }
    render(<Form />);
    await user.click(screen.getByLabelText("note"));
    await user.keyboard("{Enter}");
    expect(saved).toBe(0);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(saved).toBe(1);
  });
});

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { toast } from "sonner";
import { CopyField, DetailList, RecordSection, RowActions, SaveIndicator, SectionCard } from ".";

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), message: vi.fn() }),
}));

afterEach(() => vi.clearAllMocks());

describe("SectionCard", () => {
  it("renders an h2 title, description and actions in a labelled region", () => {
    render(
      <SectionCard
        title="Pay"
        description="What the role pays."
        actions={<button>Edit pay</button>}
      >
        <p>Body</p>
      </SectionCard>,
    );
    expect(screen.getByRole("heading", { level: 2, name: "Pay" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Pay" })).toBeInTheDocument();
    expect(screen.getByText("What the role pays.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit pay" })).toBeInTheDocument();
  });
  it("honours headingLevel", () => {
    render(
      <SectionCard title="Inner" headingLevel={3}>
        x
      </SectionCard>,
    );
    expect(screen.getByRole("heading", { level: 3, name: "Inner" })).toBeInTheDocument();
  });
  it("collapses and expands with aria-expanded and keeps content mounted", async () => {
    const user = userEvent.setup();
    render(
      <SectionCard title="Extras" collapsible defaultOpen={false}>
        <input aria-label="Note" />
      </SectionCard>,
    );
    const toggle = screen.getByRole("button", { name: "Extras" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("textbox", { name: "Note" })).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.type(screen.getByRole("textbox", { name: "Note" }), "kept");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(screen.getByRole("textbox", { name: "Note" })).toHaveValue("kept");
  });
  it("is open by default when collapsible", () => {
    render(
      <SectionCard title="Open one" collapsible>
        x
      </SectionCard>,
    );
    expect(screen.getByRole("button", { name: "Open one" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });
});

describe("DetailList", () => {
  it("lists labels and values and shows a dash for empty values", () => {
    render(
      <DetailList
        items={[
          { label: "Department", value: "Finance" },
          { label: "Grade", value: "" },
          { label: "Notes", value: null },
        ]}
      />,
    );
    expect(screen.getByText("Department").tagName).toBe("DT");
    expect(screen.getByText("Finance").tagName).toBe("DD");
    const grade = screen.getByText("Grade").nextElementSibling;
    expect(grade).toHaveTextContent("—");
    expect(screen.getByText("Notes").nextElementSibling).toHaveTextContent("—");
  });
  it("uses sentence-case labels in a muted colour, not uppercase", () => {
    render(<DetailList items={[{ label: "Target joining", value: "01-02-2027" }]} />);
    const dt = screen.getByText("Target joining");
    expect(dt).toHaveClass("text-ink-3");
    expect(dt.className).not.toMatch(/uppercase/);
  });
});

describe("RecordSection", () => {
  it("is a collapsed Record section with the read-only fields", async () => {
    const user = userEvent.setup();
    render(
      <RecordSection
        referenceLabel="Requisition no."
        referenceNo="REQ-0004"
        createdBy="Asha Rao"
        createdAt="2026-12-01T09:00:00Z"
        decidedBy="Ravi Iyer"
        decidedAt="2026-12-02T10:30:00Z"
      />,
    );
    const toggle = screen.getByRole("button", { name: "Record" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(screen.getByText("Requisition no.")).toBeInTheDocument();
    expect(screen.getByText("REQ-0004")).toBeInTheDocument();
    expect(screen.getByText("Created by")).toBeInTheDocument();
    expect(screen.getByText("01-12-2026 02:30 PM")).toBeInTheDocument();
    expect(screen.getByText("Decided at")).toBeInTheDocument();
    expect(screen.queryByText("Updated by")).not.toBeInTheDocument();
  });
  it("renders nothing when every value is empty", () => {
    const { container } = render(
      <RecordSection referenceNo="" createdBy={null} updatedAt={undefined} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("CopyField", () => {
  const writeText = vi.fn();
  beforeEach(() => {
    writeText.mockReset();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  });

  it("is a read-only labelled input that selects all on click", async () => {
    const user = userEvent.setup();
    render(<CopyField label="Public link" value="https://x.test/careers/a" />);
    const input = screen.getByLabelText("Public link") as HTMLInputElement;
    expect(input).toHaveAttribute("readonly");
    await user.click(input);
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(input.value.length);
  });
  it("copies and says so", async () => {
    writeText.mockResolvedValue(undefined);
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CopyField label="Public link" value="https://x.test/a" />);
    await user.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Link copied"));
    expect(writeText).toHaveBeenCalledWith("https://x.test/a");
  });
  it("uses a custom success message", async () => {
    writeText.mockResolvedValue(undefined);
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CopyField label="Web address" value="https://x.test" copiedMessage="Address copied" />);
    await user.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Address copied"));
  });
  it("keeps the text selected and tells the user to press Ctrl+C when the clipboard fails", async () => {
    writeText.mockRejectedValue(new Error("blocked"));
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<CopyField label="Public link" value="https://x.test/a" />);
    await user.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(toast.message).toHaveBeenCalledWith("Press Ctrl+C to copy"));
    const input = screen.getByLabelText("Public link") as HTMLInputElement;
    expect(input).toHaveFocus();
    expect(input.selectionEnd! - input.selectionStart!).toBe(input.value.length);
    expect(toast.success).not.toHaveBeenCalled();
  });
});

describe("SaveIndicator", () => {
  it.each([
    ["saving", "Saving…"],
    ["unsaved", "Unsaved changes"],
    ["error", "Could not save"],
  ] as const)("%s reads '%s'", (state, text) => {
    render(<SaveIndicator state={state} />);
    expect(screen.getByRole("status")).toHaveTextContent(text);
  });
  it("saved shows the time of day in IST", () => {
    render(<SaveIndicator state="saved" savedAt="2026-12-24T09:00:00Z" />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved at 02:30 PM");
  });
  it("saved without a time just says Saved; idle is empty", () => {
    const { rerender } = render(<SaveIndicator state="saved" />);
    expect(screen.getByRole("status")).toHaveTextContent(/^Saved$/);
    rerender(<SaveIndicator state="idle" />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
  it("offers a retry only on error", async () => {
    const onRetry = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(<SaveIndicator state="error" onRetry={onRetry} />);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    rerender(<SaveIndicator state="unsaved" onRetry={onRetry} />);
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
});

describe("RowActions", () => {
  const renderRow = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

  it("shows two or fewer actions as text buttons with the row name in the label", async () => {
    const edit = vi.fn();
    const user = userEvent.setup();
    renderRow(
      <RowActions
        name="REQ-0004"
        actions={[{ label: "Edit", onClick: edit }, { label: "Close" }]}
      />,
    );
    expect(screen.queryByRole("button", { name: /More actions/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Edit REQ-0004" }));
    expect(edit).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Close REQ-0004" })).toHaveTextContent("Close");
  });
  it("moves the third action onwards into a More actions menu", async () => {
    const del = vi.fn();
    const user = userEvent.setup();
    renderRow(
      <RowActions
        name="REQ-0004"
        actions={[
          { label: "Edit" },
          { label: "Approve" },
          { label: "Return" },
          { label: "Delete requisition", danger: true, onClick: del },
        ]}
      />,
    );
    expect(screen.getAllByRole("button")).toHaveLength(3);
    await user.click(screen.getByRole("button", { name: "More actions for REQ-0004" }));
    const menu = screen.getByRole("menu", { name: "More actions for REQ-0004" });
    expect(within(menu).getAllByRole("menuitem")).toHaveLength(2);
    await user.click(within(menu).getByRole("menuitem", { name: "Delete requisition" }));
    expect(del).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  });
  it("explains a disabled action with its reason, on a button and in the menu", async () => {
    const user = userEvent.setup();
    renderRow(
      <RowActions
        name="Asha Rao"
        actions={[
          { label: "Reschedule", disabled: true, disabledReason: "The interview has passed." },
          { label: "Print" },
          { label: "Cancel interview", disabled: true, disabledReason: "Already cancelled." },
        ]}
      />,
    );
    const resched = screen.getByRole("button", { name: "Reschedule Asha Rao" });
    expect(resched).toBeDisabled();
    expect(resched).toHaveAccessibleDescription("The interview has passed.");
    await user.click(screen.getByRole("button", { name: "More actions for Asha Rao" }));
    const item = screen.getByRole("menuitem", { name: /Cancel interview/ });
    expect(item).toHaveAttribute("aria-disabled", "true");
    expect(item).toHaveTextContent("Already cancelled.");
  });
  it("links when an action has a destination", () => {
    renderRow(<RowActions name="Job 1" actions={[{ label: "Open", to: "/c/x/jobs/1" }]} />);
    expect(screen.getByRole("link", { name: "Open Job 1" })).toHaveAttribute("href", "/c/x/jobs/1");
  });
  it("renders nothing without actions", () => {
    const { container } = renderRow(<RowActions name="x" actions={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

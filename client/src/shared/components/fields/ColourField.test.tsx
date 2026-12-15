import { zodResolver } from "@hookform/resolvers/zod";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { axeViolations } from "@/test/axe";
import { ColourField } from ".";

const schema = z.object({
  primary: z.string().regex(/^#[0-9A-Fa-f]{6}$/, "Use six digits, for example #1B2A4A"),
});
type Values = z.infer<typeof schema>;

function Harness({ initial = "#1B2A4A" }: { initial?: string }) {
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { primary: initial },
    mode: "onChange",
  });
  return (
    <form noValidate>
      <ColourField<Values>
        control={form.control}
        name="primary"
        label="Primary colour"
        required
        hint="Hex, for example #1B2A4A"
      />
      <button type="button">After</button>
    </form>
  );
}

const text = () => screen.getByLabelText(/^Primary colour/);
const swatch = () => screen.getByLabelText("Pick primary colour") as HTMLInputElement;

describe("ColourField", () => {
  it("starts with the swatch on the saved colour", () => {
    render(<Harness />);
    expect(text()).toHaveValue("#1B2A4A");
    expect(swatch()).toHaveValue("#1b2a4a");
  });

  it("writes an upper-case hex into the text box when a colour is picked", () => {
    render(<Harness />);
    fireEvent.change(swatch(), { target: { value: "#e8692e" } });
    expect(text()).toHaveValue("#E8692E");
    expect(swatch()).toHaveValue("#e8692e");
  });

  it("stores a typed hex upper-case and drops pasted spaces", async () => {
    const u = userEvent.setup({ delay: null });
    render(<Harness />);
    await u.clear(text());
    await u.type(text(), "#00ff0a");
    expect(text()).toHaveValue("#00FF0A");
    await u.clear(text());
    await u.click(text());
    await u.paste("  #1b2a4a ");
    expect(text()).toHaveValue("#1B2A4A");
    expect(swatch()).toHaveValue("#1b2a4a");
  });

  it("announces the contrast line politely", () => {
    render(<Harness />);
    expect(screen.getByText(/Text on this colour/)).toHaveAttribute("aria-live", "polite");
  });

  it("moves the swatch when a valid hex is typed", async () => {
    const u = userEvent.setup({ delay: null });
    render(<Harness />);
    await u.clear(text());
    await u.type(text(), "#00ff00");
    expect(swatch()).toHaveValue("#00ff00");
  });

  it("keeps the swatch on the last valid colour and shows the error while the text is invalid", async () => {
    const u = userEvent.setup({ delay: null });
    render(<Harness />);
    await u.clear(text());
    await u.type(text(), "#12");
    expect(swatch()).toHaveValue("#1b2a4a");
    expect(await screen.findByText("Use six digits, for example #1B2A4A")).toBeInTheDocument();
    expect(text()).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByText(/Text on this colour/)).toBeNull();
  });

  it("says which text colour reads best and its contrast", () => {
    const { unmount } = render(<Harness initial="#1B2A4A" />);
    expect(
      screen.getByText(/Text on this colour: white, contrast \d+\.\d:1\./),
    ).toBeInTheDocument();
    expect(text().getAttribute("aria-describedby")).toContain("contrast");
    unmount();
    render(<Harness initial="#FFFF00" />);
    expect(screen.getByText(/Text on this colour: dark, contrast \d+\.\d:1\./)).toBeInTheDocument();
  });

  it("warns when no text colour reaches 4.5:1", () => {
    render(<Harness initial="#808080" />);
    expect(screen.getByText(/Too low to read comfortably/)).toBeInTheDocument();
  });

  it("puts the swatch in the tab order right before the text box", async () => {
    const u = userEvent.setup({ delay: null });
    render(<Harness />);
    await u.tab();
    expect(swatch()).toHaveFocus();
    await u.tab();
    expect(text()).toHaveFocus();
    await u.tab();
    expect(screen.getByRole("button", { name: "After" })).toHaveFocus();
  });

  it("has no accessibility violations, valid or invalid", async () => {
    const u = userEvent.setup({ delay: null });
    const { container } = render(<Harness />);
    expect(await axeViolations(container)).toEqual([]);
    await u.clear(text());
    await u.type(text(), "zz");
    await screen.findByText("Use six digits, for example #1B2A4A");
    expect(await axeViolations(container)).toEqual([]);
  });
});

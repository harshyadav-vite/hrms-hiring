import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { ConfirmProvider, useConfirm, type ConfirmResult } from "@/shared/components/confirm";
import { axeViolations } from "@/test/axe";
import { ReasonPicker } from "./ReasonPicker";

function Harness({
  options,
  initial = "",
  maxLength,
  error,
}: {
  options?: string[];
  initial?: string;
  maxLength?: number;
  error?: string;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <ReasonPicker
        label="Reason"
        options={options}
        value={value}
        onChange={setValue}
        maxLength={maxLength}
        error={error}
        required
      />
      <output data-testid="value">{value}</output>
    </>
  );
}

describe("ReasonPicker", () => {
  it("with no options it is a plain text box", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.queryByRole("combobox")).toBeNull();
    await user.type(screen.getByLabelText(/^Reason/), "Own words");
    expect(screen.getByTestId("value")).toHaveTextContent("Own words");
  });

  it("choosing a list label sets that text; Other shows a text box", async () => {
    const user = userEvent.setup();
    render(<Harness options={["Role on hold", "Budget cut"]} />);
    expect(screen.queryByLabelText(/^Your reason/)).toBeNull();
    await user.selectOptions(screen.getByLabelText(/^Reason/), "Budget cut");
    expect(screen.getByTestId("value")).toHaveTextContent("Budget cut");
    await user.selectOptions(screen.getByLabelText(/^Reason/), "Other (type it)");
    expect(screen.getByTestId("value")).toHaveTextContent("");
    await user.type(screen.getByLabelText(/^Your reason/), "Something else");
    expect(screen.getByTestId("value")).toHaveTextContent("Something else");
    await user.selectOptions(screen.getByLabelText(/^Reason/), "Role on hold");
    expect(screen.queryByLabelText(/^Your reason/)).toBeNull();
    expect(screen.getByTestId("value")).toHaveTextContent("Role on hold");
  });

  it("starting with text that is not on the list opens Other with that text", () => {
    render(<Harness options={["A"]} initial="Typed before" />);
    expect(screen.getByLabelText(/^Your reason/)).toHaveValue("Typed before");
  });

  it("text typed before the list arrives stays visible in Other mode when it loads", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Harness />);
    await user.type(screen.getByLabelText(/^Reason/), "Fire drill");
    rerender(<Harness options={["A", "B"]} />);
    expect(screen.getByLabelText(/^Your reason/)).toHaveValue("Fire drill");
    expect(screen.getByTestId("value")).toHaveTextContent("Fire drill");
    expect(screen.getByRole("combobox")).toHaveDisplayValue("Other (type it)");
  });

  it("a list label that is literally __other__ or Other is an ordinary option", async () => {
    const user = userEvent.setup();
    render(<Harness options={["__other__", "Other"]} />);
    await user.selectOptions(screen.getByLabelText(/^Reason/), "Other");
    expect(screen.getByTestId("value")).toHaveTextContent("Other");
    expect(screen.queryByLabelText(/^Your reason/)).toBeNull();
    await user.selectOptions(screen.getByLabelText(/^Reason/), "__other__");
    expect(screen.getByTestId("value")).toHaveTextContent("__other__");
    expect(screen.queryByLabelText(/^Your reason/)).toBeNull();
  });

  it("stops typing at the limit and shows the count", async () => {
    const user = userEvent.setup();
    render(<Harness maxLength={10} />);
    await user.type(screen.getByLabelText(/^Reason/), "0123456789abc");
    expect(screen.getByTestId("value")).toHaveTextContent("0123456789");
    expect(screen.getByText("10 / 10")).toBeInTheDocument();
  });

  it("labels are plain text, never markup", () => {
    render(<Harness options={["<b>bold</b>"]} />);
    expect(screen.getByRole("option", { name: "<b>bold</b>" })).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });

  it("has no serious axe issues with a list, in Other mode and with an error", async () => {
    const { container } = render(
      <Harness options={["A", "B"]} initial="typed" error="Enter a reason" />,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

function ConfirmHarness({ options }: { options?: string[] }) {
  const confirm = useConfirm();
  const [result, setResult] = useState<ConfirmResult | null>(null);
  return (
    <>
      <button
        onClick={async () =>
          setResult(
            await confirm({
              title: "Withdraw the offer",
              body: "Sure?",
              confirmLabel: "Withdraw",
              reason: { label: "Reason", required: true, minLength: 1, options },
            }),
          )
        }
      >
        open
      </button>
      <output data-testid="result">{JSON.stringify(result)}</output>
    </>
  );
}

describe("ConfirmProvider reason options and maxLength", () => {
  it("returns the picked list label as the reason", async () => {
    const user = userEvent.setup();
    render(
      <ConfirmProvider>
        <ConfirmHarness options={["Role on hold"]} />
      </ConfirmProvider>,
    );
    await user.click(screen.getByText("open"));
    await user.click(screen.getByRole("button", { name: "Withdraw" }));
    expect(await screen.findByText("Choose a reason or type one")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/^Reason/), "Role on hold");
    await user.click(screen.getByRole("button", { name: "Withdraw" }));
    expect(await screen.findByTestId("result")).toHaveTextContent('{"reason":"Role on hold"}');
  });

  it("without options it still takes free text and caps it at 500", async () => {
    const user = userEvent.setup();
    render(
      <ConfirmProvider>
        <ConfirmHarness />
      </ConfirmProvider>,
    );
    await user.click(screen.getByText("open"));
    const box = screen.getByLabelText(/^Reason/);
    expect(box).toHaveAttribute("maxlength", "500");
    await user.click(box);
    await user.paste("hello");
    await user.click(screen.getByRole("button", { name: "Withdraw" }));
    expect(await screen.findByTestId("result")).toHaveTextContent('{"reason":"hello"}');
  });
});

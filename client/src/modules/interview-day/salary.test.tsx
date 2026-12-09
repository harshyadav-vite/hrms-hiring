import { screen, waitFor, within } from "@testing-library/react";
import { useQueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { interviewKeys, type DecisionRow } from "@/api/hooks/interviews";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { DecisionForm } from "./components/DecisionForm";
import { SalaryTab } from "./components/SalaryTab";
import { makePacket, mockDecisionPost, mockSalaryGet, mockSalaryPost } from "./testData";

vi.setConfig({ testTimeout: 30_000 });

const me = makeMe({
  companies: [makeCompany({ permissions: ["interviews.view", "salary.view"] })],
});
const opts = {
  route: "/c/vdtc/interviews/iv-1/packet",
  path: "/c/:company/interviews/:id/packet",
  me,
};

const entry = (over: Record<string, unknown> = {}) => ({
  id: "s-1",
  amount: 600000,
  basis: "per_annum",
  note: "Joining bonus agreed verbally",
  interviewId: "iv-1",
  roundNo: 1,
  forwardedBy: "Asha Verma",
  forwardedAt: "2026-12-20T08:00:00Z",
  correctionReason: "",
  isLatest: true,
  ...over,
});

function qualifiedRow(): DecisionRow {
  return {
    id: "d-0",
    interviewId: "iv-1",
    roundNo: 1,
    roundName: "Technical",
    decision: "qualified",
    score: 7.5,
    panelPresent: [{ id: "u1", name: "Asha Verma" }],
    note: "",
    decidedBy: { id: "u1", name: "Asha Verma" },
    decidedAt: "2026-12-20T07:00:00Z",
    changeReason: "",
    supersedesId: null,
    isLatest: true,
  };
}

describe("salary fields on the decision form", () => {
  it("shows them only for a Qualified decision, and only to a panel member who took part", async () => {
    const user = userEvent.setup();
    const first = renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: true })} />,
      opts,
    );
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    expect(screen.queryByRole("group", { name: /Negotiated salary/ })).toBeNull();
    first.unmount();
    renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({ canDecide: true, canForwardSalary: true })}
      />,
      opts,
    );
    expect(screen.queryByRole("group", { name: /Negotiated salary/ })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "On hold" }));
    expect(screen.queryByRole("group", { name: /Negotiated salary/ })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    expect(screen.getByRole("group", { name: /Negotiated salary/ })).toBeVisible();
  });

  it("saves the decision first, then forwards the salary typed with Indian grouping as whole rupees", async () => {
    const decisions = mockDecisionPost();
    const salary = mockSalaryPost();
    const user = userEvent.setup();
    renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({ canDecide: true, canForwardSalary: true })}
      />,
      opts,
    );
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    await user.type(screen.getByRole("textbox", { name: /Score/ }), "8");
    const save = screen.getByRole("button", { name: "Save decision" });
    await user.type(screen.getByRole("textbox", { name: /Amount/ }), "6,00,000");
    await waitFor(() => expect(save).toBeDisabled()); // the basis is still missing
    await user.selectOptions(screen.getByRole("combobox", { name: /Counted as/ }), "per_annum");
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(salary).toHaveLength(1));
    expect(decisions).toHaveLength(1);
    expect(salary[0]?.url).toBe("/api/v1/c/vdtc/interviews/iv-1/negotiated-salary");
    expect(salary[0]?.body).toEqual({ amount: 600000, basis: "per_annum" });
  });

  it("without an amount, only the decision is saved", async () => {
    const decisions = mockDecisionPost();
    const salary = mockSalaryPost();
    const user = userEvent.setup();
    renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({ canDecide: true, canForwardSalary: true })}
      />,
      opts,
    );
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    await user.type(screen.getByRole("textbox", { name: /Score/ }), "8");
    await user.click(screen.getByRole("button", { name: "Save decision" }));
    await waitFor(() => expect(decisions).toHaveLength(1));
    expect(salary).toHaveLength(0);
  });

  it("an unchanged decision sends only the salary, and a second figure needs a reason", async () => {
    const decisions = mockDecisionPost();
    const salary = mockSalaryPost();
    const user = userEvent.setup();
    renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({
          canDecide: true,
          canForwardSalary: true,
          decisions: [qualifiedRow()],
          salaryForwarded: { forwardedAt: "2026-12-20T08:00:00Z", forwardedBy: "Asha Verma" },
        })}
      />,
      opts,
    );
    expect(screen.getByTestId("salary-already")).toBeVisible();
    const save = screen.getByRole("button", { name: "Save change" });
    expect(save).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: /Amount/ }), "650000");
    await user.selectOptions(screen.getByRole("combobox", { name: /Counted as/ }), "per_annum");
    await waitFor(() => expect(save).toBeDisabled()); // the correction reason is missing
    await user.type(screen.getByRole("textbox", { name: /Reason for the correction/ }), "Revised");
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(salary).toHaveLength(1));
    expect(decisions).toHaveLength(0);
    expect(salary[0]?.body).toEqual({
      amount: 650000,
      basis: "per_annum",
      correctionReason: "Revised",
    });
  });

  it("has no accessibility violations with the salary fields open", async () => {
    const user = userEvent.setup();
    const { container } = renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({ canDecide: true, canForwardSalary: true })}
      />,
      opts,
    );
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("SalaryTab", () => {
  it("is masked and reads nothing until Reveal, then logs one read per reveal", async () => {
    const counter = mockSalaryGet([entry()]);
    const user = userEvent.setup();
    renderWithProviders(<SalaryTab company="vdtc" applicationId="app-1" />, opts);
    expect(screen.getByLabelText("Salary hidden")).toBeVisible();
    expect(screen.queryByText(/6,00,000/)).toBeNull();
    expect(counter.calls).toBe(0);
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    const list = await screen.findByRole("list", { name: "Forwarded salaries" });
    expect(within(list).getByText("₹ 6,00,000")).toBeVisible();
    expect(within(list).getByText("Per annum")).toBeVisible();
    expect(within(list).getByText(/Joining bonus/)).toBeVisible();
    expect(within(list).getByText("Current")).toBeVisible();
    expect(counter.calls).toBe(1);
    await user.click(screen.getByRole("button", { name: "Hide salary" }));
    expect(screen.queryByText(/6,00,000/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    await screen.findByRole("list", { name: "Forwarded salaries" });
    expect(counter.calls).toBe(2);
  });

  it("shows corrections newest first with their reasons, and an empty state", async () => {
    mockSalaryGet([
      entry({ id: "s-2", amount: 650000, correctionReason: "Revised after talks" }),
      entry({ id: "s-1", isLatest: false }),
    ]);
    const user = userEvent.setup();
    const first = renderWithProviders(<SalaryTab company="vdtc" applicationId="app-1" />, opts);
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    const items = within(
      await screen.findByRole("list", { name: "Forwarded salaries" }),
    ).getAllByRole("listitem");
    expect(within(items[0]!).getByText("₹ 6,50,000")).toBeVisible();
    expect(within(items[0]!).getByText(/Revised after talks/)).toBeVisible();
    expect(within(items[1]!).getByText("₹ 6,00,000")).toBeVisible();
    first.unmount();
    mockSalaryGet([]);
    renderWithProviders(<SalaryTab company="vdtc" applicationId="app-2" />, opts);
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    expect(await screen.findByText("No salary has been forwarded yet.")).toBeVisible();
  });

  it("has no accessibility violations, masked or revealed", async () => {
    mockSalaryGet([entry()]);
    const user = userEvent.setup();
    const { container } = renderWithProviders(
      <SalaryTab company="vdtc" applicationId="app-1" />,
      opts,
    );
    expect(await axeViolations(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    await screen.findByRole("list", { name: "Forwarded salaries" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

function BroadInvalidate({ company }: { company: string }) {
  const qc = useQueryClient();
  return (
    <button
      type="button"
      onClick={() => void qc.invalidateQueries({ queryKey: interviewKeys.all(company) })}
    >
      Invalidate interviews
    </button>
  );
}

describe("the revealed figure and unrelated mutations", () => {
  it("is not read again when the interviews queries are invalidated", async () => {
    const counter = mockSalaryGet([entry()]);
    const user = userEvent.setup();
    renderWithProviders(
      <>
        <SalaryTab company="vdtc" applicationId="app-1" />
        <BroadInvalidate company="vdtc" />
      </>,
      opts,
    );
    await user.click(screen.getByRole("button", { name: "Reveal salary" }));
    await screen.findByRole("list", { name: "Forwarded salaries" });
    expect(counter.calls).toBe(1);
    await user.click(screen.getByRole("button", { name: "Invalidate interviews" }));
    await new Promise((r) => setTimeout(r, 150));
    expect(counter.calls).toBe(1);
    expect(screen.getByText("₹ 6,00,000")).toBeVisible();
  });
});

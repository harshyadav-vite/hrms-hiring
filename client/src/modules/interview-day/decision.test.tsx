import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { DecisionRow } from "@/api/hooks/interviews";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { DecisionForm } from "./components/DecisionForm";
import { DecisionHistory } from "./components/DecisionHistory";
import { applicantTabs } from "./applicantTabs";
import { decisionSchema, scoreProblem } from "./schemas";
import { makePacket, mockDecisionPost } from "./testData";

vi.setConfig({ testTimeout: 30_000 });

const me = makeMe({ companies: [makeCompany({ permissions: ["interviews.view"] })] });
const opts = {
  route: "/c/vdtc/interviews/iv-1/packet",
  path: "/c/:company/interviews/:id/packet",
  me,
};

function row(id: string, over: Partial<DecisionRow> = {}): DecisionRow {
  return {
    id,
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
    isLatest: false,
    ...over,
  };
}

describe("scoreProblem", () => {
  it("requires a number with one decimal at most, from 0 to the job maximum", () => {
    expect(scoreProblem("", 10)).toMatch(/Enter/);
    expect(scoreProblem("  ", 10)).toMatch(/Enter/);
    expect(scoreProblem("abc", 10)).toMatch(/one decimal/);
    expect(scoreProblem("7.55", 10)).toMatch(/one decimal/);
    expect(scoreProblem("-1", 10)).toMatch(/one decimal/);
    expect(scoreProblem("10.5", 10)).toMatch(/0 to 10/);
    expect(scoreProblem("11", 10)).toMatch(/0 to 10/);
    for (const ok of ["0", "7", "7.5", "10", "10.0"]) expect(scoreProblem(ok, 10)).toBeNull();
  });
});

describe("decisionSchema", () => {
  const base = {
    decision: "qualified",
    score: "7.5",
    panelPresentIds: ["u1"],
    note: "",
    changeReason: "",
    salaryAmount: null,
    salaryBasis: "",
    salaryNote: "",
    salaryCorrectionReason: "",
  };
  const current = {
    decision: "qualified",
    score: "7.5",
    note: "",
    panelPresentIds: ["u1"],
  };
  it("needs the recorder among the people present (H12) and at least one", () => {
    const schema = decisionSchema(10, "u1", null);
    expect(schema.safeParse(base).success).toBe(true);
    expect(schema.safeParse({ ...base, panelPresentIds: [] }).success).toBe(false);
    expect(schema.safeParse({ ...base, panelPresentIds: ["u-2"] }).success).toBe(false);
    expect(schema.safeParse({ ...base, decision: "" }).success).toBe(false);
  });
  it("needs a reason only for a real change, and refuses a repeat", () => {
    const schema = decisionSchema(10, "u1", current);
    expect(schema.safeParse(base).success).toBe(false); // nothing changed
    expect(schema.safeParse({ ...base, score: "6" }).success).toBe(false); // no reason
    expect(schema.safeParse({ ...base, score: "6", changeReason: "Rethought" }).success).toBe(true);
    expect(schema.safeParse({ ...base, score: "7.50" }).success).toBe(false); // same number
  });
  it("needs a basis with a salary, and a reason when a salary was forwarded already", () => {
    const withAmount = { ...base, salaryAmount: 600000 };
    expect(decisionSchema(10, "u1", null).safeParse(withAmount).success).toBe(false);
    const ok = { ...withAmount, salaryBasis: "per_annum" };
    expect(decisionSchema(10, "u1", null).safeParse(ok).success).toBe(true);
    expect(decisionSchema(10, "u1", null, true).safeParse(ok).success).toBe(false);
    expect(
      decisionSchema(10, "u1", null, true).safeParse({ ...ok, salaryCorrectionReason: "Revised" })
        .success,
    ).toBe(true);
    // the salary alone can be sent on an unchanged decision
    expect(decisionSchema(10, "u1", current).safeParse(ok).success).toBe(true);
  });
});

describe("DecisionForm", () => {
  it("keeps Save disabled until a decision and a valid score are filled, then posts once", async () => {
    const log = mockDecisionPost();
    const user = userEvent.setup();
    renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: true })} />,
      opts,
    );
    const save = screen.getByRole("button", { name: "Save decision" });
    expect(save).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Qualified" }));
    expect(save).toBeDisabled(); // still no score
    const score = screen.getByRole("textbox", { name: /Score/ });
    await user.type(score, "11");
    expect(save).toBeDisabled(); // above the scale
    await user.clear(score);
    await user.type(score, "7.5");
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(log).toHaveLength(1));
    expect(log[0]?.url).toBe("/api/v1/c/vdtc/interviews/iv-1/decision");
    expect(log[0]?.body).toEqual({ decision: "qualified", score: 7.5, panelPresentIds: ["u1"] });
  });

  it("ticks the recorder by default, who cannot be unticked, and shows the scale", () => {
    renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: true })} />,
      opts,
    );
    const group = screen.getByRole("group", { name: /Panel present/ });
    const mine = within(group).getByRole("checkbox", { name: "Asha Verma (you)" });
    expect(mine).toBeChecked();
    expect(mine).toBeDisabled();
    expect(within(group).getByRole("checkbox", { name: "Omar Other" })).not.toBeChecked();
    expect(screen.getByRole("textbox", { name: /Score \(out of 10.0\)/ })).toBeVisible();
  });

  it("saves with Ctrl+Enter", async () => {
    const log = mockDecisionPost();
    const user = userEvent.setup();
    renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: true })} />,
      opts,
    );
    await user.click(screen.getByRole("radio", { name: "On hold" }));
    await user.type(screen.getByRole("textbox", { name: /Score/ }), "5");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(log).toHaveLength(1));
    expect(log[0]?.body).toMatchObject({ decision: "on_hold", score: 5 });
  });

  it("a change asks for a reason and starts from the current entry", async () => {
    const log = mockDecisionPost();
    const user = userEvent.setup();
    const packet = makePacket({ canDecide: true, decisions: [row("d-0", { isLatest: true })] });
    renderWithProviders(<DecisionForm company="vdtc" packet={packet} />, opts);
    const save = screen.getByRole("button", { name: "Save change" });
    expect(save).toBeDisabled(); // needs a reason
    await user.click(screen.getByRole("radio", { name: "Not qualified" }));
    await user.type(
      screen.getByRole("textbox", { name: /Reason for the change/ }),
      "Weak case study",
    );
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(log).toHaveLength(1));
    expect(log[0]?.body).toMatchObject({
      decision: "not_qualified",
      score: 7.5,
      changeReason: "Weak case study",
    });
  });

  it("shows why it is locked instead of a form, and nothing for viewers who cannot decide", () => {
    const first = renderWithProviders(
      <DecisionForm
        company="vdtc"
        packet={makePacket({
          canDecide: false,
          decideBlockedReason: "Documents have been requested, so decisions are locked.",
        })}
      />,
      opts,
    );
    expect(screen.getByText(/decisions are locked/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /Save/ })).toBeNull();
    first.unmount();
    const { container } = renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: false })} />,
      opts,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderWithProviders(
      <DecisionForm company="vdtc" packet={makePacket({ canDecide: true })} />,
      opts,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("decision history and the drawer tab", () => {
  it("lists entries newest first with the current one marked and the reason for a change", () => {
    renderWithProviders(
      <DecisionHistory
        scoreMax={10}
        decisions={[
          row("d-0"),
          row("d-1", {
            decision: "not_qualified",
            score: 4,
            changeReason: "Weak case study",
            isLatest: true,
          }),
        ]}
      />,
    );
    const items = within(screen.getByRole("list", { name: "Decision history" })).getAllByRole(
      "listitem",
    );
    expect(within(items[0]!).getByText("Not qualified")).toBeVisible();
    expect(within(items[0]!).getByText("Current")).toBeVisible();
    expect(within(items[0]!).getByText(/Weak case study/)).toBeVisible();
    expect(within(items[1]!).getByText("Qualified")).toBeVisible();
    expect(within(items[0]!).getByText("4.0 out of 10.0")).toBeVisible();
  });

  it("registers the decisions tab", () => {
    expect(applicantTabs.map((t) => [t.id, t.order, t.permission])).toEqual([
      ["decisions", 60, "interviews.view"],
      ["salary", 120, "salary.view"],
    ]);
  });

  it("leaves only On hold when the candidate was absent or not marked yet (H07)", () => {
    const base = makePacket({ canDecide: true });
    for (const attendance of ["absent", null] as const) {
      const packet = {
        ...base,
        interview: base.interview ? { ...base.interview, attendance } : null,
      };
      const { unmount } = renderWithProviders(
        <DecisionForm company="vdtc" packet={packet} />,
        opts,
      );
      expect(screen.getByTestId("attendance-gate")).toBeVisible();
      expect(screen.getByRole("radio", { name: "Qualified" })).toBeDisabled();
      expect(screen.getByRole("radio", { name: "Not qualified" })).toBeDisabled();
      expect(screen.getByRole("radio", { name: "On hold" })).toBeEnabled();
      unmount();
    }
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { applicantTabs } from "./applicantTabs";
import { ScoreTab } from "./components/ScoreTab";
import ScoreGridPage from "./pages/ScoreGridPage";
import { marksProblem, marksToNumber } from "./schemas";
import {
  SCORE_PERMISSIONS,
  makeGrid,
  makeGridRow,
  makeResult,
  makeTab,
  mockGrid,
} from "./testData";

vi.setConfig({ testTimeout: 30_000 });

const me = (permissions = SCORE_PERMISSIONS) =>
  makeMe({ companies: [makeCompany({ permissions })] });
const gridOpts = {
  route: "/c/vdtc/interviews/day/batch-1/scores",
  path: "/c/:company/interviews/day/:batchId/scores",
};

describe("marks rules", () => {
  it("accepts 0..max with one decimal and refuses the rest", () => {
    expect(marksProblem("7.5", 50)).toBeNull();
    expect(marksProblem("50", 50)).toBeNull();
    expect(marksProblem("0", 50)).toBeNull();
    expect(marksProblem("50.1", 50)).toMatch(/more than 50/);
    expect(marksProblem("7.55", 50)).toMatch(/one decimal/);
    expect(marksProblem("7,5", 50)).toMatch(/one decimal/);
    expect(marksProblem("-1", 50)).toMatch(/one decimal/);
    expect(marksProblem("", 50)).toMatch(/Enter/);
    expect(marksToNumber("7.5")).toBe(7.5);
    expect(marksToNumber("7.55")).toBeNull();
  });
});

describe("registration", () => {
  it("registers the assessment tab at order 50", () => {
    expect(applicantTabs.map((t) => [t.id, t.order])).toEqual([["assessment", 50]]);
  });
});

describe("ScoreGridPage", () => {
  it("shows the max marks, Enter moves down the marks column and Ctrl+Enter saves only changed rows", async () => {
    const log = mockGrid(makeGrid([makeGridRow(1), makeGridRow(2), makeGridRow(3)]));
    renderWithProviders(<ScoreGridPage />, { ...gridOpts, me: me() });
    const user = userEvent.setup();
    const first = await screen.findByRole("textbox", { name: "Marks for Candidate 1" });
    expect(screen.getAllByText("/ 50.0")).toHaveLength(3);
    await user.type(first, "41.5");
    await user.keyboard("{Enter}");
    expect(screen.getByRole("textbox", { name: "Marks for Candidate 2" })).toHaveFocus();
    await user.keyboard("{Enter}"); // row 2 left empty: not a change
    expect(screen.getByRole("textbox", { name: "Marks for Candidate 3" })).toHaveFocus();
    await user.keyboard("18");
    await user.selectOptions(screen.getByLabelText("Test set for Candidate 1"), "Set A");
    await user.selectOptions(screen.getByLabelText("Test set for Candidate 3"), "Set B");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(log).toHaveLength(1));
    const rows = (log[0]?.body as { rows: Record<string, unknown>[] }).rows;
    expect(rows).toEqual([
      expect.objectContaining({
        applicationId: "app-1",
        attended: true,
        marks: 41.5,
        setLabel: "Set A",
      }),
      expect.objectContaining({ applicationId: "app-3", marks: 18, setLabel: "Set B" }),
    ]);
  });

  it("does not send a mark above the maximum and shows the error in the cell", async () => {
    const log = mockGrid(makeGrid([makeGridRow(1)]));
    renderWithProviders(<ScoreGridPage />, { ...gridOpts, me: me() });
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: "Marks for Candidate 1" }), "51");
    await user.selectOptions(screen.getByLabelText("Test set for Candidate 1"), "Set A");
    await user.click(screen.getByRole("button", { name: /Save 1 row/ }));
    expect(await screen.findByText("Cannot be more than 50")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Marks for Candidate 1" })).toBeInvalid();
    expect(log).toHaveLength(0);
  });

  it("puts a server error beside the cell it belongs to", async () => {
    mockGrid(makeGrid([makeGridRow(1), makeGridRow(2)]), (rows) => ({
      succeeded: 1,
      failed: 1,
      results: [
        { id: rows[0]?.applicationId, ok: true },
        {
          id: rows[1]?.applicationId,
          ok: false,
          code: "VALIDATION_ERROR",
          detail: "Please correct the highlighted fields.",
          fieldErrors: { marks: ["Marks cannot be more than 50.0."] },
        },
      ],
    }));
    renderWithProviders(<ScoreGridPage />, { ...gridOpts, me: me() });
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: "Marks for Candidate 1" }), "10");
    await user.selectOptions(screen.getByLabelText("Test set for Candidate 1"), "Set A");
    await user.type(screen.getByRole("textbox", { name: "Marks for Candidate 2" }), "20");
    await user.selectOptions(screen.getByLabelText("Test set for Candidate 2"), "Set A");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(await screen.findByText("Marks cannot be more than 50.0.")).toBeInTheDocument();
  });

  it("locks a saved score until Correct is pressed, then asks for a reason", async () => {
    const log = mockGrid(
      makeGrid([makeGridRow(1, { result: makeResult({ marks: 32.5, revision: 1 }) })]),
    );
    renderWithProviders(<ScoreGridPage />, { ...gridOpts, me: me() });
    const user = userEvent.setup();
    const marks = await screen.findByRole("textbox", { name: "Marks for Candidate 1" });
    expect(marks).toBeDisabled();
    expect(marks).toHaveValue("32.5");
    await user.click(screen.getByRole("button", { name: "Correct the score of Candidate 1" }));
    const editable = screen.getByRole("textbox", { name: "Marks for Candidate 1" });
    await user.clear(editable);
    await user.type(editable, "36");
    await user.click(screen.getByRole("button", { name: /Save 1 row/ }));
    expect(await screen.findByText("Give a reason for the correction")).toBeInTheDocument();
    expect(log).toHaveLength(0);
    await user.type(
      screen.getByRole("textbox", { name: "Reason for correcting Candidate 1" }),
      "Last page added",
    );
    await user.click(screen.getByRole("button", { name: /Save 1 row/ }));
    await waitFor(() => expect(log).toHaveLength(1));
    expect((log[0]?.body as { rows: unknown[] }).rows[0]).toEqual(
      expect.objectContaining({
        applicationId: "app-1",
        marks: 36,
        correctionReason: "Last page added",
        expectedRevision: 1,
      }),
    );
  });

  it("is read-only without assessments.score and has no axe violations", async () => {
    mockGrid(makeGrid([makeGridRow(1)], { canScore: false }));
    const { container } = renderWithProviders(<ScoreGridPage />, {
      ...gridOpts,
      me: me(["assessments.view"]),
    });
    expect(await screen.findByRole("textbox", { name: "Marks for Candidate 1" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Save/ })).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("warns when the job has no test set", async () => {
    mockGrid(makeGrid([makeGridRow(1)], { hasTestSet: false, maxMarks: null, setLabels: [] }));
    renderWithProviders(<ScoreGridPage />, { ...gridOpts, me: me() });
    expect(await screen.findByText(/no test set yet/)).toBeInTheDocument();
  });
});

describe("ScoreTab", () => {
  const url = "*/api/v1/c/vdtc/applications/app-1/assessment-result";
  const opts = { route: "/c/vdtc/applicants", path: "/c/:company/applicants", me: me() };

  it("shows the score against the maximum and the pass mark, with the history", async () => {
    const newest = makeResult({
      id: "r2",
      marks: 36,
      revision: 2,
      correctionReason: "Last page added",
      isCurrent: true,
    });
    const oldest = makeResult({ id: "r1", marks: 32.5, isCurrent: false });
    server.use(
      http.get(url, () =>
        HttpResponse.json(makeTab({ result: newest, history: [newest, oldest] })),
      ),
    );
    renderWithProviders(
      <ScoreTab company="vdtc" applicationId="app-1" candidateName="Candidate 1" />,
      opts,
    );
    expect(await screen.findByText("36.0")).toBeInTheDocument();
    expect(screen.getByText(/Pass mark 20.0/)).toBeInTheDocument();
    const history = screen.getByRole("region", { name: "Score history" });
    expect(within(history).getAllByRole("listitem")).toHaveLength(2);
    expect(within(history).getByText(/Correction: Last page added/)).toBeInTheDocument();
  });

  it("hides the correction button from a viewer who cannot score", async () => {
    server.use(
      http.get(url, () =>
        HttpResponse.json(
          makeTab({ canScore: false, result: makeResult(), history: [makeResult()] }),
        ),
      ),
    );
    renderWithProviders(
      <ScoreTab company="vdtc" applicationId="app-1" candidateName="Candidate 1" />,
      opts,
    );
    expect(await screen.findByText("32.5")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /score/i })).not.toBeInTheDocument();
  });

  it("says so when the viewer has no access", async () => {
    server.use(
      http.get(url, () =>
        HttpResponse.json(
          { code: "NOT_FOUND", title: "Not found", detail: "x", traceId: "t" },
          { status: 404 },
        ),
      ),
    );
    renderWithProviders(
      <ScoreTab company="vdtc" applicationId="app-1" candidateName="Candidate 1" />,
      opts,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(/do not have access/);
  });
});

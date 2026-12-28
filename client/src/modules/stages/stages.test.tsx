import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { axeViolations } from "@/test/axe";
import type { ApplicationRow, BoardPayload } from "@/api/hooks/applications";
import type { StageRow, TemplateRow } from "@/api/hooks/stages";
import { applyMove, dropTarget, menuTargets } from "@/modules/pipeline/kanban/boardModel";
import { makeRow } from "@/modules/pipeline/testData";
import { TemplateEditorDialog } from "./components/TemplateEditorDialog";
import StagesPage from "./pages/StagesPage";
import { addEntry, moveEntry, removeEntry, sameEntries, validateEntries } from "./templateModel";

vi.setConfig({ testTimeout: 20_000 });

const A = "custom:00000000-0000-7000-8000-00000000000a";
const B = "custom:00000000-0000-7000-8000-00000000000b";

const stage = (over: Partial<StageRow> = {}): StageRow => ({
  id: "0000000a",
  key: A,
  name: "Phone screen",
  candidateLabel: "Under review",
  position: 0,
  active: true,
  openApplications: 2,
  templates: 1,
  createdAt: "2026-11-30T09:00:00Z",
  updatedAt: "2026-11-30T09:00:00Z",
  ...over,
});

const template = (over: Partial<TemplateRow> = {}): TemplateRow => ({
  id: "t1",
  name: "Standard",
  isDefault: true,
  entries: ["applied", A, "screening", "shortlisted"],
  jobsUsing: 3,
  createdAt: "2026-11-30T09:00:00Z",
  updatedAt: "2026-11-30T09:00:00Z",
  ...over,
});

const page = (results: unknown[]) =>
  HttpResponse.json({ results, nextCursor: null, prevCursor: null, count: results.length });

function mockApi(stages: StageRow[], templates: TemplateRow[]) {
  server.use(
    http.get("*/api/v1/c/vdtc/stages", () => page(stages)),
    http.get("*/api/v1/c/vdtc/stage-templates", () => page(templates)),
  );
}

const me = () => makeMe({ companies: [makeCompany({ permissions: ["stages.manage"] })] });

describe("templateModel", () => {
  it("accepts the core order with custom stages anywhere after Applied", () => {
    expect(validateEntries(["applied", "screening", "shortlisted"])).toEqual([]);
    expect(validateEntries(["applied", A, "screening", B, "shortlisted", "custom:x"])).toEqual([]);
  });

  it("refuses Applied anywhere but first and a changed core order", () => {
    expect(validateEntries(["screening", "applied", "shortlisted"])).toEqual([
      "Applied must stay first.",
      "Applied, Screening and Shortlisted must stay in this order.",
    ]);
    expect(validateEntries(["applied", "shortlisted", "screening"])).toEqual([
      "Applied, Screening and Shortlisted must stay in this order.",
    ]);
    expect(validateEntries([A, "applied", "screening", "shortlisted"])).toContain(
      "Applied must stay first.",
    );
  });

  it("moves, adds and removes entries (core stages cannot be removed)", () => {
    const base = ["applied", "screening", "shortlisted"];
    expect(moveEntry(base, 2, 0)).toEqual(["shortlisted", "applied", "screening"]);
    expect(moveEntry(base, 0, 99)).toEqual(["screening", "shortlisted", "applied"]);
    expect(moveEntry(base, 1, 1)).toBe(base);
    expect(addEntry(base, A)).toEqual([...base, A]);
    expect(addEntry([...base, A], A)).toEqual([...base, A]);
    expect(addEntry(base, "interview")).toBe(base);
    expect(removeEntry([...base, A], A)).toEqual(base);
    expect(removeEntry(base, "screening")).toBe(base);
    expect(sameEntries(base, [...base])).toBe(true);
  });
});

describe("TemplateEditorDialog", () => {
  const renderEditor = (tpl?: TemplateRow) => {
    mockApi([stage(), stage({ id: "0000000b", key: B, name: "Assignment" })], []);
    return renderWithProviders(
      <TemplateEditorDialog company="vdtc" template={tpl} open onClose={() => undefined} />,
      { me: me(), route: "/c/vdtc/settings/stages", path: "/c/:company/settings/stages" },
    );
  };

  it("lists the stages in order and moves one with the keyboard-reachable buttons", async () => {
    const user = userEvent.setup();
    renderEditor(template());
    const list = await screen.findByRole("list", { name: "Stages in this template" });
    const labels = () =>
      within(list)
        .getAllByRole("listitem")
        .map((li) => li.querySelector("span.flex-1")?.textContent);
    await waitFor(() =>
      expect(labels()).toEqual(["Applied", "Phone screen", "Screening", "Shortlisted"]),
    );
    await user.click(screen.getByRole("button", { name: "Move Phone screen down" }));
    expect(labels()).toEqual(["Applied", "Screening", "Phone screen", "Shortlisted"]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("shows validation messages and blocks Save when a core stage is moved out of order", async () => {
    const user = userEvent.setup();
    renderEditor(template());
    await screen.findByRole("list", { name: "Stages in this template" });
    await user.click(screen.getByRole("button", { name: "Move Screening up" }));
    await user.click(screen.getByRole("button", { name: "Move Screening up" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Applied must stay first.");
    expect(alert).toHaveTextContent("must stay in this order");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Move Screening down" }));
    await user.click(screen.getByRole("button", { name: "Move Screening down" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("adds a custom stage from the picker and saves the ordered keys", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post("*/api/v1/c/vdtc/stage-templates", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(template({ id: "t9", name: "New", isDefault: false }), {
          status: 201,
        });
      }),
    );
    renderEditor();
    await screen.findByRole("list", { name: "Stages in this template" });
    await waitFor(() => expect(screen.getByLabelText("Add a custom stage")).toBeEnabled());
    await user.selectOptions(screen.getByLabelText("Add a custom stage"), "Assignment");
    await user.type(screen.getByLabelText(/^Template name/), "Fast track");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({
      name: "Fast track",
      entries: ["applied", "screening", "shortlisted", B],
      isDefault: false,
    });
  });

  it("requires a name and shows a server conflict on the name", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/c/vdtc/stage-templates", () =>
        problem(409, "CONFLICT", "", {
          fieldErrors: { name: ["A template with this name already exists."] },
        }),
      ),
    );
    renderEditor();
    await screen.findByRole("list", { name: "Stages in this template" });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Enter a name for the template")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^Template name/), "Standard");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText("A template with this name already exists."),
    ).toBeInTheDocument();
  });
});

describe("StagesPage", () => {
  it("lists stages and templates with their stage order and has no axe violations", async () => {
    mockApi([stage()], [template()]);
    const { container } = renderWithProviders(<StagesPage />, {
      me: me(),
      route: "/c/vdtc/settings/stages",
      path: "/c/:company/settings/stages",
    });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Pipeline stages" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("Applied → Phone screen → Screening → Shortlisted"),
    ).toBeInTheDocument();
    expect((await screen.findAllByText("Phone screen")).length).toBeGreaterThan(0);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("hints to add the stage to a template when the company has no default template", async () => {
    mockApi([stage()], []);
    renderWithProviders(<StagesPage />, {
      me: me(),
      route: "/c/vdtc/settings/stages",
      path: "/c/:company/settings/stages",
    });
    expect(
      await screen.findByText(
        "No template is the default yet, so new stages reach no job. Mark a template below as the default.",
      ),
    ).toBeInTheDocument();
  });

  it("shows no hint when a default template exists", async () => {
    mockApi([stage()], [template()]);
    renderWithProviders(<StagesPage />, {
      me: me(),
      route: "/c/vdtc/settings/stages",
      path: "/c/:company/settings/stages",
    });
    await screen.findByText("Applied → Phone screen → Screening → Shortlisted");
    expect(screen.queryByText(/so jobs can use it/)).not.toBeInTheDocument();
  });

  it("opens the new stage dialog and shows the server's duplicate-name error", async () => {
    const user = userEvent.setup();
    mockApi([], []);
    server.use(
      http.post("*/api/v1/c/vdtc/stages", () =>
        problem(409, "CONFLICT", "", {
          fieldErrors: { name: ["A stage with this name already exists."] },
        }),
      ),
    );
    renderWithProviders(<StagesPage />, {
      me: me(),
      route: "/c/vdtc/settings/stages",
      path: "/c/:company/settings/stages",
    });
    await user.click(await screen.findByRole("button", { name: "New stage" }));
    const dialog = await screen.findByRole("dialog", { name: "New stage" });
    await waitFor(() => expect(within(dialog).getByLabelText(/^Stage name/)).toHaveFocus(), {
      timeout: 8000,
    });
    expect(within(dialog).getByLabelText(/^What the candidate sees/)).toHaveValue("Under review");
    await user.type(within(dialog).getByLabelText(/^Stage name/), "Phone screen");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("A stage with this name already exists."),
    ).toBeInTheDocument();
  });
});

describe("kanban columns with custom stages (H02)", () => {
  const column = (
    stage: string,
    label: string,
    movable: boolean,
    cards: ApplicationRow[] = [],
  ) => ({
    stage,
    label,
    movable,
    count: cards.length,
    hasMore: false,
    cards,
  });
  const card = makeRow(1, { stage: "applied", stageLabel: "Applied" });
  const board: BoardPayload = {
    job: { id: "j1", title: "Auditor", state: "published" },
    columns: [
      column("applied", "Applied", true, [card]),
      column(A, "Phone screen", true),
      column("screening", "Screening", true),
      column("shortlisted", "Shortlisted", true),
      column("interview", "Interview", false),
      column("hired", "Hired", false),
    ],
    closed: [],
  };

  it("keeps the template's column order and lets a card drop on a custom column", () => {
    expect(board.columns.map((c) => c.stage)).toEqual([
      "applied",
      A,
      "screening",
      "shortlisted",
      "interview",
      "hired",
    ]);
    expect(dropTarget(board, card.id, A)).toBe(A);
    const moved = applyMove(board, card.id, A);
    expect(moved.columns.find((c) => c.stage === A)?.cards).toHaveLength(1);
    expect(moved.columns.find((c) => c.stage === "applied")?.count).toBe(0);
  });

  it("refuses a drop on the read-only columns and offers custom columns in the menu", () => {
    expect(dropTarget(board, card.id, "interview")).toBeNull();
    expect(dropTarget(board, card.id, "hired")).toBeNull();
    expect(menuTargets(board, card.id).map((c) => c.stage)).toEqual([
      A,
      "screening",
      "shortlisted",
    ]);
  });
});

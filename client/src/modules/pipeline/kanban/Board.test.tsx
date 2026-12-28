import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { useBoard, type BoardColumn, type BoardPayload } from "@/api/hooks/applications";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { applicantActions } from "../applicantActions";
import { ALL_PERMISSIONS, makeRow, mockPipeline } from "../testData";
import { Board } from "./Board";
import { applyMove, canDrag, dropTarget, menuTargets, revertMove } from "./boardModel";

vi.setConfig({ testTimeout: 30_000 });

function column(
  stage: string,
  label: string,
  movable: boolean,
  cards = [] as BoardColumn["cards"],
) {
  return { stage, label, movable, count: cards.length, hasMore: false, cards };
}

function makeBoard(): BoardPayload {
  return {
    job: { id: "job-1", title: "Audit Associate", state: "published" },
    columns: [
      column("applied", "Applied", true, [makeRow(1)]),
      column("screening", "Screening", true, [
        makeRow(2, { stage: "screening", stageLabel: "Screening" }),
      ]),
      column("shortlisted", "Shortlisted", true),
      column("interview", "Interview", false, [
        makeRow(3, { stage: "interview", stageLabel: "Interview" }),
      ]),
      column("hired", "Hired", false),
    ],
    closed: [{ stage: "rejected", label: "Rejected", count: 4 }],
  };
}

describe("board rules (H02)", () => {
  it("allows a drop only between the movable columns", () => {
    const board = makeBoard();
    expect(dropTarget(board, "app-1", "screening")).toBe("screening");
    expect(dropTarget(board, "app-1", "shortlisted")).toBe("shortlisted");
    expect(dropTarget(board, "app-1", "interview")).toBeNull(); // not a manual target
    expect(dropTarget(board, "app-1", "hired")).toBeNull();
    expect(dropTarget(board, "app-1", "applied")).toBeNull(); // same column
    expect(dropTarget(board, "app-3", "screening")).toBeNull(); // cannot be dragged out of Interview
    expect(dropTarget(board, "nope", "screening")).toBeNull();
  });

  it("does not let a user without the move key, or a closed card, be dragged", () => {
    const board = makeBoard();
    const applied = board.columns[0] as BoardColumn;
    expect(canDrag(applied, makeRow(1, { can: { ...makeRow(1).can, move: false } }))).toBe(false);
    expect(canDrag(applied, makeRow(1, { isOpen: false }))).toBe(false);
  });

  it("offers the other movable columns in the card menu, none for read-only cards", () => {
    const board = makeBoard();
    expect(menuTargets(board, "app-1").map((c) => c.stage)).toEqual(["screening", "shortlisted"]);
    expect(menuTargets(board, "app-3")).toEqual([]);
  });

  it("applyMove shifts the card and the counts, and leaves the original untouched", () => {
    const board = makeBoard();
    const next = applyMove(board, "app-1", "shortlisted");
    expect(next.columns.map((c) => c.count)).toEqual([0, 1, 1, 1, 0]);
    expect(next.columns[2]?.cards[0]).toMatchObject({
      id: "app-1",
      stage: "shortlisted",
      stageLabel: "Shortlisted",
    });
    expect(board.columns[0]?.cards).toHaveLength(1);
  });
});

describe("revertMove (L3)", () => {
  it("puts back only the failed card and leaves another optimistic move alone", () => {
    const start = makeBoard();
    const both = applyMove(applyMove(start, "app-1", "shortlisted"), "app-2", "shortlisted");
    const reverted = revertMove(both, "app-1", "applied", "shortlisted");
    const stage = (b: BoardPayload, id: string) =>
      b.columns.find((c) => c.cards.some((x) => x.id === id))?.stage;
    expect(stage(reverted, "app-1")).toBe("applied");
    expect(stage(reverted, "app-2")).toBe("shortlisted"); // still where it was dropped
    expect(reverted.columns.map((c) => c.count)).toEqual([1, 0, 1, 1, 0]);
  });

  it("does nothing when the card is no longer in the column it was moved to", () => {
    const board = makeBoard();
    expect(revertMove(board, "app-1", "applied", "shortlisted")).toBe(board);
  });
});

/** The board as the job page mounts it: the payload from `useBoard`, then `Board`. */
function BoardHarness() {
  const query = useBoard("vdtc", "job-1");
  return query.data ? (
    <Board company="vdtc" jobId="job-1" board={query.data} actions={applicantActions} />
  ) : null;
}

function setup(board = makeBoard()) {
  const log = mockPipeline([]);
  server.use(http.get("*/api/v1/c/vdtc/applications/board/:jobId", () => HttpResponse.json(board)));
  const me = makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] });
  renderWithProviders(<BoardHarness />, {
    me,
    route: "/c/vdtc/jobs/job-1/board",
    path: "/c/:company/jobs/:id/board",
  });
  return log;
}

describe("Board", () => {
  it("shows the movable and the read-only columns with counts, and a drag handle only where allowed", async () => {
    setup();
    const applied = await screen.findByRole("region", { name: /Applied/ });
    expect(applied).toHaveAttribute("data-droppable", "true");
    expect(
      within(applied).getByRole("button", { name: "Drag VDTC-AUD-2026-0001" }),
    ).toBeInTheDocument();
    const interview = screen.getByRole("region", { name: /Interview/ });
    expect(interview).toHaveAttribute("data-droppable", "false");
    expect(within(interview).getByText("Read-only")).toBeInTheDocument();
    expect(within(interview).queryByRole("button", { name: /Drag/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Rejected: 4/)).toBeInTheDocument();
  });

  it("shows a Workman onboarding step after Hired as under development, with no drop target (U78)", async () => {
    setup({
      ...makeBoard(),
      postHireSteps: [
        { key: "workman_onboarding", label: "Workman onboarding", status: "under_development" },
      ],
    });
    const regions = await screen.findAllByRole("region");
    const step = regions[regions.length - 1] as HTMLElement;
    expect(step).toHaveAccessibleName(/Workman onboarding/);
    expect(step).toHaveAttribute("data-droppable", "false");
    expect(within(step).getAllByText("Under development").length).toBeGreaterThan(0);
    expect(within(step).queryByRole("listitem")).not.toBeInTheDocument();
    expect(regions[regions.length - 2]).toHaveAccessibleName(/Hired/);
  });

  it("shows no step after Hired for a standard pipeline", async () => {
    setup();
    await screen.findByRole("region", { name: /Hired/ });
    expect(screen.queryByText("Under development")).not.toBeInTheDocument();
  });

  it("keyboard move through the card menu calls the API once and updates the board", async () => {
    const log = setup();
    let current = makeBoard();
    server.use(
      http.get("*/api/v1/c/vdtc/applications/board/:jobId", () => HttpResponse.json(current)),
      http.post("*/api/v1/c/vdtc/applications/app-1/move", () => {
        current = applyMove(current, "app-1", "shortlisted");
        log.posts.push({
          url: "/api/v1/c/vdtc/applications/app-1/move",
          body: { toStage: "shortlisted" },
        });
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    const applied = await screen.findByRole("region", { name: /Applied/ });
    await user.click(
      within(applied).getByRole("button", { name: "More actions for VDTC-AUD-2026-0001" }),
    );
    await user.click(await screen.findByRole("menuitem", { name: "Move to Shortlisted" }));
    await waitFor(() => expect(log.posts).toHaveLength(1));
    expect(log.posts[0]).toMatchObject({
      url: "/api/v1/c/vdtc/applications/app-1/move",
      body: { toStage: "shortlisted" },
    });
    const shortlisted = screen.getByRole("region", { name: /Shortlisted/ });
    expect(await within(shortlisted).findByText("Candidate 1")).toBeInTheDocument();
  });

  it("cancels in-flight board fetches before it writes the optimistic move", async () => {
    setup();
    const order: string[] = [];
    const cancelOriginal = QueryClient.prototype.cancelQueries;
    const setOriginal = QueryClient.prototype.setQueryData;
    const cancel = vi.spyOn(QueryClient.prototype, "cancelQueries").mockImplementation(function (
      this: QueryClient,
      ...args
    ) {
      order.push("cancel");
      return cancelOriginal.apply(this, args);
    });
    const setData = vi.spyOn(QueryClient.prototype, "setQueryData").mockImplementation(function (
      this: QueryClient,
      ...args
    ) {
      order.push("write");
      return setOriginal.apply(this, args as never);
    });
    const user = userEvent.setup();
    const applied = await screen.findByRole("region", { name: /Applied/ });
    await user.click(
      within(applied).getByRole("button", { name: "More actions for VDTC-AUD-2026-0001" }),
    );
    await user.click(await screen.findByRole("menuitem", { name: "Move to Screening" }));
    await waitFor(() => expect(order).toContain("write"));
    expect(order.indexOf("cancel")).toBeLessThan(order.indexOf("write"));
    cancel.mockRestore();
    setData.mockRestore();
  });

  it("rolls the card back and says why when the server refuses the move", async () => {
    setup();
    server.use(
      http.post("*/api/v1/c/vdtc/applications/app-1/move", () =>
        HttpResponse.json(
          { code: "STAGE_TRANSITION_NOT_ALLOWED", title: "Not allowed", detail: "No." },
          { status: 409 },
        ),
      ),
    );
    const user = userEvent.setup();
    const applied = await screen.findByRole("region", { name: /Applied/ });
    await user.click(
      within(applied).getByRole("button", { name: "More actions for VDTC-AUD-2026-0001" }),
    );
    await user.click(await screen.findByRole("menuitem", { name: "Move to Screening" }));
    await waitFor(() =>
      expect(
        screen
          .getAllByRole("status")
          .map((n) => n.textContent)
          .join(" "),
      ).toContain("could not be moved"),
    );
    expect(
      within(screen.getByRole("region", { name: /Applied/ })).getByText("Candidate 1"),
    ).toBeInTheDocument();
  });

  it("the card menu of a read-only card has no move items", async () => {
    setup();
    const user = userEvent.setup();
    const interview = await screen.findByRole("region", { name: /Interview/ });
    await user.click(
      within(interview).getByRole("button", { name: "More actions for VDTC-AUD-2026-0003" }),
    );
    expect(screen.queryByRole("menuitem", { name: /Move to/ })).not.toBeInTheDocument();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import type { BulkResult, Selection } from "../bulk/types";
import { DataTable } from "./DataTable";
import { columns, makeRows, mockList, type Applicant } from "./fixtures";
import type { BulkAction, DataTableProps } from "./types";

const writeSheet = vi.fn();
vi.mock("@/shared/utils/sheet", async (orig) => ({
  ...(await orig<typeof import("@/shared/utils/sheet")>()),
  writeSheet: (...a: unknown[]) => writeSheet(...a),
}));
const toastMessage = vi.fn();
vi.mock("sonner", () => ({
  toast: { message: (...a: unknown[]) => toastMessage(...a), error: vi.fn(), success: vi.fn() },
}));

const selectionSize = (sel: Selection) => (sel.mode === "ids" ? sel.ids.length : sel.count);

function action(over: Partial<BulkAction<Applicant>> = {}): BulkAction<Applicant> {
  return {
    id: "reject",
    label: "Reject",
    confirm: (n) => `Reject ${n} applications? This cannot be undone from this screen.`,
    run: vi.fn(async (sel: Selection): Promise<BulkResult> => ({
      succeeded: sel.mode === "ids" ? sel.ids.length : sel.count,
      failed: 0,
      results: [],
    })),
    ...over,
  };
}

function setup(over: Partial<DataTableProps<Applicant>> = {}, route = "/c/vdtc/things") {
  return renderWithProviders(
    <DataTable<Applicant>
      id="applicants"
      endpoint="/applications"
      columns={columns}
      getRowId={(r) => r.id}
      getRowLabel={(r) => `Select application ${r.number}`}
      searchPlaceholder="Search applicants"
      emptyMessage={{
        noData: "No applications yet",
        noMatch: "No applications match your filters",
      }}
      selectable
      {...over}
    />,
    { route },
  );
}

beforeEach(() => {
  window.localStorage.clear();
  writeSheet.mockClear();
  toastMessage.mockClear();
});

describe("selection", () => {
  it("labels each checkbox with its row and toggles with Space", async () => {
    mockList("applications", () => ({ results: makeRows(3), count: 3 }));
    setup({ bulkActions: [action()] });
    const user = userEvent.setup();
    const box = await screen.findByRole("checkbox", {
      name: "Select application VDTC-AUD-2026-0002",
    });
    await user.click(box);
    expect(box).toBeChecked();
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[1]).toHaveAttribute("aria-selected", "true");
    rows[0]?.focus();
    await user.keyboard(" ");
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await user.keyboard(" ");
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByText("1 selected")).toBeNull();
  });

  it("two-step select-all sends the filter, not ids", async () => {
    mockList("applications", () => ({ results: makeRows(3), count: 1432, nextCursor: "n1" }));
    const a = action();
    setup({ bulkActions: [a] }, "/c/vdtc/things?applicants.status=applied");
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.type(screen.getByRole("searchbox"), "ra");
    await screen.findByRole("list", { name: "Active filters" });
    await waitFor(() => expect(screen.getByText(/Search:/)).toBeInTheDocument());
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    expect(screen.getByText("3 selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Select all 1,432 matching" }));
    expect(screen.getByText(/1,432 selected \(all matching/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reject" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Reject 1432 applications?");
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(a.run).toHaveBeenCalledTimes(1));
    const sel = vi.mocked(a.run as NonNullable<typeof a.run>).mock.calls[0]?.[0];
    expect(sel).toEqual({
      mode: "filter",
      filter: { status: "applied", search: "ra" },
      count: 1432,
    });
  });

  it("keeps the selection across pages", async () => {
    mockList("applications", (url) =>
      url.searchParams.get("cursor") === "n1"
        ? { results: makeRows(2, 50), count: 52, prevCursor: "p1" }
        : { results: makeRows(2), count: 52, nextCursor: "n1" },
    );
    const a = action();
    setup({ bulkActions: [a] });
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Candidate 51");
    await user.click(
      screen.getByRole("checkbox", { name: "Select application VDTC-AUD-2026-0051" }),
    );
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Reject" }),
    );
    await waitFor(() => expect(a.run).toHaveBeenCalled());
    expect(vi.mocked(a.run as NonNullable<typeof a.run>).mock.calls[0]?.[0]).toEqual({
      mode: "ids",
      ids: ["id-1", "id-51"],
    });
  });

  it("clears the selection with a toast when a filter changes", async () => {
    mockList("applications", () => ({ results: makeRows(2), count: 2 }));
    setup({ bulkActions: [action()] });
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox"), "zz");
    await waitFor(() =>
      expect(toastMessage).toHaveBeenCalledWith("Selection cleared because the filters changed."),
    );
    expect(screen.queryByText("1 selected")).toBeNull();
  });
});

describe("bulk actions", () => {
  it("shows partial failure with reasons and downloads the failures as CSV", async () => {
    mockList("applications", () => ({ results: makeRows(3), count: 3 }));
    const a = action({
      run: vi.fn(async () => ({
        succeeded: 1,
        failed: 2,
        results: [
          { id: "id-1", ok: true },
          { id: "id-2", ok: false, code: "STATE_NOT_ALLOWED", detail: "Already rejected" },
          { id: "id-3", ok: false, code: "FORBIDDEN", detail: "Not your department" },
        ],
      })),
    });
    setup({ bulkActions: [a] });
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Reject" }),
    );

    const result = await screen.findByRole("dialog", { name: /Reject: 1 succeeded, 2 failed/ });
    expect(within(result).getByRole("heading", { level: 2 })).toHaveFocus();
    expect(result).toHaveTextContent("2 rows were not processed");
    const table = within(result).getByRole("table");
    expect(within(table).getByText("Already rejected")).toBeInTheDocument();
    expect(within(table).getByText("FORBIDDEN")).toBeInTheDocument();
    expect(within(table).queryByText("id-1")).toBeNull();

    await user.click(within(result).getByRole("button", { name: "Download failures as CSV" }));
    expect(writeSheet).toHaveBeenCalledTimes(1);
    const [rows, , filename] = writeSheet.mock.calls[0] as [
      Array<Record<string, string>>,
      unknown,
      string,
    ];
    expect(rows.map((r) => r.id)).toEqual(["id-2", "id-3"]);
    expect(filename).toBe("Reject_failures.csv");
    expect(await axeViolations(result)).toEqual([]);

    await user.click(within(result).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText("3 selected")).toBeNull();
  });

  it("sends exactly one request on a double click, with one idempotency key", async () => {
    mockList("applications", () => ({ results: makeRows(2), count: 2 }));
    let release: (r: BulkResult) => void = () => {};
    const run = vi.fn(
      (sel: Selection, opts?: { idempotencyKey: string }) =>
        new Promise<BulkResult>((resolve) => {
          void sel;
          void opts;
          release = resolve;
        }),
    );
    setup({ bulkActions: [action({ run })] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Select all rows on this page" }));
    await user.dblClick(screen.getByRole("button", { name: "Reject" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(run).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(run.mock.calls[0]?.[1]?.idempotencyKey).toMatch(/^[0-9a-f-]{36}$/);
    // while the request is in flight the bar cannot start it again
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    release({ succeeded: 2, failed: 0, results: [] });
    expect(
      await screen.findByRole("dialog", { name: /2 succeeded, 0 failed/ }),
    ).toBeInTheDocument();
  });

  it("reuses the idempotency key when the same selection is retried, but not for a new selection", async () => {
    mockList("applications", () => ({ results: makeRows(3), count: 3 }));
    const keys: string[] = [];
    const run = vi.fn(
      async (sel: Selection, opts?: { idempotencyKey: string }): Promise<BulkResult> => {
        keys.push(opts?.idempotencyKey ?? "");
        if (keys.length < 3) throw new Error("boom");
        return { succeeded: selectionSize(sel), failed: 0, results: [] };
      },
    );
    setup({ bulkActions: [action({ run })] });
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    const confirmReject = async () => {
      await user.click(screen.getByRole("button", { name: "Reject" }));
      const dialog = await screen.findByRole("alertdialog");
      await user.click(within(dialog).getByRole("button", { name: "Reject" }));
      await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    };
    await confirmReject();
    await waitFor(() => expect(keys).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled());
    await confirmReject();
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[1]).toBe(keys[0]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled());

    await user.click(
      screen.getByRole("checkbox", { name: "Select application VDTC-AUD-2026-0002" }),
    );
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Reject" }),
    );
    await waitFor(() => expect(keys).toHaveLength(3));
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("is disabled with a reason rather than hidden, and does not open", async () => {
    mockList("applications", () => ({ results: makeRows(2), count: 2 }));
    const a = action({
      disabledReason: (rows) => `${rows.length} of the selected applications are already rejected`,
    });
    setup({ bulkActions: [a] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Select all rows on this page" }));
    const button = screen.getByRole("button", { name: /Reject/ });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveTextContent("2 of the selected applications are already rejected");
    await user.click(button);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(a.run).not.toHaveBeenCalled();
  });

  it("shows a custom Dialog action and reports its result", async () => {
    mockList("applications", () => ({ results: makeRows(2), count: 2 }));
    const a = action({
      id: "tag",
      label: "Tag",
      run: undefined,
      Dialog: ({ selection, onDone, onClose }) => (
        <div role="dialog" aria-label="Tag dialog">
          <span>{selection.mode === "ids" ? selection.ids.length : selection.count} rows</span>
          <button type="button" onClick={() => onDone({ succeeded: 2, failed: 0, results: [] })}>
            Do it
          </button>
          <button type="button" onClick={onClose}>
            Never mind
          </button>
        </div>
      ),
    });
    setup({ bulkActions: [a] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Select all rows on this page" }));
    await user.click(screen.getByRole("button", { name: "Tag" }));
    expect(screen.getByText("2 rows")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Do it" }));
    expect(await screen.findByRole("dialog", { name: /Tag: 2 succeeded/ })).toBeInTheDocument();
  });

  it("has no axe violations with a selection and the bulk bar", async () => {
    mockList("applications", () => ({ results: makeRows(3), count: 40 }));
    const { container } = setup({ bulkActions: [action()], onRowOpen: () => {} });
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Select all rows on this page" }),
    );
    expect(
      await screen.findByRole("button", { name: /Select all 40 matching/ }),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });
});

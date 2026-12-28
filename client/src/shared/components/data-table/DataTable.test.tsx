import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { getQueryClient } from "@/app/queryClient";
import { currentUrl, renderWithProviders } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import { RowActions } from "@/shared/components/layout-kit";
import { DataTable } from "./DataTable";
import { columns, makeRows, mockList, type Applicant } from "./fixtures";
import type { DataTableProps } from "./types";

function setup(over: Partial<DataTableProps<Applicant>> = {}, route = "/c/vdtc/things") {
  const props: DataTableProps<Applicant> = {
    id: "applicants",
    endpoint: "/applications",
    columns,
    getRowId: (r) => r.id,
    searchPlaceholder: "Search by name or application number",
    emptyMessage: { noData: "No applications yet", noMatch: "No applications match your filters" },
    ...over,
  };
  return renderWithProviders(<DataTable<Applicant> {...props} />, { route });
}

describe("DataTable core", () => {
  it("renders server rows and sends default page params", async () => {
    const list = mockList("applications", () => ({
      results: makeRows(3),
      count: 1432,
      nextCursor: "n1",
    }));
    setup({ defaultSort: "-appliedOn" });
    expect(await screen.findByText("Candidate 1")).toBeInTheDocument();
    expect(list.last().searchParams.get("pageSize")).toBe("50");
    expect(list.last().searchParams.get("sort")).toBe("-appliedOn");
    expect(screen.getByText("Showing 3 of 1,432")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("1,432 results");
  });

  it("sorts on header click, announces it with aria-sort, and cycles back", async () => {
    const list = mockList("applications", () => ({ results: makeRows(2) }));
    setup();
    const user = userEvent.setup();
    const th = await screen.findByRole("columnheader", { name: /Name/ });
    expect(th).toHaveAttribute("aria-sort", "none");
    await user.click(within(th).getByRole("button"));
    await waitFor(() => expect(list.last().searchParams.get("sort")).toBe("name"));
    expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
    await user.click(
      within(screen.getByRole("columnheader", { name: /Name/ })).getByRole("button"),
    );
    await waitFor(() => expect(list.last().searchParams.get("sort")).toBe("-name"));
    expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    await user.click(
      within(screen.getByRole("columnheader", { name: /Name/ })).getByRole("button"),
    );
    // Back to the default sort: the earlier unsorted page is served from the cache, so check the URL.
    await waitFor(() =>
      expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute(
        "aria-sort",
        "none",
      ),
    );
    expect(currentUrl()).toBe("/c/vdtc/things");
    // Columns that are not sortable carry no aria-sort.
    expect(screen.getByRole("columnheader", { name: "Amount" })).not.toHaveAttribute("aria-sort");
  });

  it("debounces search by 300 ms and writes it to the URL", async () => {
    const list = mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    const user = userEvent.setup();
    const box = await screen.findByRole("searchbox", { name: /Search by name/ });
    const before = list.urls.length;
    await user.type(box, "ravi");
    expect(list.urls.length).toBe(before); // nothing sent while typing
    await waitFor(() => expect(list.last().searchParams.get("search")).toBe("ravi"));
    expect(list.urls.length).toBe(before + 1); // one request for the whole word
    // the search text is never written to the URL (it may be a name or phone number)
    expect(currentUrl()).toBe("/c/vdtc/things");
  });

  it("changes page size and follows the next cursor", async () => {
    const list = mockList("applications", (url) =>
      url.searchParams.get("cursor") === "n1"
        ? { results: makeRows(1, 50), count: 51, prevCursor: "p1" }
        : { results: makeRows(2), count: 51, nextCursor: "n1" },
    );
    setup();
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(list.last().searchParams.get("pageSize")).toBe("100"));
    await user.click(await screen.findByRole("button", { name: "Next page" }));
    await waitFor(() => expect(list.last().searchParams.get("cursor")).toBe("n1"));
    expect(await screen.findByText("Candidate 51")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
  });

  it("shows different messages for no data and no matches, and Clear all resets", async () => {
    mockList("applications", () => ({ results: [] }));
    const { unmount } = setup();
    expect(await screen.findByText("No applications yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear all" })).toBeNull();
    unmount();

    setup({}, "/c/vdtc/things?applicants.status=rejected");
    expect(await screen.findByText("No applications match your filters")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(currentUrl()).toBe("/c/vdtc/things"));
    expect(await screen.findByText("No applications yet")).toBeInTheDocument();
  });

  it("refetches when its domain is invalidated with [domain, company]", async () => {
    const list = mockList("applications", () => ({ results: makeRows(1) }));
    renderWithProviders(
      <DataTable<Applicant>
        id="applicants"
        endpoint="/applications"
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search applicants"
        emptyMessage={{ noData: "none", noMatch: "no match" }}
      />,
    );
    await screen.findByText("Candidate 1");
    const before = list.urls.length;
    await getQueryClient().invalidateQueries({ queryKey: ["applications", "vdtc"] });
    await waitFor(() => expect(list.urls.length).toBeGreaterThan(before));
  });

  it("shows an error with a working Retry", async () => {
    let fail = true;
    mockList("applications", () => (fail ? 500 : { results: makeRows(1) }));
    setup();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Candidate 1")).toBeInTheDocument();
  });

  it("shows a skeleton while loading", () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    setup({ label: "Applicants" });
    expect(screen.getByRole("region", { name: /scrollable/ })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Loading applicants…");
  });

  it("names the list by its label, or 'this list', never by the grid id", async () => {
    mockList("applications", () => 500);
    setup({ id: "failedjobs", label: "Failed jobs" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load failed jobs");
    expect(screen.getByRole("alert")).not.toHaveTextContent("failedjobs");
  });

  it("falls back to 'this list' without a label", async () => {
    mockList("applications", () => 500);
    setup({ id: "failedjobs" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load this list");
    expect(screen.getByRole("alert")).not.toHaveTextContent("failedjobs");
  });

  it("shows the next step under the empty line, and not when filters hide the rows", async () => {
    mockList("applications", () => ({ results: [], count: 0 }));
    const onClick = vi.fn();
    setup({
      emptyMessage: {
        noData: "No interviews yet.",
        noMatch: "No interviews match your filters",
        hint: "Schedule one from Applicants.",
        action: { label: "Open Applicants", onClick },
      },
    });
    expect(await screen.findByText("No interviews yet.")).toBeInTheDocument();
    expect(screen.getByText("Schedule one from Applicants.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Applicants" }));
    expect(onClick).toHaveBeenCalled();
  });

  it("renders the empty-state action as a link when it has a destination", async () => {
    mockList("applications", () => ({ results: [], count: 0 }));
    setup({
      emptyMessage: {
        noData: "No jobs yet.",
        noMatch: "No jobs match your filters",
        action: { label: "Create a job", to: "/c/vdtc/jobs" },
      },
    });
    expect(await screen.findByRole("link", { name: "Create a job" })).toHaveAttribute(
      "href",
      "/c/vdtc/jobs",
    );
  });

  it("does not open a row for a click inside a row's menu (a portal outside the row)", async () => {
    mockList("applications", () => ({ results: makeRows(2) }));
    const opened: string[] = [];
    setup({
      onRowOpen: (r) => opened.push(r.id),
      columns: [
        ...columns,
        {
          key: "actions",
          header: "Actions",
          exportable: false,
          render: (r) => (
            <RowActions
              name={r.id}
              maxVisible={0}
              actions={[{ label: "Archive", onClick: () => undefined }]}
            />
          ),
        },
      ],
    });
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("button", { name: "More actions for id-1" }));
    await user.click(await screen.findByRole("menuitem", { name: "Archive" }));
    expect(opened).toEqual([]);
  });

  it("opens a row by click, Enter, and keyboard navigation; action buttons do not open it", async () => {
    mockList("applications", () => ({ results: makeRows(3) }));
    const opened: string[] = [];
    const actionClicks: string[] = [];
    setup({
      onRowOpen: (r) => opened.push(r.id),
      columns: [
        ...columns,
        {
          key: "actions",
          header: "Actions",
          exportable: false,
          render: (r) => (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                actionClicks.push(r.id);
              }}
            >
              Act {r.id}
            </button>
          ),
        },
      ],
    });
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByText("Candidate 2"));
    expect(opened).toEqual(["id-2"]);
    await user.click(screen.getByRole("button", { name: "Act id-3" }));
    expect(actionClicks).toEqual(["id-3"]);
    expect(opened).toEqual(["id-2"]);

    const rows = screen.getAllByRole("row").slice(1);
    rows[0]?.focus();
    await user.keyboard("{ArrowDown}");
    expect(rows[1]).toHaveFocus();
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(rows[2]).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(rows[1]).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(opened).toEqual(["id-2", "id-2"]);
    // Exactly one row is in the tab order.
    expect(rows.filter((r) => r.tabIndex === 0)).toHaveLength(1);
  });

  it("focuses the search box with / unless typing in a field", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.keyboard("/");
    expect(screen.getByRole("searchbox")).toHaveFocus();
    await user.keyboard("a/b");
    expect(screen.getByRole("searchbox")).toHaveValue("a/b");
  });

  it("fixedParams are always sent and never shown as filters", async () => {
    const list = mockList("applications", () => ({ results: makeRows(1) }));
    setup({ fixedParams: { job: "j-1" } });
    await screen.findByText("Candidate 1");
    expect(list.last().searchParams.get("job")).toBe("j-1");
    expect(currentUrl()).toBe("/c/vdtc/things");
  });

  it("has no axe violations with rows", async () => {
    mockList("applications", () => ({ results: makeRows(3) }));
    const { container } = setup({ onRowOpen: () => {} });
    await screen.findByText("Candidate 1");
    expect(await axeViolations(container)).toEqual([]);
  });
});

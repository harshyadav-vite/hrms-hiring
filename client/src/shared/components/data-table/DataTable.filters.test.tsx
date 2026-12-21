import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { currentUrl, renderWithProviders } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { DataTable } from "./DataTable";
import { makeRows, mockList, type Applicant } from "./fixtures";
import type { ColumnDef, DataTableProps } from "./types";

const saveBlob = vi.fn();
vi.mock("@/shared/utils/download", async (orig) => ({
  ...(await orig<typeof import("@/shared/utils/download")>()),
  saveBlob: (...a: unknown[]) => saveBlob(...a),
}));
const toastMessage = vi.fn();
const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    message: (...a: unknown[]) => toastMessage(...a),
    error: (...a: unknown[]) => toastError(...a),
    success: vi.fn(),
  },
}));

const cols: ColumnDef<Applicant>[] = [
  { key: "number", header: "Application", sortable: true, searchable: true },
  { key: "name", header: "Name", filter: { type: "text" } },
  {
    key: "status",
    header: "Status",
    filter: {
      type: "enum",
      options: [
        { value: "applied", label: "Applied" },
        { value: "screening", label: "Screening" },
        { value: "rejected", label: "Rejected" },
      ],
    },
  },
  { key: "amount", header: "Amount", align: "right", filter: { type: "numberRange" } },
  { key: "appliedOn", header: "Applied on", filter: { type: "dateRange" }, hiddenByDefault: true },
  {
    key: "department",
    header: "Department",
    filter: { type: "relation", endpoint: "/departments" },
    hiddenByDefault: true,
  },
  { key: "knockout", header: "Knockout", filter: { type: "boolean" }, hiddenByDefault: true },
  { key: "actions", header: "Actions", exportable: false, render: () => <span>-</span> },
];

function setup(over: Partial<DataTableProps<Applicant>> = {}, route = "/c/vdtc/things") {
  return renderWithProviders(
    <DataTable<Applicant>
      id="applicants"
      endpoint="/applications"
      columns={cols}
      getRowId={(r) => r.id}
      searchPlaceholder="Search applicants"
      emptyMessage={{
        noData: "No applications yet",
        noMatch: "No applications match your filters",
      }}
      {...over}
    />,
    { route },
  );
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  saveBlob.mockClear();
  toastMessage.mockClear();
  toastError.mockClear();
});

describe("filters and chips", () => {
  it("shows a chip for every URL filter, removes one and clears all", async () => {
    const list = mockList("applications", () => ({ results: makeRows(2) }));
    setup(
      {},
      "/c/vdtc/things?applicants.status=applied,rejected&applicants.amount_min=500000&applicants.appliedOn_from=2026-11-01&applicants.appliedOn_to=2026-11-30&applicants.name=ravi&applicants.knockout=true&applicants.zzz=1",
    );
    await userEvent.type(await screen.findByRole("searchbox"), "kumar");
    await screen.findByText("Search: \u201ckumar\u201d");
    const chips = await screen.findByRole("list", { name: "Active filters" });
    const text = within(chips)
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    expect(text).toEqual(
      expect.arrayContaining([
        "Search: “kumar”",
        'Name contains "ravi"',
        "Status: Applied",
        "Status: Rejected",
        "Amount: at least 5,00,000",
        "Applied on: 01-11-2026 to 30-11-2026",
        "Knockout: Yes",
        "zzz: 1",
      ]),
    );
    await waitFor(() => expect(list.urls.length).toBeGreaterThan(0));
    expect(list.last().searchParams.get("status")).toBe("applied,rejected");
    expect(list.last().searchParams.get("amount_min")).toBe("500000");

    await userEvent.click(await screen.findByRole("button", { name: "Remove filter Status: Applied" }));
    await waitFor(() => expect(currentUrl()).toContain("applicants.status=rejected"));
    expect(currentUrl()).not.toContain("status=applied");
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove filter Applied on: 01-11-2026 to 30-11-2026" }),
    );
    await waitFor(() => expect(currentUrl()).not.toContain("appliedOn"));

    await userEvent.click(await screen.findByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(currentUrl()).toBe("/c/vdtc/things"));
    expect(screen.queryByRole("list", { name: "Active filters" })).toBeNull();
  });

  it("applies filters from the panel, validating DD-MM-YYYY dates", async () => {
    const list = mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("button", { name: /Filters/ }));
    const dialog = await screen.findByRole("dialog", { name: "Filters" });

    await user.click(within(dialog).getByRole("checkbox", { name: "Screening" }));
    await user.type(within(dialog).getByLabelText("Name contains"), "ravi");
    await user.selectOptions(within(dialog).getByLabelText("Knockout"), "false");
    const fromBoxes = within(dialog).getAllByLabelText("From");
    // order: amount From, applied-on From
    const dateFrom = fromBoxes[1] as HTMLElement;
    await user.type(dateFrom, "31-02-2026");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "enter a real date as DD-MM-YYYY",
    );
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Apply" })).toBeDisabled());
    await user.clear(dateFrom);
    await user.type(dateFrom, "01-11-2026");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(list.last().searchParams.get("status")).toBe("screening"));
    expect(list.last().searchParams.get("name")).toBe("ravi");
    expect(list.last().searchParams.get("knockout")).toBe("false");
    expect(list.last().searchParams.get("appliedOn_from")).toBe("2026-11-01");
    expect(await screen.findByRole("button", { name: "Filters (4)" })).toBeInTheDocument();
  });

  it("filters by a relation picked from an async search", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    const searches: Array<string | null> = [];
    server.use(
      http.get("*/api/v1/c/vdtc/departments", ({ request }) => {
        searches.push(new URL(request.url).searchParams.get("search"));
        return HttpResponse.json({
          results: [
            { id: "d1", name: "Audit" },
            { id: "d2", name: "Tax" },
          ],
          nextCursor: null,
          prevCursor: null,
          count: 2,
        });
      }),
    );
    setup();
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("button", { name: /Filters/ }));
    const dialog = await screen.findByRole("dialog", { name: "Filters" });
    await user.type(within(dialog).getByRole("combobox", { name: "Department" }), "au");
    await waitFor(() => expect(searches).toContain("au"));
    await user.click(await screen.findByRole("option", { name: "Audit" }));
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(currentUrl()).toContain("applicants.department=d1"));
    expect(await screen.findByText("Department: Audit")).toBeInTheDocument();
    expect(searches).toContain("au");
  });

  it("filter panel has no axe violations", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    await screen.findByText("Candidate 1");
    await userEvent.click(screen.getByRole("button", { name: /Filters/ }));
    const dialog = await screen.findByRole("dialog", { name: "Filters" });
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

describe("column control", () => {
  it("hides, reorders and saves columns under dt:<id>, surviving a remount", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    const first = setup();
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    expect(screen.queryByRole("columnheader", { name: "Applied on" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Columns" }));
    const dialog = await screen.findByRole("dialog", { name: "Columns" });
    await user.click(within(dialog).getByRole("checkbox", { name: "Applied on" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "Name" }));
    await user.click(within(dialog).getByRole("button", { name: "Move Applied on down" }));
    await user.click(within(dialog).getByRole("radio", { name: "Comfortable" }));
    await user.keyboard("{Escape}");
    expect(screen.getByRole("columnheader", { name: "Applied on" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Name" })).toBeNull();
    const saved = JSON.parse(window.localStorage.getItem("dt:applicants") ?? "{}");
    expect(saved.hidden).toContain("name");
    expect(saved.hidden).not.toContain("appliedOn");
    expect(saved.density).toBe("comfortable");

    first.unmount();
    mockList("applications", () => ({ results: makeRows(1) }));
    const { container } = setup();
    await screen.findByText("VDTC-AUD-2026-0001");
    expect(screen.getByRole("columnheader", { name: "Applied on" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Name" })).toBeNull();
    expect(container.querySelector(".dt-root")).toHaveAttribute("data-density", "comfortable");
  });

  it("keeps working when localStorage throws", async () => {
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    expect(await screen.findByText("Candidate 1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Columns" }));
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("checkbox", { name: "Amount" }),
    );
    expect(screen.queryByRole("columnheader", { name: "Amount" })).toBeNull();
    get.mockRestore();
    set.mockRestore();
  });
});

describe("export", () => {
  it("requests only visible exportable columns with the current filters and saves the file", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    const calls: URL[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/applications/export", ({ request }) => {
        calls.push(new URL(request.url));
        return new HttpResponse("xlsx-bytes", {
          headers: {
            "Content-Type": "application/octet-stream",
            "Content-Disposition": 'attachment; filename="Applicants_vdtc_30-11-2026_1430.xlsx"',
          },
        });
      }),
    );
    setup(
      { exportScreen: "Applicants", fixedParams: { job: "j-1" }, defaultSort: "-appliedOn" },
      "/c/vdtc/things?applicants.status=applied&applicants.cursor=zz&applicants.pageSize=100",
    );
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.type(screen.getByRole("searchbox"), "ra");
    await screen.findByText(/Search:/);
    await user.click(screen.getByRole("button", { name: "Export" }));
    await user.click(await screen.findByRole("menuitem", { name: /Excel/ }));
    await waitFor(() => expect(saveBlob).toHaveBeenCalled());
    const url = calls[0] as URL;
    expect(url.searchParams.get("format")).toBe("xlsx");
    expect(url.searchParams.get("columns")).toBe("number,name,status,amount");
    expect(url.searchParams.get("status")).toBe("applied");
    expect(url.searchParams.get("search")).toBe("ra");
    expect(url.searchParams.get("job")).toBe("j-1");
    expect(url.searchParams.get("sort")).toBe("-appliedOn");
    expect(url.searchParams.has("cursor")).toBe(false);
    expect(url.searchParams.has("pageSize")).toBe(false);
    expect(saveBlob.mock.calls[0]?.[1]).toBe("Applicants_vdtc_30-11-2026_1430.xlsx");
  });

  it("explains a queued background export (202) instead of downloading", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    server.use(
      http.get("*/api/v1/c/vdtc/applications/export", () =>
        HttpResponse.json({ jobRunId: "jr-1" }, { status: 202 }),
      ),
    );
    setup({ exportScreen: "Applicants" });
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("button", { name: "Export" }));
    await user.click(await screen.findByRole("menuitem", { name: /CSV/ }));
    await waitFor(() =>
      expect(toastMessage).toHaveBeenCalledWith(
        "Export is being prepared — you'll get a notification",
      ),
    );
    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("shows the server's reason when an export is refused (the error body is a blob)", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    server.use(
      http.get("*/api/v1/c/vdtc/applications/export", () =>
        HttpResponse.json(
          { code: "FORBIDDEN", title: "Forbidden", detail: "You cannot export applications." },
          { status: 403 },
        ),
      ),
    );
    setup({ exportScreen: "Applicants" });
    const user = userEvent.setup();
    await screen.findByText("Candidate 1");
    await user.click(screen.getByRole("button", { name: "Export" }));
    await user.click(await screen.findByRole("menuitem", { name: /CSV/ }));
    await waitFor(() => expect(toastError).toHaveBeenCalled());
    expect(String(toastError.mock.calls[0]?.[0])).toContain("You cannot export applications.");
    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("is absent unless exportScreen is set", async () => {
    mockList("applications", () => ({ results: makeRows(1) }));
    setup();
    await screen.findByText("Candidate 1");
    expect(screen.queryByRole("button", { name: "Export" })).toBeNull();
  });
});

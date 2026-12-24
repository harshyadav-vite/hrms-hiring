import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ApplicantAction } from "@/app/registry-types";
import { makeCompany, makeMe } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { applicantActions } from "../applicantActions";
import { applicantTabs } from "../applicantTabs";
import { ALL_PERMISSIONS, makeRow, mockPipeline } from "../testData";
import ApplicantsPage from "../pages/ApplicantsPage";
import { ActionButtons } from "./ActionButtons";

vi.setConfig({ testTimeout: 30_000 });
beforeEach(() => window.localStorage.clear());

const rows = [makeRow(1), makeRow(2)];

describe("Applicant drawer layout (U64)", () => {
  it("is a sticky column as tall as the visible area, and its tab body is the scroller", async () => {
    mockPipeline(rows);
    renderWithProviders(<ApplicantsPage tabs={applicantTabs} actions={applicantActions} />, {
      me: makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] }),
      route: "/c/vdtc/applicants",
      path: "/c/:company/applicants",
    });
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    // jsdom has no layout: assert the classes that give the layout.
    expect(drawer.className).toContain("lg:sticky");
    expect(drawer.className).toContain("lg:h-[calc(100dvh-5rem)]");
    expect(drawer.className).toContain("overflow-hidden");
    expect(drawer.className).toContain("top-0"); // full-screen overlay on a phone
    const body = await within(drawer).findByTestId("applicant-panel-body");
    expect(body.className).toContain("overflow-y-auto");
    expect(body.className).toContain("min-h-0");
    expect(body.className).toContain("flex-1");
    // The header and the tab strip never shrink away.
    expect(within(drawer).getByRole("banner").className).toContain("shrink-0");
    // The row hosting the drawer is at least as tall as the drawer, so sticky has room.
    expect(drawer.parentElement?.className).toContain("lg:min-h-[calc(100dvh-5rem)]");
  });
});

describe("ActionButtons collapse (U64)", () => {
  const row = makeRow(1);
  const actions: ApplicantAction[] = ["one", "two", "three", "four"].map((id, index) => ({
    id,
    label: `Action ${id}`,
    order: index,
    permission: "applications.read",
    eligible: () => (id === "four" ? "Not for this stage" : true),
    Single: () => <div role="dialog" aria-label={`Dialog ${id}`} />,
  }));

  function mount(collapse: boolean) {
    return renderWithProviders(
      <ActionButtons
        company="vdtc"
        row={row as never}
        actions={actions}
        canViewSentHistory={false}
        collapse={collapse}
      />,
      {
        me: makeMe({ companies: [makeCompany({ permissions: ["applications.read"] })] }),
        route: "/c/vdtc/applicants",
        path: "/c/:company/applicants",
      },
    );
  }

  it("shows every action inline when they fit (no More menu)", () => {
    mount(true);
    expect(screen.getAllByRole("button")).toHaveLength(4);
    expect(screen.queryByRole("button", { name: "More" })).not.toBeInTheDocument();
  });

  it("moves the actions that do not fit into a More menu, in order, keeping the reasons", async () => {
    // The row is 100 px wide in a 100 px box; every button inside makes it overflow until two are left.
    const widthOf = (el: HTMLElement) => 40 + el.querySelectorAll("button").length * 100;
    const clientWidth = vi.spyOn(HTMLElement.prototype, "clientWidth", "get");
    const scrollWidth = vi.spyOn(HTMLElement.prototype, "scrollWidth", "get");
    clientWidth.mockImplementation(function (this: HTMLElement) {
      return this.getAttribute("aria-label") === "Actions" ? 240 : 0;
    });
    scrollWidth.mockImplementation(function (this: HTMLElement) {
      return this.getAttribute("aria-label") === "Actions" ? widthOf(this) : 0;
    });
    try {
      mount(true);
      const group = screen.getByRole("group", { name: "Actions" });
      await waitFor(() => expect(within(group).getAllByRole("button")).toHaveLength(2));
      expect(within(group).getByRole("button", { name: "Action one" })).toBeInTheDocument();
      expect(within(group).getByRole("button", { name: "Action two" })).toBeInTheDocument();
      const user = userEvent.setup();
      await user.click(screen.getByRole("button", { name: "More" }));
      const menu = await screen.findByRole("menu", { name: "More actions" });
      const items = within(menu).getAllByRole("menuitem");
      expect(items.map((i) => i.textContent)).toEqual([
        "Action three",
        "Action fourNot for this stage",
      ]);
      expect(items[1]).toHaveAttribute("aria-disabled", "true");
      await user.click(items[0]!);
      expect(await screen.findByRole("dialog", { name: "Dialog three" })).toBeInTheDocument();
    } finally {
      clientWidth.mockRestore();
      scrollWidth.mockRestore();
    }
  });

  it("without collapse the buttons wrap on one row and nothing moves", () => {
    mount(false);
    expect(screen.getByRole("group", { name: "Actions" }).className).toContain("flex-wrap");
    expect(screen.queryByRole("button", { name: "More" })).not.toBeInTheDocument();
  });
});

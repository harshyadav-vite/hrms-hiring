import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ApplicantAction } from "@/app/registry-types";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { applicantActions } from "../applicantActions";
import { applicantTabs } from "../applicantTabs";
import { ALL_PERMISSIONS, makeDetail, makeRow, mockPipeline } from "../testData";
import ApplicantsPage from "./ApplicantsPage";

vi.setConfig({ testTimeout: 30_000 });
beforeEach(() => window.localStorage.clear());

const rows = [
  makeRow(1),
  makeRow(2, { knockoutFlags: [{ questionId: "q", label: "Needs a licence" }] }),
  makeRow(3, { stage: "interview", stageLabel: "Interview" }),
];

function setup(permissions = ALL_PERMISSIONS, actions: ApplicantAction[] = applicantActions) {
  const log = mockPipeline(rows);
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  renderWithProviders(<ApplicantsPage tabs={applicantTabs} actions={actions} />, {
    me,
    route: "/c/vdtc/applicants",
    path: "/c/:company/applicants",
  });
  return log;
}

describe("ApplicantsPage", () => {
  it("lists applicants with stage chips and a knockout flag with its text", async () => {
    setup();
    expect(await screen.findByText("VDTC-AUD-2026-0001")).toBeInTheDocument();
    expect(screen.getAllByText("Applied").length).toBeGreaterThan(0);
    expect(screen.getByText("Knockout: Needs a licence")).toBeInTheDocument();
  });

  it("asks for the newest applications first and keeps search text out of the request", async () => {
    const urls: URL[] = [];
    mockPipeline(rows);
    server.use(
      http.get("*/api/v1/c/vdtc/applications", ({ request }) => {
        urls.push(new URL(request.url));
        return HttpResponse.json({ results: rows, nextCursor: null, prevCursor: null, count: 3 });
      }),
    );
    renderWithProviders(<ApplicantsPage tabs={applicantTabs} actions={applicantActions} />, {
      me: makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] }),
      route: "/c/vdtc/applicants",
      path: "/c/:company/applicants",
    });
    await screen.findByText("VDTC-AUD-2026-0001");
    expect(urls[0]?.searchParams.get("sort")).toBe("-applied");
    expect(urls[0]?.searchParams.get("search")).toBeNull();
  });

  it("opens the drawer on a row, J and K walk the grid order, Esc closes", async () => {
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0001/ }),
    ).toBeInTheDocument();
    expect(
      within(drawer).getByRole("link", { name: /Open full page for VDTC-AUD-2026-0001/ }),
    ).toHaveAttribute("href", "/c/vdtc/applicants/app-1");
    await user.keyboard("j");
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0002/ }),
    ).toBeInTheDocument();
    await user.keyboard("j");
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0003/ }),
    ).toBeInTheDocument();
    await user.keyboard("j"); // end of the list: stays
    expect(within(drawer).getByRole("heading", { name: /VDTC-AUD-2026-0003/ })).toBeInTheDocument();
    await user.keyboard("k");
    expect(
      await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0002/ }),
    ).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(
        screen.queryByRole("complementary", { name: "Applicant details" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("walking J then K back to an applicant does not fetch its detail again (audited view)", async () => {
    setup();
    let opened = 0;
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1", () => {
        opened += 1;
        return HttpResponse.json(makeDetail(1));
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0001/ });
    await user.keyboard("j");
    await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0002/ });
    await user.keyboard("k");
    await within(drawer).findByRole("heading", { name: /VDTC-AUD-2026-0001/ });
    expect(opened).toBe(1);
  });

  it("says email in the search placeholder only for people who can search by email", async () => {
    setup([...ALL_PERMISSIONS, "applications.contact.view"]);
    expect(
      await screen.findByRole("searchbox", { name: /number, name or email/ }),
    ).toBeInTheDocument();
  });

  it("keeps the placeholder to number and name without contact.view", async () => {
    setup();
    expect(
      await screen.findByRole("searchbox", { name: "Search by number or name" }),
    ).toBeInTheDocument();
  });

  it("J does nothing while a dialog is open", async () => {
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByText("Candidate 1"));
    const drawer = await screen.findByRole("complementary", { name: "Applicant details" });
    await user.click(await within(drawer).findByRole("button", { name: "Reject" }));
    await screen.findByRole("dialog");
    await user.keyboard("j");
    expect(
      within(drawer).getByRole("heading", { name: /VDTC-AUD-2026-0001/, hidden: true }),
    ).toBeInTheDocument();
  });

  it("offers registry actions that have a Bulk component in the bulk bar, only those allowed", async () => {
    const bulk: ApplicantAction = {
      id: "fake",
      label: "Fake bulk",
      order: 60,
      permission: "applications.read",
      eligible: () => true,
      Bulk: ({ onClose }) => (
        <div role="dialog" aria-label="Fake bulk dialog">
          <button onClick={onClose}>Done</button>
        </div>
      ),
    };
    const hidden: ApplicantAction = {
      id: "hidden",
      label: "Hidden bulk",
      order: 70,
      permission: "offers.release",
      eligible: () => true,
      Bulk: () => <div />,
    };
    setup(ALL_PERMISSIONS, [...applicantActions, bulk, hidden]);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    expect(await screen.findByRole("button", { name: "Fake bulk" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Move" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hidden bulk" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore" })).not.toBeInTheDocument();
  });

  it("shows no row selection when the user can run no bulk action", async () => {
    setup(["applications.read", "masters.view"]);
    await screen.findByText("VDTC-AUD-2026-0001");
    expect(screen.queryByRole("checkbox", { name: /Select application/ })).not.toBeInTheDocument();
  });

  it("bulk reject sends one request with the ids and one reason", async () => {
    const log = setup();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select application VDTC-AUD-2026-0001" }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: "Select application VDTC-AUD-2026-0002" }),
    );
    await user.click(await screen.findByRole("button", { name: "Reject" }));
    const dialog = await screen.findByRole("dialog", { name: /Reject 2 applications/ });
    await user.selectOptions(within(dialog).getByLabelText(/Reason/), "r1");
    await user.click(within(dialog).getByRole("button", { name: "Reject 2" }));
    await waitFor(() => expect(log.posts).toHaveLength(1));
    const post = log.posts[0];
    expect(post?.url).toBe("/api/v1/c/vdtc/applications/bulk/reject");
    expect(post?.body).toMatchObject({
      ids: ["app-1", "app-2"],
      rejectionReasonId: "r1",
      sendEmail: false,
    });
  });
});

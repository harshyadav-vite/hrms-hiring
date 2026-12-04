import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { makeCompany, makeMe } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { isKnownBlocked } from "@/modules/blacklist/blockedCache";
import { ApplicantPanel } from "./components/ApplicantPanel";
import { collectActions, collectTabs } from "./registry";
import { ALL_PERMISSIONS, makeRow, mockPipeline } from "./testData";
import { applicantActions } from "./applicantActions";
import { applicantTabs } from "./applicantTabs";

vi.setConfig({ testTimeout: 30_000 });

const fakeTab: ApplicantTab = {
  id: "interviews",
  label: "Interviews",
  order: 40,
  Component: ({ application }) => <p>Fake interviews for {String(application["number"])}</p>,
};

function fakeAction(over: Partial<ApplicantAction> = {}): ApplicantAction {
  return {
    id: "blacklist",
    label: "Blacklist",
    order: 50,
    permission: "applications.read",
    eligible: () => "Only HR can blacklist",
    Single: ({ onClose }) => (
      <div role="dialog" aria-label="Fake dialog">
        <button onClick={onClose}>Close fake</button>
      </div>
    ),
    ...over,
  };
}

function setup(actions: ApplicantAction[], tabs: ApplicantTab[], rowOver = {}) {
  mockPipeline([makeRow(1, rowOver)]);
  const me = makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] });
  return renderWithProviders(
    <ApplicantPanel
      company="vdtc"
      applicationId="app-1"
      variant="drawer"
      tabs={tabs}
      actions={actions}
    />,
    { me, route: "/c/vdtc/applicants", path: "/c/:company/applicants" },
  );
}

describe("registries", () => {
  it("collects tabs and actions from modules by order and refuses duplicate ids in strict mode", () => {
    const tabs = collectTabs(
      { "/src/modules/a/applicantTabs.tsx": { applicantTabs: [fakeTab] }, own: { applicantTabs } },
      true,
    );
    expect(tabs.map((t) => t.id)).toEqual([
      "overview",
      "answers",
      "resume",
      "interviews",
      "emails",
      "notes",
      "other-applications",
      "history",
    ]);
    expect(() =>
      collectTabs({ a: { applicantTabs: [fakeTab] }, b: { applicantTabs: [fakeTab] } }, true),
    ).toThrow(/Duplicate tab id "interviews"/);
    const actions = collectActions(
      { a: { applicantActions: [fakeAction()] }, own: { applicantActions } },
      true,
    );
    expect(actions.map((a) => a.id)).toEqual(["move", "reject", "restore", "tag", "blacklist"]);
  });
});

describe("ApplicantPanel", () => {
  it("shows a tab from a fake module and renders it when chosen", async () => {
    setup([], collectTabs({ own: { applicantTabs }, fake: { applicantTabs: [fakeTab] } }, true));
    const user = userEvent.setup();
    const tab = await screen.findByRole("tab", { name: "Interviews" });
    await user.click(tab);
    expect(await screen.findByText("Fake interviews for VDTC-AUD-2026-0001")).toBeInTheDocument();
  });

  it("shows an action from a fake module; a disabled one says why and does not open", async () => {
    setup([fakeAction()], [fakeTab]);
    const button = await screen.findByRole("button", { name: "Blacklist" });
    expect(button).toBeDisabled();
    expect(screen.getByText("Only HR can blacklist")).toBeInTheDocument();
    expect(button).toHaveAccessibleDescription("Only HR can blacklist");
  });

  it("opens the action's dialog when eligible", async () => {
    setup([fakeAction({ eligible: () => true })], [fakeTab]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Blacklist" }));
    expect(await screen.findByRole("dialog", { name: "Fake dialog" })).toBeInTheDocument();
  });

  it("hides an action whose permission the user lacks", async () => {
    setup([fakeAction({ permission: "blacklist.manage", eligible: () => true })], [fakeTab]);
    await screen.findByRole("tab", { name: "Interviews" });
    expect(screen.queryByRole("button", { name: "Blacklist" })).not.toBeInTheDocument();
  });

  it("own actions: restore is disabled with its reason on an open application", async () => {
    setup(applicantActions, applicantTabs);
    const restore = await screen.findByRole("button", { name: "Restore" });
    expect(restore).toBeDisabled();
    expect(screen.getByText("Only an HR admin can restore an application")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("shows the knockout flag with its text", async () => {
    setup([], applicantTabs, { knockoutFlags: [{ questionId: "q1", label: "Needs a licence" }] });
    expect((await screen.findAllByText("Knockout: Needs a licence")).length).toBeGreaterThan(0);
  });
});

describe("ApplicantPanel blacklist flag", () => {
  it("hands the server's blacklisted flag to the sync cache the Blacklist action reads", async () => {
    setup([], [], { blacklisted: true } as never);
    await screen.findByText(/Candidate 1/);
    expect(isKnownBlocked("app-1", "vdtc")).toBe(true);
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ApplicationRow } from "@/app/registry-types";
import type { BlacklistAdded, BlacklistEntry } from "@/api/hooks/blacklist";
import { ActionButtons } from "@/modules/pipeline/components/ActionButtons";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { useAuthStore } from "@/shared/auth";
import { applicantActions } from "./applicantActions";
import { clearKnownBlocked, isKnownBlocked, setKnownBlocked } from "./blockedCache";
import BlacklistPage from "./pages/BlacklistPage";

vi.setConfig({ testTimeout: 20_000 });
beforeEach(() => {
  window.localStorage.clear();
  clearKnownBlocked();
});

const entry = (over: Partial<BlacklistEntry> = {}): BlacklistEntry => ({
  id: "e1",
  emailMasked: "ra****@gmail.com",
  phoneMasked: "+91 ••••• 43210",
  reason: "misconduct",
  reasonLabel: "Misconduct",
  note: "Abused the interviewer",
  addedInCompany: { id: "c1", name: "VDTC" },
  addedBy: { id: "u1", name: "Meera Shah" },
  addedAt: "2026-11-30T09:00:00Z",
  removedAt: null,
  removedBy: null,
  removeReason: "",
  active: true,
  ...over,
});

const PAGE = (results: BlacklistEntry[]) => ({
  results,
  nextCursor: null,
  prevCursor: null,
  count: results.length,
});

function mockList(results: BlacklistEntry[]) {
  server.use(http.get("*/api/v1/c/vdtc/blacklist", () => HttpResponse.json(PAGE(results))));
}

function setupGrid(permissions = ["blacklist.manage"], route = "/c/vdtc/blacklist") {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  return renderWithProviders(<BlacklistPage />, { me, route, path: "/c/:company/blacklist" });
}

async function settledDialog(name: string) {
  const dialog = await screen.findByRole("dialog", { name });
  const first = dialog.querySelector<HTMLElement>(
    'input:not([type="hidden"]), textarea:not([aria-hidden="true"]), select',
  );
  if (!first) throw new Error("The dialog has no field");
  await waitFor(() => expect(first).toHaveFocus(), { timeout: 8000 });
  return dialog;
}

const OPEN = {
  results: [
    {
      applicationId: "a1",
      number: "VDTC-AUD-2026-0042",
      jobTitle: "Audit Associate",
      stageLabel: "Screening",
      submittedAt: "2026-11-20T09:00:00Z",
      companySlug: "vdtc",
    },
  ],
  otherCompanyCount: 2,
};

describe("Blacklist grid", () => {
  it("shows masked values, reason and status chips and DD-MM-YYYY dates", async () => {
    mockList([
      entry(),
      entry({
        id: "e2",
        emailMasked: "bo****@x.com",
        phoneMasked: "",
        active: false,
        removedAt: "2026-12-01T09:00:00Z",
        removeReason: "Cleared by HR",
      }),
    ]);
    setupGrid();
    expect(await screen.findByText("ra****@gmail.com")).toBeInTheDocument();
    expect(screen.getByText("+91 ••••• 43210")).toBeInTheDocument();
    expect(screen.getAllByText("Misconduct").length).toBeGreaterThan(0);
    expect(screen.getByText("Blocked")).toBeInTheDocument();
    expect(screen.getByText("Removed")).toBeInTheDocument();
    expect(screen.getAllByText("30-11-2026 02:30 PM").length).toBe(2);
    // only an active entry can be removed
    expect(screen.getAllByRole("button", { name: /^Remove .* from the blacklist$/ })).toHaveLength(
      1,
    );
  });

  it("puts Import, Download template and Add beside each other", async () => {
    mockList([]);
    server.use(
      http.get("*/api/v1/c/vdtc/imports/blacklist/schema", () =>
        HttpResponse.json({ entity: "blacklist", columns: [], maxRows: 5000 }),
      ),
    );
    const user = userEvent.setup();
    setupGrid();
    expect(await screen.findByRole("button", { name: "Add to blacklist" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download template" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByRole("dialog", { name: /Import blacklist/ })).toBeInTheDocument();
  });

  it("adds an entry with the contact, reason and note, then shows the open applications", async () => {
    mockList([]);
    let body: Record<string, unknown> = {};
    const added: BlacklistAdded = {
      ...entry(),
      openApplications: 1,
      otherCompanyOpenApplications: 2,
    };
    server.use(
      http.post("*/api/v1/c/vdtc/blacklist", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(added, { status: 201 });
      }),
      http.get("*/api/v1/c/vdtc/blacklist/e1/open-applications", () => HttpResponse.json(OPEN)),
    );
    const user = userEvent.setup();
    setupGrid();
    await user.click(await screen.findByRole("button", { name: "Add to blacklist" }));
    const dialog = await settledDialog("Add to the blacklist");

    await user.click(within(dialog).getByRole("button", { name: "Add to blacklist" }));
    expect(
      await within(dialog).findByText("Give an email address, a phone number, or both."),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Choose a reason.")).toBeInTheDocument();
    expect(within(dialog).getByText("Write a note for the record.")).toBeInTheDocument();
    expect(body).toEqual({});

    await user.type(within(dialog).getByLabelText(/^Email address/), "r.a.j+x@gmail.com");
    await user.type(within(dialog).getByLabelText(/^Phone number$/), "9876543210");
    await user.selectOptions(within(dialog).getByLabelText(/^Reason/), "misconduct");
    await user.type(within(dialog).getByLabelText(/^Note/), "Abused the interviewer");
    await user.keyboard("{Control>}{Enter}{/Control}");

    await waitFor(() =>
      expect(body).toEqual({
        email: "r.a.j+x@gmail.com",
        phone: "+919876543210",
        reason: "misconduct",
        note: "Abused the interviewer",
      }),
    );
    const result = await screen.findByRole("dialog", { name: "Added to the blacklist" });
    expect(
      await within(result).findByText(/3 open applications from this contact/),
    ).toBeInTheDocument();
    expect(within(result).getByRole("link", { name: "VDTC-AUD-2026-0042" })).toHaveAttribute(
      "href",
      "/c/vdtc/applicants/a1",
    );
    expect(
      within(result).getByText(/2 more open applications in other companies/),
    ).toBeInTheDocument();
    expect(within(result).getByText(/Nothing has been rejected/)).toBeInTheDocument();
  });

  it("says Already blacklisted when the server answers 409", async () => {
    mockList([]);
    server.use(
      http.post("*/api/v1/c/vdtc/blacklist", () => problem(409, "CONFLICT", "Already blacklisted")),
    );
    const user = userEvent.setup();
    setupGrid();
    await user.click(await screen.findByRole("button", { name: "Add to blacklist" }));
    const dialog = await settledDialog("Add to the blacklist");
    await user.type(within(dialog).getByLabelText(/^Email address/), "raj@gmail.com");
    await user.selectOptions(within(dialog).getByLabelText(/^Reason/), "other");
    await user.type(within(dialog).getByLabelText(/^Note/), "Repeat offender");
    await user.click(within(dialog).getByRole("button", { name: "Add to blacklist" }));
    expect(await within(dialog).findByText(/Already blacklisted/)).toBeInTheDocument();
  });

  it("removes one entry with a typed reason", async () => {
    mockList([entry()]);
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/blacklist/e1/remove", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(entry({ active: false, removedAt: "2026-12-02T09:00:00Z" }));
      }),
    );
    const user = userEvent.setup();
    setupGrid();
    await user.click(
      await screen.findByRole("button", { name: "Remove ra****@gmail.com from the blacklist" }),
    );
    const dialog = await screen.findByRole("alertdialog", { name: "Remove from the blacklist" });
    await user.type(within(dialog).getByLabelText(/Reason for removal/), "Mistaken identity");
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(body).toEqual({ reason: "Mistaken identity" }));
  });

  it("bulk remove needs a reason and sends it with the ids", async () => {
    mockList([entry()]);
    let body: Record<string, unknown> = {};
    server.use(
      http.post("*/api/v1/c/vdtc/blacklist/bulk/remove", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ succeeded: 1, failed: 0, results: [{ id: "e1", ok: true }] });
      }),
    );
    const user = userEvent.setup();
    setupGrid();
    await user.click(
      await screen.findByRole("checkbox", { name: "Select entry ra****@gmail.com" }),
    );
    await user.click(await screen.findByRole("button", { name: /^Remove…/ }));
    const dialog = await screen.findByRole("dialog", { name: "Remove from the blacklist" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(await within(dialog).findByText(/Give a reason/)).toBeInTheDocument();
    expect(body).toEqual({});
    await user.type(within(dialog).getByLabelText(/Reason for removal/), "Cleared by HR");
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(body).toEqual({ ids: ["e1"], reason: "Cleared by HR" }));
  });

  it("opens the entry named in the notification link", async () => {
    mockList([entry()]);
    server.use(
      http.get("*/api/v1/c/vdtc/blacklist/e1/open-applications", () => HttpResponse.json(OPEN)),
    );
    setupGrid(["blacklist.manage"], "/c/vdtc/blacklist?entry=e1");
    const dialog = await screen.findByRole("dialog", { name: "Blacklist entry" });
    expect(await within(dialog).findByText("VDTC-AUD-2026-0042")).toBeInTheDocument();
  });
});

describe("Drawer action", () => {
  const row = {
    id: "a1",
    number: "VDTC-AUD-2026-0042",
    candidateName: "Raj Kumar",
    email: "ra****@gmail.com",
    phone: "+91 ••••• 43210",
  } as ApplicationRow;

  function mountAction(permissions: string[]) {
    // the cache reads the company from the address bar, like the real router does
    window.history.pushState({}, "", "/c/vdtc/applicants");
    const me = makeMe({ companies: [makeCompany({ permissions })] });
    return renderWithProviders(
      <ActionButtons
        company="vdtc"
        row={row}
        actions={applicantActions}
        canViewSentHistory={false}
        onDone={() => undefined}
      />,
      { me, route: "/c/vdtc/applicants", path: "/c/:company/applicants" },
    );
  }

  it("is hidden without the blacklist key", () => {
    mountAction(["applications.read"]);
    expect(
      screen.queryByRole("button", { name: "Blacklist this email/phone" }),
    ).not.toBeInTheDocument();
  });

  it("adds from the application: the browser sends the application id, never a contact", async () => {
    let body: Record<string, unknown> = {};
    server.use(
      http.get("*/api/v1/c/vdtc/blacklist", () => HttpResponse.json(PAGE([]))),
      http.post("*/api/v1/c/vdtc/blacklist", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { ...entry(), openApplications: 1, otherCompanyOpenApplications: 0 },
          { status: 201 },
        );
      }),
      http.get("*/api/v1/c/vdtc/blacklist/e1/open-applications", () =>
        HttpResponse.json({ ...OPEN, otherCompanyCount: 0 }),
      ),
    );
    const user = userEvent.setup();
    mountAction(["blacklist.manage"]);
    await user.click(screen.getByRole("button", { name: "Blacklist this email/phone" }));
    const dialog = await screen.findByRole("dialog", { name: "Blacklist this email and phone" });
    expect(within(dialog).getByText("ra****@gmail.com · +91 ••••• 43210")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/^Email address/)).not.toBeInTheDocument();
    const reasonSelect = await within(dialog).findByLabelText(/^Reason/);
    await waitFor(() => expect(reasonSelect).toHaveFocus(), { timeout: 8000 });
    await user.selectOptions(reasonSelect, "no_show_twice");
    await user.type(within(dialog).getByLabelText(/^Note/), "Missed two interviews");
    await user.click(within(dialog).getByRole("button", { name: "Add to blacklist" }));
    await waitFor(() =>
      expect(body).toEqual({
        applicationId: "a1",
        reason: "no_show_twice",
        note: "Missed two interviews",
      }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Added to the blacklist" }),
    ).toBeInTheDocument();
    // the button now says why it is off
    await user.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Blacklist this email/phone" })).toBeDisabled(),
    );
  });

  const match = (
    matchedBy: { email: boolean; phone: boolean },
    over: Partial<BlacklistEntry> = {},
  ) => ({
    ...entry(over),
    matchedBy,
  });

  async function openDialog(results: unknown[]) {
    server.use(
      http.get("*/api/v1/c/vdtc/blacklist", () =>
        HttpResponse.json(PAGE(results as BlacklistEntry[])),
      ),
    );
    const user = userEvent.setup();
    mountAction(["blacklist.manage"]);
    await user.click(screen.getByRole("button", { name: "Blacklist this email/phone" }));
    return screen.findByRole("dialog", { name: "Blacklist this email and phone" });
  }

  it("says Already blacklisted and keeps Save off when email and phone are both matched", async () => {
    const dialog = await openDialog([match({ email: true, phone: true })]);
    expect(await within(dialog).findByText(/Already blacklisted/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Add to blacklist" })).toBeDisabled();
  });

  it("does not treat the email as blocked when an entry matched only the phone", async () => {
    // that entry also holds some other email, which must not count for this candidate
    const dialog = await openDialog([match({ email: false, phone: true })]);
    const save = await within(dialog).findByRole("button", { name: "Add to blacklist" });
    expect(within(dialog).queryByText(/Already blacklisted/)).not.toBeInTheDocument();
    expect(save).toBeEnabled();
  });

  it("does not treat the phone as blocked when only the email matched", async () => {
    const dialog = await openDialog([match({ email: true, phone: false }, { phoneMasked: "" })]);
    const save = await within(dialog).findByRole("button", { name: "Add to blacklist" });
    expect(within(dialog).queryByText(/Already blacklisted/)).not.toBeInTheDocument();
    expect(save).toBeEnabled();
  });

  it("warns not to type the contact in the note", async () => {
    const dialog = await openDialog([]);
    expect(
      await within(dialog).findByText(/Do not type the email or phone in the note/),
    ).toBeInTheDocument();
  });
});

describe("Blocked cache", () => {
  const signIn = (id: string) => {
    const me = makeMe();
    useAuthStore.setState({ me: { ...me, user: { ...me.user, id } } });
  };

  it("does not carry flags to another user or another company", () => {
    signIn("u1");
    setKnownBlocked("vdtc", "a1", true);
    expect(isKnownBlocked("a1", "vdtc")).toBe(true);
    expect(isKnownBlocked("a1", "other-co")).toBe(false);
    signIn("u2");
    expect(isKnownBlocked("a1", "vdtc")).toBe(false);
    signIn("u1");
    expect(isKnownBlocked("a1", "vdtc")).toBe(false); // dropped when the user changed
  });

  it("is cleared when the user signs out", () => {
    signIn("u1");
    setKnownBlocked("vdtc", "a1", true);
    useAuthStore.setState({ me: null });
    signIn("u1");
    expect(isKnownBlocked("a1", "vdtc")).toBe(false);
  });
});

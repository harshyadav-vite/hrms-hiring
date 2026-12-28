import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { UserRow } from "@/api/hooks/users";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { axeViolations } from "@/shared/hooks/testing";
import { renderWithProviders } from "@/test/render";
import UsersPage from "./pages/UsersPage";

vi.setConfig({ testTimeout: 90_000 }); // heavy MUI dialogs; never below the global 30 s on a loaded PC
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

function makeUser(over: Partial<UserRow> = {}): UserRow {
  return {
    id: "u-100",
    fullName: "Ravi Kumar",
    email: "ravi@vdtc.co.in",
    employeeId: "E-100",
    status: "active",
    isTechnicalAdmin: false,
    mustChangePassword: false,
    lastLoginAt: "2026-11-30T09:00:00Z",
    createdAt: "2026-11-01T09:00:00Z",
    updatedAt: "2026-11-30T09:00:00Z",
    deactivatedAt: null,
    deactivationReason: "",
    companies: [
      {
        slug: "vdtc",
        code: "VDTC",
        name: "V. D. Tiwari & Co.",
        roles: ["recruiter"],
        departmentIds: [],
        departments: [],
        isDefault: true,
      },
    ],
    defaultCompany: "vdtc",
    ...over,
  };
}

const adminMe = () =>
  makeMe({
    user: {
      id: "ta",
      email: "tech@vite.co.in",
      fullName: "Technical Admin",
      employeeId: "TA-0001",
      isTechnicalAdmin: true,
      mustChangePassword: false,
    },
    companies: [makeCompany({ slug: "vdtc" }), makeCompany({ slug: "vite" })],
    defaultCompany: "vdtc",
  });

function listOf(rows: UserRow[]) {
  server.use(
    http.get("*/api/v1/users", () =>
      HttpResponse.json({ results: rows, nextCursor: null, prevCursor: null, count: rows.length }),
    ),
    http.get("*/api/v1/c/*/masters/departments", () => HttpResponse.json({}, { status: 404 })),
  );
}

beforeEach(() => {
  window.localStorage.clear();
  toast.success.mockClear();
  toast.error.mockClear();
});

describe("Users page", () => {
  it("lists users with company and role chips and the last sign-in in IST", async () => {
    listOf([
      makeUser(),
      makeUser({
        id: "u-101",
        fullName: "Meera Das",
        email: "meera@vdtc.co.in",
        status: "inactive",
        lastLoginAt: null,
      }),
    ]);
    renderWithProviders(<UsersPage />, { me: adminMe() });
    const row = (await screen.findByText("Ravi Kumar")).closest("tr")!;
    expect(within(row).getByText("ravi@vdtc.co.in")).toBeInTheDocument();
    expect(within(row).getByText(/Recruiter/)).toBeInTheDocument();
    expect(within(row).getByText("30-11-2026 02:30 PM")).toBeInTheDocument();
    expect(within(row).getByText("Active")).toBeInTheDocument();
    const other = screen.getByText("Meera Das").closest("tr")!;
    expect(within(other).getByText("Inactive")).toBeInTheDocument();
  });

  it("shows New user and Import to a technical admin, and neither without the permission", async () => {
    listOf([makeUser()]);
    const { unmount } = renderWithProviders(<UsersPage />, { me: adminMe() });
    await screen.findByText("Ravi Kumar");
    expect(await screen.findByRole("button", { name: "Import" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New user" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select user Ravi Kumar" })).toBeInTheDocument();
    unmount();

    renderWithProviders(<UsersPage />, { me: makeMe() }); // an ordinary signed-in user
    await screen.findByText("Ravi Kumar");
    expect(screen.queryByRole("button", { name: "Import" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New user" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("checkbox", { name: "Select user Ravi Kumar" }),
    ).not.toBeInTheDocument();
  });

  it("edits company access and sends the whole set to PUT /users/<id>/companies", async () => {
    const user = userEvent.setup();
    listOf([makeUser()]);
    let body: unknown;
    server.use(
      http.put("*/api/v1/users/u-100/companies", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser());
      }),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "Edit Ravi Kumar" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Ravi Kumar" });
    // add Vite as a second company with a role, and make it the default
    await user.click(within(dialog).getByRole("checkbox", { name: "Access to VITE" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "Hiring manager in VITE" }));
    await user.click(within(dialog).getByRole("radio", { name: "Make VITE the default company" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "HR admin in VDTC" }));
    expect(within(dialog).getAllByText("No departments").length).toBe(2); // endpoint not there: graceful
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(body).toBeDefined());
    expect(body).toEqual({
      companies: [
        { slug: "vdtc", roles: ["hr_admin", "recruiter"], departmentIds: [], isDefault: false },
        { slug: "vite", roles: ["hiring_manager"], departmentIds: [], isDefault: true },
      ],
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("User saved"));
  });

  it("blocks Save when a ticked company has no role", async () => {
    const user = userEvent.setup();
    listOf([makeUser({ companies: [], defaultCompany: null })]);
    let calls = 0;
    server.use(
      http.put(
        "*/api/v1/users/u-100/companies",
        () => ((calls += 1), HttpResponse.json(makeUser())),
      ),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "Edit Ravi Kumar" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("checkbox", { name: "Access to VDTC" }));
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(
      await within(dialog).findByText("Choose at least one role for VDTC."),
    ).toBeInTheDocument();
    expect(calls).toBe(0);
  });

  it("creates a user with Ctrl+Enter and shows field errors from the server", async () => {
    const user = userEvent.setup();
    listOf([]);
    const bodies: unknown[] = [];
    server.use(
      http.post("*/api/v1/users", async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? problem(400, "VALIDATION_ERROR", "", {
              fieldErrors: { employeeId: ["Another user already has this employee ID."] },
            })
          : HttpResponse.json(makeUser(), { status: 201 });
      }),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "New user" }));
    const dialog = await screen.findByRole("dialog", { name: "New user" });
    await user.type(within(dialog).getByLabelText(/^Full name/), "Asha Verma");
    await user.type(within(dialog).getByLabelText(/^Email/), "asha@vdtc.co.in");
    await user.type(within(dialog).getByLabelText(/^Employee ID/), "E-100");
    await user.type(within(dialog).getByLabelText(/^Initial password/), "Initial-Pass-Phrase-1");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(
      await within(dialog).findByText("Another user already has this employee ID."),
    ).toBeInTheDocument();
    expect(bodies[0]).toMatchObject({
      fullName: "Asha Verma",
      email: "asha@vdtc.co.in",
      employeeId: "E-100",
      initialPassword: "Initial-Pass-Phrase-1",
      isTechnicalAdmin: false,
    });
    expect(bodies[0]).not.toHaveProperty("companies");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "New user" })).not.toBeInTheDocument(),
    );
    expect(toast.success).toHaveBeenCalled();
  });

  it("shows the password policy and a Show/Hide toggle with a name", async () => {
    const user = userEvent.setup();
    listOf([]);
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "New user" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByText(/At least 12 characters/).length).toBeGreaterThan(0);
    const toggle = within(dialog).getByRole("button", { name: "Show initial password" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
  });

  it("deactivates with a required reason", async () => {
    const user = userEvent.setup();
    listOf([makeUser()]);
    let body: unknown;
    server.use(
      http.post("*/api/v1/users/u-100/deactivate", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ status: "inactive" }));
      }),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "More actions for Ravi Kumar" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const dialog = await screen.findByRole("alertdialog", { name: /Deactivate Ravi Kumar/ });
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await within(dialog).findByText("Enter a reason")).toBeInTheDocument(); // refused without a reason
    expect(body).toBeUndefined();
    await user.type(within(dialog).getByLabelText(/Reason/), "Left the firm");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(body).toMatchObject({
        reason: "Left the firm",
        expectedUpdatedAt: "2026-11-30T09:00:00Z",
      }),
    );
  });

  it("sets a temporary password without keeping it on screen", async () => {
    const user = userEvent.setup();
    listOf([makeUser()]);
    let body: unknown;
    server.use(
      http.post("*/api/v1/users/u-100/reset-password", async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("button", { name: "More actions for Ravi Kumar" }));
    await user.click(await screen.findByRole("menuitem", { name: "Reset password" }));
    const dialog = await screen.findByRole("dialog", { name: /Reset password for Ravi Kumar/ });
    await user.type(
      within(dialog).getByLabelText(/^Temporary password/),
      "Temporary-Pass-Phrase-9",
    );
    await user.click(within(dialog).getByRole("button", { name: "Set temporary password" }));
    await waitFor(() => expect(body).toEqual({ temporaryPassword: "Temporary-Pass-Phrase-9" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(document.body.textContent).not.toContain("Temporary-Pass-Phrase-9");
  });

  it("bulk deactivates the ticked users after asking for a reason", async () => {
    const user = userEvent.setup();
    listOf([
      makeUser(),
      makeUser({ id: "u-101", fullName: "Meera Das", email: "meera@vdtc.co.in" }),
    ]);
    let body: unknown;
    server.use(
      http.post("*/api/v1/users/bulk/deactivate", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ succeeded: 2, failed: 0, results: [] });
      }),
    );
    renderWithProviders(<UsersPage />, { me: adminMe() });
    await user.click(await screen.findByRole("checkbox", { name: "Select user Ravi Kumar" }));
    await user.click(screen.getByRole("checkbox", { name: "Select user Meera Das" }));
    await user.click(screen.getByRole("button", { name: "Deactivate" }));
    const dialog = await screen.findByRole("alertdialog", { name: /Deactivate 2 users/ });
    await user.type(within(dialog).getByLabelText(/Reason/), "Clean-up");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(body).toEqual({ ids: ["u-100", "u-101"], reason: "Clean-up" }));
  });

  it("has no accessibility violations", async () => {
    listOf([makeUser()]);
    const { container } = renderWithProviders(<UsersPage />, { me: adminMe() });
    await screen.findByText("Ravi Kumar");
    expect(await axeViolations(container)).toEqual([]);
  });
});

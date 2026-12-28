import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axeViolations } from "@/shared/hooks/testing";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithDataRouter } from "@/test/render";
import CompaniesPage from "./pages/CompaniesPage";
import { listBody, makeAdminCompany, techAdminMe } from "./testData";

vi.setConfig({ testTimeout: 90_000 }); // heavy MUI dialogs; never below the global 30 s on a loaded PC
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const active = makeAdminCompany();
const inactive = makeAdminCompany({
  id: "c-2",
  name: "Vite Knowledge Pvt. Ltd.",
  code: "VITE",
  slug: "vite",
  status: "inactive",
  deactivationReason: "Wound up",
});

function serve(rows = [active, inactive]) {
  server.use(
    http.get("*/api/v1/admin/companies", () => HttpResponse.json(listBody(rows))),
    http.get("*/api/v1/me", () => HttpResponse.json(techAdminMe())),
  );
}

beforeEach(() => {
  window.localStorage.clear();
  toast.success.mockClear();
  toast.error.mockClear();
});

describe("Companies page", () => {
  it("lists companies with status, set-up progress and counts", async () => {
    serve();
    renderWithDataRouter(<CompaniesPage />, { me: techAdminMe(), route: "/admin/companies" });
    const row = (await screen.findByText("V. D. Tiwari & Co.")).closest("tr")!;
    expect(within(row).getByText("VDTC")).toBeInTheDocument();
    expect(within(row).getByText("Active")).toBeInTheDocument();
    expect(within(row).getByText(/Mail server:/)).toHaveTextContent("Mail server: Done");
    expect(within(row).getByText(/Sender:/)).toHaveTextContent("Sender: To do");
    expect(within(row).getByText("01-11-2026")).toBeInTheDocument();
    const other = screen.getByText("Vite Knowledge Pvt. Ltd.").closest("tr")!;
    expect(within(other).getByText("Inactive")).toBeInTheDocument();
  });

  it("disables Open for an inactive company and opens an active one's settings", async () => {
    serve();
    const user = userEvent.setup();
    const { router } = renderWithDataRouter(<CompaniesPage />, {
      me: techAdminMe(),
      route: "/admin/companies",
    });
    await screen.findByText("V. D. Tiwari & Co.");
    expect(screen.getByRole("button", { name: "Open settings Vite Knowledge Pvt. Ltd." })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Open settings V. D. Tiwari & Co." }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/c/vdtc/settings/company"));
  });

  it("deactivates with a reason and tells members they lose access", async () => {
    serve();
    let body: unknown = null;
    let key: string | null = null;
    server.use(
      http.post("*/api/v1/admin/companies/c-1/deactivate", async ({ request }) => {
        body = await request.json();
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json({ ...active, status: "inactive" });
      }),
    );
    const user = userEvent.setup();
    renderWithDataRouter(<CompaniesPage />, { me: techAdminMe(), route: "/admin/companies" });
    await screen.findByText("V. D. Tiwari & Co.");
    await user.click(screen.getByRole("button", { name: "Deactivate V. D. Tiwari & Co." }));
    const dialog = await screen.findByRole("dialog", { name: /Deactivate V\. D\. Tiwari/ });
    expect(within(dialog).getByText(/lose access at once/i)).toBeInTheDocument();
    // A short reason is refused and announced.
    await user.type(within(dialog).getByLabelText(/Reason/), "no");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate company" }));
    expect(await within(dialog).findByText(/at least 5 characters/)).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText(/Reason/));
    await user.type(within(dialog).getByLabelText(/Reason/), "Closed down");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate company" }));
    await waitFor(() => expect(body).toEqual({ reason: "Closed down" }));
    expect(key).toBeTruthy();
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
  });

  it("shows the published jobs when the server refuses", async () => {
    serve();
    server.use(
      http.post("*/api/v1/admin/companies/c-1/deactivate", () =>
        problem(
          409,
          "COMPANY_HAS_PUBLISHED_JOBS",
          'Close the published jobs first ("Audit Associate"; "Audit Associate"; "Tax Manager"; and more).',
          { fieldErrors: { jobs: ["Audit Associate", "Audit Associate", "Tax Manager"] } },
        ),
      ),
    );
    const user = userEvent.setup();
    renderWithDataRouter(<CompaniesPage />, { me: techAdminMe(), route: "/admin/companies" });
    await screen.findByText("V. D. Tiwari & Co.");
    await user.click(screen.getByRole("button", { name: "Deactivate V. D. Tiwari & Co." }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Reason/), "Closed down");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate company" }));
    const list = await within(dialog).findByRole("list", { name: "Published jobs" });
    // Two posts with the same title are both listed; a capped list says so.
    expect(within(list).getAllByText("Audit Associate")).toHaveLength(2);
    expect(within(list).getByText("Tax Manager")).toBeInTheDocument();
    expect(within(list).getByText(/and more/)).toBeInTheDocument();
    expect(within(dialog).getByRole("alert")).toHaveTextContent(/still has published jobs/);
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("reactivates an inactive company after confirming", async () => {
    serve();
    let called = false;
    server.use(
      http.post("*/api/v1/admin/companies/c-2/reactivate", () => {
        called = true;
        return HttpResponse.json({ ...inactive, status: "active" });
      }),
    );
    const user = userEvent.setup();
    renderWithDataRouter(<CompaniesPage />, { me: techAdminMe(), route: "/admin/companies" });
    await screen.findByText("Vite Knowledge Pvt. Ltd.");
    await user.click(screen.getByRole("button", { name: "Reactivate Vite Knowledge Pvt. Ltd." }));
    await user.click(await screen.findByRole("button", { name: "Reactivate" }));
    await waitFor(() => expect(called).toBe(true));
  });

  it("has no serious accessibility problems", async () => {
    serve();
    const { container } = renderWithDataRouter(<CompaniesPage />, {
      me: techAdminMe(),
      route: "/admin/companies",
    });
    await screen.findByText("V. D. Tiwari & Co.");
    expect(await axeViolations(container)).toEqual([]);
  });
});

import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp, renderWithProviders } from "@/test/render";
import { todayIst } from "@/shared/utils/format";
import HomePage from "./HomePage";
import { navItems } from "./nav";

vi.setConfig({ testTimeout: 20_000 });

const API = "*/api/v1/c/vdtc";
const list = (count: number, results: unknown[] = []) =>
  HttpResponse.json({ results, nextCursor: null, prevCursor: null, count });

const soon = new Date(Date.now() + 2 * 60 * 60 * 1000).toISOString();
const interview = {
  id: "i1",
  applicationId: "a1",
  number: "VDTC-AUD-2026-0042",
  candidateName: "Asha Rao",
  jobId: "j1",
  jobTitle: "Audit Associate",
  roundNo: 1,
  roundName: "Technical",
  startsAt: soon,
  durationMinutes: 30,
  mode: "in_person",
  venue: "Office",
  meetingUrl: "",
  candidateNote: "",
  state: "scheduled",
  response: "awaiting",
  responseReason: "",
  respondedAt: null,
  responseSource: null,
  batchId: null,
  invitedAt: null,
  flagged: false,
};

interface Seen {
  urls: URL[];
}

function mockApi(counts: { interviews?: number; applied?: number; submitted?: number } = {}): Seen {
  const seen: Seen = { urls: [] };
  server.use(
    http.get(`${API}/setup-status`, () =>
      HttpResponse.json({
        smtpOk: true,
        domainsOk: true,
        senderOk: true,
        complete: true,
        missing: [],
      }),
    ),
    http.get(`${API}/interviews`, ({ request }) => {
      const url = new URL(request.url);
      seen.urls.push(url);
      if (url.searchParams.get("sort") === "startsAt") return list(1, [interview]);
      if (url.searchParams.get("response") === "awaiting") return list(1);
      return list(counts.interviews ?? 0);
    }),
    http.get(`${API}/applications`, ({ request }) => {
      const url = new URL(request.url);
      seen.urls.push(url);
      return list(url.searchParams.get("stage") === "applied" ? 0 : (counts.applied ?? 0));
    }),
    http.get(`${API}/requisitions`, ({ request }) => {
      seen.urls.push(new URL(request.url));
      return list(counts.submitted ?? 0);
    }),
    http.get(`${API}/jobs`, () => list(0)),
    http.get(`${API}/outbound-messages`, () => list(0)),
  );
  return seen;
}

const hrAdmin = () =>
  makeMe({
    companies: [
      makeCompany({
        permissions: [
          "interviews.view",
          "applications.read",
          "requisitions.view",
          "requisitions.approve",
          "jobs.view",
          "jobs.approve",
          "messages.log.view",
        ],
      }),
    ],
  });

function renderHome(me = hrAdmin()) {
  return renderWithProviders(<HomePage />, { me, route: "/c/vdtc/", path: "/c/:company/" });
}

describe("Home", () => {
  it("shows the key numbers, only the attention rows that have items, and the next interviews", async () => {
    const seen = mockApi({ interviews: 3, applied: 12, submitted: 2 });
    const { container } = renderHome();

    const numbers = await screen.findByRole("region", { name: "Key numbers" });
    const today = within(numbers).getByRole("link", { name: /Interviews today/ });
    expect(await within(today).findByText("3")).toBeVisible();
    expect(today).toHaveAttribute("href", "/c/vdtc/interviews?when=today");
    expect(
      await within(numbers).findByRole("link", { name: /Applications this month\s*12/ }),
    ).toBeVisible();

    const attention = await screen.findByRole("region", { name: "Needs attention" });
    expect(
      within(attention).getByRole("link", { name: /Requisitions waiting for approval\s*2/ }),
    ).toHaveAttribute("href", "/c/vdtc/requisitions?requisitions.state=submitted");
    expect(
      within(attention).getByRole("link", { name: /not answered an interview/ }),
    ).toBeVisible();
    expect(within(attention).queryByText(/Jobs closing/)).not.toBeInTheDocument();
    expect(within(attention).queryByText(/Emails that failed/)).not.toBeInTheDocument();

    const upcoming = screen.getByRole("region", { name: "Upcoming interviews" });
    expect(
      await within(upcoming).findByRole("link", { name: "VDTC-AUD-2026-0042" }),
    ).toHaveAttribute("href", "/c/vdtc/applicants?open=a1&tab=interviews");
    expect(within(upcoming).getByText("Awaiting answer")).toBeVisible();

    // Counts come from the existing lists, with IST calendar days.
    const day = todayIst();
    expect(
      seen.urls.some(
        (u) =>
          u.pathname.endsWith("/interviews") &&
          u.searchParams.get("startsAt_from") === day &&
          u.searchParams.get("startsAt_to") === day &&
          u.searchParams.get("state") === "scheduled",
      ),
    ).toBe(true);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("hides the attention table when nothing needs attention, and says what to do with no interviews", async () => {
    mockApi();
    server.use(http.get(`${API}/interviews`, () => list(0)));
    renderHome();
    const upcoming = await screen.findByRole("region", { name: "Upcoming interviews" });
    expect(
      await within(upcoming).findByText(/No interviews in the next 7 days\. Schedule one from/),
    ).toBeVisible();
    expect(within(upcoming).getByRole("link", { name: "Applicants" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Needs attention" })).not.toBeInTheDocument();
  });

  it("shows a panel member only the interview cards", async () => {
    const seen = mockApi({ interviews: 1 });
    renderHome(makeMe({ companies: [makeCompany({ permissions: ["interviews.view"] })] }));
    const numbers = await screen.findByRole("region", { name: "Key numbers" });
    expect(within(numbers).getByRole("link", { name: /Interviews today/ })).toBeVisible();
    expect(within(numbers).queryByText("Applications this month")).not.toBeInTheDocument();
    // Applicant links are plain text without applications.read.
    const upcoming = screen.getByRole("region", { name: "Upcoming interviews" });
    expect(await within(upcoming).findByText("VDTC-AUD-2026-0042")).toBeVisible();
    expect(within(upcoming).queryByRole("link", { name: "VDTC-AUD-2026-0042" })).toBeNull();
    expect(seen.urls.some((u) => u.pathname.endsWith("/requisitions"))).toBe(false);
    expect(seen.urls.some((u) => u.pathname.endsWith("/applications"))).toBe(false);
  });

  it("is the first menu item and opens at the company root", async () => {
    expect(navItems[0]).toMatchObject({ id: "home", to: "", section: "Main" });
    mockApi();
    const me = hrAdmin();
    server.use(...sessionHandlers(me));
    renderApp(registry, { route: "/c/vdtc/", me });
    expect(await screen.findByRole("heading", { level: 1, name: "Home" })).toBeVisible();
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    // Home is "end"-matched: it is not marked current on other screens.
    expect(within(nav).getByRole("link", { name: "Requisitions" })).not.toHaveAttribute(
      "aria-current",
    );
  });
});

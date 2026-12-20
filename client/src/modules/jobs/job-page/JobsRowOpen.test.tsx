import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLocation } from "react-router";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import JobsPage from "../pages/JobsPage";

vi.setConfig({ testTimeout: 60_000 });
beforeEach(() => window.localStorage.clear());

const row = (id: string, state: string) => ({
  id,
  title: `Post ${state}`,
  slug: id,
  state,
  departmentId: "d1",
  departmentName: "Audit",
  locations: [],
  openings: 1,
  hiredCount: 0,
  hiringManagerName: null,
  closingAt: null,
  closingDate: null,
  applicationsCount: 0,
  updatedAt: "2026-11-30T09:00:00Z",
  publicUrl: "http://localhost/x",
});

function Host() {
  const { pathname } = useLocation();
  return pathname === "/c/vdtc/jobs" ? <JobsPage /> : <p data-testid="where">{pathname}</p>;
}

describe("Jobs list row click", () => {
  it.each([
    ["draft", "/c/vdtc/jobs/j-draft/build"],
    ["in_review", "/c/vdtc/jobs/j-in_review/build"],
    ["approved", "/c/vdtc/jobs/j-approved/build"],
    ["published", "/c/vdtc/jobs/j-published"],
    ["paused", "/c/vdtc/jobs/j-paused"],
    ["closed", "/c/vdtc/jobs/j-closed"],
    ["archived", "/c/vdtc/jobs/j-archived"],
  ])("a %s post opens %s", async (state, target) => {
    server.use(
      http.get("*/api/v1/c/vdtc/jobs", () =>
        HttpResponse.json({
          results: [row(`j-${state}`, state)],
          nextCursor: null,
          prevCursor: null,
          count: 1,
        }),
      ),
    );
    renderWithProviders(<Host />, {
      me: makeMe({ companies: [makeCompany({ permissions: ["jobs.view"] })] }),
      route: "/c/vdtc/jobs",
      path: "/c/:company/*",
    });
    const user = userEvent.setup();
    await user.click(await screen.findByText(`Post ${state}`));
    expect(await screen.findByTestId("where")).toHaveTextContent(target);
  });
});

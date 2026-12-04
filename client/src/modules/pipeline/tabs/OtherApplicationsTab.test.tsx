import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/msw";
import { OtherApplicationsTab } from "./OtherApplicationsTab";
import { ALL_PERMISSIONS, makeDetail } from "../testData";

vi.setConfig({ testTimeout: 30_000 });

function show() {
  const me = makeMe({ companies: [makeCompany({ permissions: ALL_PERMISSIONS })] });
  return renderWithProviders(
    <OtherApplicationsTab company="vdtc" application={makeDetail(1)} />,
    { me, route: "/c/vdtc/applicants", path: "/c/:company/applicants" },
  );
}

describe("OtherApplicationsTab", () => {
  it("shows company, job, number, stage and a DD-MM-YYYY date, with no links", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1/other-applications", () =>
        HttpResponse.json({
          results: [
            {
              companyName: "Vite Knowledge Pvt. Ltd.",
              companySlug: "vite",
              jobTitle: "Tax Analyst",
              number: "VITE-TAX-2026-0007",
              stageLabel: "Partner round",
              appliedAt: "2026-11-05T09:00:00Z",
            },
          ],
        }),
      ),
    );
    show();
    const table = await screen.findByRole("table", { name: /other applications by candidate 1/i });
    const cells = within(table).getAllByRole("cell");
    expect(cells.map((c) => c.textContent)).toEqual([
      "Vite Knowledge Pvt. Ltd.",
      "Tax Analyst",
      "VITE-TAX-2026-0007",
      "Partner round",
      "05-11-2026",
    ]);
    expect(within(table).queryByRole("link")).toBeNull();
  });

  it("says so when the candidate has no other applications", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1/other-applications", () =>
        HttpResponse.json({ results: [] }),
      ),
    );
    show();
    expect(await screen.findByText(/no other applications in any company/i)).toBeInTheDocument();
  });

  it("reports a load failure", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1/other-applications", () =>
        HttpResponse.json({ code: "NOT_FOUND", title: "Not found", detail: "" }, { status: 404 }),
      ),
    );
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i);
  });
});

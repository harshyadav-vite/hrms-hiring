import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { makeJob } from "./jobs.test";
import JobPosterPage from "./pages/JobPosterPage";

describe("job poster (F14)", () => {
  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => "blob:qr");
    URL.revokeObjectURL = vi.fn();
  });

  function renderPoster(route: string) {
    server.use(
      http.get("*/api/v1/c/vdtc/jobs/j1", () => HttpResponse.json(makeJob({ state: "published" }))),
      http.get(
        "*/api/v1/c/vdtc/jobs/j1/qr/svg",
        () =>
          new HttpResponse("<svg xmlns='http://www.w3.org/2000/svg'></svg>", {
            headers: { "Content-Type": "image/svg+xml" },
          }),
      ),
    );
    const me = makeMe({ companies: [makeCompany({ permissions: ["jobs.view"] })] });
    return renderWithProviders(<JobPosterPage />, { me, route, path: "/print/jobs/:id/poster" });
  }

  it("shows the title, the QR code, the public link and a print button", async () => {
    renderPoster("/print/jobs/j1/poster?company=vdtc");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Senior Auditor" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("img", { name: "QR code to apply for Senior Auditor" }),
    ).toHaveAttribute("src", "blob:qr");
    expect(
      screen.getByText("http://localhost:5173/careers/vdtc/jobs/senior-auditor"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Print poster" })).toBeInTheDocument();
    expect(screen.getByText(/Printed by .* · Confidential/)).toBeInTheDocument();
  });

  it("refuses a company the user does not belong to", async () => {
    renderPoster("/print/jobs/j1/poster?company=other");
    expect(await screen.findByText(/not found/i)).toBeInTheDocument();
  });
});

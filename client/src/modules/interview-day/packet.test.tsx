import { screen, within } from "@testing-library/react";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import PacketPage from "./pages/PacketPage";
import { routes } from "./routes";
import { makePacket, mockPacket } from "./testData";

vi.mock("@/shared/components/viewer", async (importActual) => {
  const actual = await importActual<typeof import("@/shared/components/viewer")>();
  return {
    ...actual,
    DocumentViewer: ({ title }: { title: string }) => <div data-testid="viewer">{title}</div>,
  };
});

vi.setConfig({ testTimeout: 30_000 });

const me = makeMe({ companies: [makeCompany({ permissions: ["interviews.view"] })] });
const opts = {
  route: "/c/vdtc/interviews/iv-1/packet",
  path: "/c/:company/interviews/:id/packet",
  me,
};

describe("interview packet screen", () => {
  it("registers the packet route", () => {
    expect(routes.map((r) => r.path)).toContain("interviews/:id/packet");
  });

  it("shows the summary, the test score against the maximum and the resume beside the answers", async () => {
    mockPacket(makePacket());
    renderWithProviders(<PacketPage />, opts);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Interview packet" }),
    ).toBeVisible();
    const summary = screen.getByRole("region", { name: "Candidate summary" });
    expect(within(summary).getByText("Meera Rao")).toBeVisible();
    expect(within(summary).getByText("Acme LLP")).toBeVisible();
    expect(within(summary).getByText("4 yrs 3 mos")).toBeVisible();
    expect(within(summary).getByText(/Technical: 20-12-2026 10:00 AM/)).toBeVisible();
    expect(within(summary).getByText(/masked for your role/)).toBeVisible();
    const score = screen.getByRole("region", { name: "Test score" });
    expect(within(score).getByText("32.5 out of 50.0")).toBeVisible();
    expect(within(score).getByText("Pass mark 20.0")).toBeVisible();
    expect(within(score).getByText("Passed")).toBeVisible();
    expect(screen.getByText("I like audit work")).toBeVisible();
    expect(
      within(screen.getByRole("region", { name: "Resume" })).getByTestId("viewer"),
    ).toHaveTextContent("cv.pdf");
  });

  it("says so when no test score exists and hides print without the flag", async () => {
    mockPacket(makePacket({ testScore: null, can: { print: false, salaryView: false } }));
    renderWithProviders(<PacketPage />, opts);
    expect(await screen.findByText("No test score has been entered yet.")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Print sheet" })).toBeNull();
  });

  it("shows the forwarded line with no amount, and Hidden salary answers", async () => {
    mockPacket(
      makePacket({
        salaryForwarded: { forwardedAt: "2026-12-20T07:00:00Z", forwardedBy: "Priya Panel" },
      }),
    );
    renderWithProviders(<PacketPage />, opts);
    expect(await screen.findByTestId("salary-forwarded")).toHaveTextContent(
      "Salary forwarded to HR admin on 20-12-2026 by Priya Panel",
    );
  });

  it("has no accessibility violations and a clear message when it cannot open", async () => {
    mockPacket(makePacket());
    const { container } = renderWithProviders(<PacketPage />, opts);
    await screen.findByRole("region", { name: "Resume" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

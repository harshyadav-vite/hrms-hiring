import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { routes } from "./routes";
import InterviewDayPage from "./pages/InterviewDayPage";
import { makeDay, makeSlot, mockDay } from "./testData";

vi.setConfig({ testTimeout: 30_000 });

const me = makeMe({
  companies: [makeCompany({ permissions: ["interviews.view", "interviews.attendance"] })],
});
const opts = {
  route: "/c/vdtc/interviews/day/batch-1",
  path: "/c/:company/interviews/day/:batchId",
  me,
};

describe("interview day screen", () => {
  it("registers the day route for interviews.view", () => {
    expect(routes.map((r) => [r.path, r.permission])).toContainEqual([
      "interviews/day/:batchId",
      "interviews.view",
    ]);
  });

  it("lists candidates in the given order with times in 12-hour IST and a count line", async () => {
    mockDay(
      makeDay({
        slots: [
          makeSlot(1, { candidateName: "Meera Rao", attendance: "present" }),
          makeSlot(2, { candidateName: "Arun Das", startsAt: "2026-12-20T05:00:00Z" }),
        ],
      }),
    );
    renderWithProviders(<InterviewDayPage />, opts);
    expect(await screen.findByRole("heading", { level: 1, name: "Interview day" })).toBeVisible();
    expect(screen.getByText(/Audit Associate · Technical · 20-12-2026/)).toBeVisible();
    const items = within(
      screen.getByRole("list", { name: /candidates in slot order/i }),
    ).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]!).getByText("Meera Rao")).toBeVisible();
    expect(within(items[0]!).getByText("10:00 AM")).toBeVisible();
    expect(within(items[1]!).getByText("10:30 AM")).toBeVisible();
    expect(
      screen.getByText(/2 candidates · 1 present · 0 absent · 1 not marked yet/),
    ).toBeVisible();
    expect(within(items[0]!).getByRole("button", { name: "Present" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("marks a candidate absent with one press and sends nothing for the value already set", async () => {
    const log = mockDay(
      makeDay({ slots: [makeSlot(1, { candidateName: "Meera Rao", attendance: "present" })] }),
    );
    const user = userEvent.setup();
    renderWithProviders(<InterviewDayPage />, opts);
    const group = await screen.findByRole("group", { name: "Attendance of Meera Rao" });
    await user.click(within(group).getByRole("button", { name: "Present" }));
    expect(log).toHaveLength(0); // already present: no request
    await user.click(within(group).getByRole("button", { name: "Absent" }));
    await waitFor(() => expect(log).toHaveLength(1));
    expect(log[0]?.url).toBe("/api/v1/c/vdtc/interviews/iv-1/attendance");
    expect(log[0]?.body).toEqual({ attendance: "absent" });
  });

  it("disables the toggles without the key, for a cancelled slot and for a closed application", async () => {
    mockDay(
      makeDay({
        can: { attendance: false, packet: true, scores: false },
        slots: [makeSlot(1, { candidateName: "Meera Rao" })],
      }),
    );
    const first = renderWithProviders(<InterviewDayPage />, opts);
    const g1 = await screen.findByRole("group", { name: "Attendance of Meera Rao" });
    expect(within(g1).getByRole("button", { name: "Present" })).toBeDisabled();
    expect(screen.queryByRole("link", { name: "Test scores" })).toBeNull();
    first.unmount();

    mockDay(
      makeDay({
        slots: [
          makeSlot(1, { candidateName: "Meera Rao", state: "postponed" }),
          makeSlot(2, { candidateName: "Arun Das", isOpen: false }),
        ],
      }),
    );
    renderWithProviders(<InterviewDayPage />, opts);
    const a = await screen.findByRole("group", { name: "Attendance of Meera Rao" });
    const b = await screen.findByRole("group", { name: "Attendance of Arun Das" });
    expect(within(a).getByRole("button", { name: "Absent" })).toBeDisabled();
    expect(within(b).getByRole("button", { name: "Absent" })).toBeDisabled();
  });

  it("links to each packet and has no accessibility violations", async () => {
    mockDay(makeDay());
    const { container } = renderWithProviders(<InterviewDayPage />, opts);
    const link = await screen.findByRole("link", { name: "Open packet of Candidate 1" });
    expect(link).toHaveAttribute("href", "/c/vdtc/interviews/iv-1/packet");
    expect(screen.getByRole("link", { name: "Test scores" })).toHaveAttribute(
      "href",
      "/c/vdtc/interviews/day/batch-1/scores",
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it("shows a message when the day cannot be opened", async () => {
    const { server } = await import("@/test/msw");
    const { http, HttpResponse } = await import("msw");
    server.use(
      http.get("*/api/v1/c/vdtc/interview-batches/:id", () =>
        HttpResponse.json(
          { code: "NOT_FOUND", title: "Not found", detail: "No", traceId: "t" },
          { status: 404 },
        ),
      ),
    );
    renderWithProviders(<InterviewDayPage />, opts);
    expect(await screen.findByText("This interview day could not be opened")).toBeVisible();
  });
});

import { renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { Providers, renderWithProviders } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { SentHistoryIcon } from "./SentHistoryIcon";
import type { SentSummary } from "./types";
import { useRepeatSendCheck } from "./useRepeatSendCheck";

const messages = [
  {
    id: "m1",
    queuedAt: "2026-11-28T04:00:00Z",
    sentAt: "2026-11-28T04:01:00Z",
    emailType: "application_received",
    typeLabel: "Application received",
    subject: "We received your application",
    fromEmail: "hr@vdtc.co.in",
    triggeredBy: "System",
    state: "sent",
    channel: "email",
  },
  {
    id: "m2",
    queuedAt: "2026-11-30T09:00:00Z",
    sentAt: "2026-11-30T09:00:30Z",
    emailType: "interview_invitation",
    typeLabel: "Interview invitation",
    subject: "Interview on 02 Dec 2026",
    fromEmail: "hr@vdtc.co.in",
    triggeredBy: "Meera Shah",
    state: "failed",
    channel: "email",
  },
];

function summary(): SentSummary {
  return {
    total: 20,
    byType: [{ emailType: "interview_invitation", label: "Interview invitation", count: 14 }],
    alreadySent: Array.from({ length: 14 }, (_, i) => ({
      applicationId: `a-${i}`,
      number: `VDTC-AUD-2026-${String(i + 1).padStart(4, "0")}`,
      candidateName: `Candidate ${i + 1}`,
      lastSentAt: "2026-11-30T09:00:00Z",
    })),
    sentWithin24h: ["a-0", "a-1"],
  };
}

function mockApis() {
  const seen: { listType: string | null; summaryBody: unknown } = {
    listType: null,
    summaryBody: null,
  };
  server.use(
    http.get("*/api/v1/c/vdtc/applications/app-1/messages", ({ request }) => {
      seen.listType = new URL(request.url).searchParams.get("type");
      return HttpResponse.json({ results: messages });
    }),
    http.post("*/api/v1/c/vdtc/messages/summary", async ({ request }) => {
      seen.summaryBody = await request.json();
      return HttpResponse.json(summary());
    }),
  );
  return seen;
}

describe("SentHistoryIcon", () => {
  it("has the accessible name 'Emails already sent' and renders nothing without permission", () => {
    const first = renderWithProviders(<SentHistoryIcon company="vdtc" applicationId="app-1" />);
    expect(screen.getByRole("button", { name: "Emails already sent" })).toBeInTheDocument();
    first.unmount();
    const second = renderWithProviders(
      <SentHistoryIcon company="vdtc" applicationId="app-1" canView={false} />,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(second.container).toBeEmptyDOMElement();
  });

  it("lists a single applicant's emails newest first on hover", async () => {
    const seen = mockApis();
    renderWithProviders(<SentHistoryIcon company="vdtc" applicationId="app-1" />);
    await userEvent.hover(screen.getByRole("button", { name: "Emails already sent" }));
    const list = await screen.findByRole("list", { name: "Emails sent, newest first" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("30-11-2026 02:30 PM");
    expect(items[0]).toHaveTextContent("Interview invitation");
    expect(items[0]).toHaveTextContent("Interview on 02 Dec 2026");
    expect(items[0]).toHaveTextContent("hr@vdtc.co.in");
    expect(items[0]).toHaveTextContent("Triggered by Meera Shah");
    expect(items[0]).toHaveTextContent("Failed");
    expect(items[1]).toHaveTextContent("28-11-2026");
    expect(items[1]).toHaveTextContent("Sent");
    expect(
      within(items[0] as HTMLElement).getByRole("link", { name: "View message" }),
    ).toHaveAttribute("href", "/c/vdtc/settings/send-log?message=m2");
    expect(seen.listType).toBeNull();
    expect(await axeViolations(screen.getByRole("dialog", { name: "Email history" }))).toEqual([]);
  });

  it("filters by email type when given", async () => {
    const seen = mockApis();
    renderWithProviders(
      <SentHistoryIcon company="vdtc" applicationId="app-1" emailType="interview_invitation" />,
    );
    await userEvent.hover(screen.getByRole("button", { name: "Emails already sent" }));
    await screen.findByRole("list", { name: "Emails sent, newest first" });
    expect(seen.listType).toBe("interview_invitation");
  });

  it("opens on keyboard focus, pins on click, closes with Escape and returns focus", async () => {
    mockApis();
    renderWithProviders(<SentHistoryIcon company="vdtc" applicationId="app-1" />);
    const user = userEvent.setup();
    await user.tab();
    const button = screen.getByRole("button", { name: "Emails already sent" });
    expect(button).toHaveFocus();
    expect(await screen.findByRole("dialog", { name: "Email history" })).toBeInTheDocument();
    await user.click(button); // pin
    await user.unhover(button);
    await new Promise((r) => setTimeout(r, 300));
    expect(screen.getByRole("dialog", { name: "Email history" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Email history" })).toBeNull());
    expect(button).toHaveFocus();
  });

  it("closes after the pointer leaves when it was not pinned", async () => {
    mockApis();
    renderWithProviders(<SentHistoryIcon company="vdtc" applicationId="app-1" />);
    const user = userEvent.setup();
    const button = screen.getByRole("button", { name: "Emails already sent" });
    await user.hover(button);
    await screen.findByRole("dialog", { name: "Email history" });
    await user.unhover(button);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Email history" })).toBeNull());
  });

  it("summarises a bulk selection: '14 of 20 already have an interview invitation'", async () => {
    const seen = mockApis();
    const ids = Array.from({ length: 20 }, (_, i) => `a-${i}`);
    renderWithProviders(
      <SentHistoryIcon company="vdtc" applicationIds={ids} emailType="interview_invitation" />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Emails already sent" }));
    expect(
      await screen.findByText("14 of 20 already have an interview invitation"),
    ).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Applicants who already have this email" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(14);
    expect(within(list).getByText("VDTC-AUD-2026-0001 · Candidate 1")).toBeInTheDocument();
    expect(
      screen.getByText(/2 of these were sent the same email in the last 24 hours/),
    ).toBeInTheDocument();
    expect(seen.summaryBody).toEqual({ applicationIds: ids, emailType: "interview_invitation" });
  });
});

describe("useRepeatSendCheck", () => {
  const wrapper = ({ children }: { children: ReactNode }) => <Providers>{children}</Providers>;

  it("returns the applications emailed within 24 hours", async () => {
    mockApis();
    const { result } = renderHook(
      () => useRepeatSendCheck("vdtc", ["a-0", "a-1", "a-2"], "interview_invitation"),
      { wrapper },
    );
    await waitFor(() => expect(result.current.recentIds).toEqual(["a-0", "a-1"]));
    expect(result.current.isLoading).toBe(false);
  });

  it("does nothing without an email type", () => {
    const { result } = renderHook(() => useRepeatSendCheck("vdtc", ["a-0"], undefined), {
      wrapper,
    });
    expect(result.current).toEqual({ recentIds: [], isLoading: false });
  });
});

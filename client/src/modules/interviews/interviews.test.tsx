import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import dayjs from "dayjs";
import { http, HttpResponse } from "msw";
import { makeRow } from "@/modules/pipeline/testData";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { applicantActions } from "./applicantActions";
import { applicantTabs } from "./applicantTabs";
import {
  RescheduleDialog,
  ReasonDialog,
  ResponseDialog,
} from "./components/InterviewActionDialogs";
import { InterviewsTab } from "./components/InterviewsTab";
import { ScheduleBulkDialog } from "./components/ScheduleBulkDialog";
import { ScheduleSingleDialog } from "./components/ScheduleSingleDialog";
import { StatusInterviewsSectionView } from "./components/StatusInterviewsSection";
import InterviewsPage from "./pages/InterviewsPage";
import { REASON_MAX } from "./schemas";
import { statusSections } from "./statusSections";
import {
  MANAGE_PERMISSIONS,
  makeInterview,
  makeStatusItem,
  mockInterviewApi,
  type Posted,
} from "./testData";

vi.setConfig({ testTimeout: 30_000 });

function me(permissions = MANAGE_PERMISSIONS) {
  return makeMe({ companies: [makeCompany({ permissions })] });
}
const opts = { route: "/c/vdtc/interviews", path: "/c/:company/interviews" };
const future = () => dayjs().add(10, "day").format("DD-MM-YYYY");
const futureIso = () => dayjs().add(10, "day").format("YYYY-MM-DD");

function lastWrite(log: Posted[], suffix: string): Posted {
  const found = [...log].reverse().find((p) => p.url.endsWith(suffix));
  if (!found) throw new Error(`no write to ${suffix}; saw ${log.map((p) => p.url).join(", ")}`);
  return found;
}

describe("registrations", () => {
  it("registers the action, the tab and the status section under the contract ids", () => {
    expect(applicantActions.map((a) => a.id)).toEqual(["schedule-interview"]);
    const action = applicantActions[0];
    expect(action?.permission).toBe("interviews.manage");
    expect(action?.sendsEmailType).toBe("interview_invitation");
    expect(action?.Single && action.Bulk).toBeTruthy();
    expect(applicantTabs.map((t) => [t.id, t.order])).toEqual([["interviews", 40]]);
    expect(statusSections.map((s) => [s.id, s.order])).toEqual([["interviews", 10]]);
  });

  it("is eligible from shortlisted, a custom sub-stage and interview only", () => {
    const eligible = applicantActions[0]?.eligible;
    const row = (stage: string, isOpen = true) =>
      makeRow(1, { stage, isOpen }) as unknown as Parameters<NonNullable<typeof eligible>>[0];
    expect(eligible?.(row("shortlisted"))).toBe(true);
    expect(eligible?.(row("custom:abc"))).toBe(true);
    expect(eligible?.(row("interview"))).toBe(true);
    expect(eligible?.(row("applied"))).not.toBe(true);
    expect(eligible?.(row("rejected", false))).not.toBe(true);
  });
});

describe("ScheduleSingleDialog", () => {
  it("sends the IST start as a UTC instant with the place, once", async () => {
    const log = mockInterviewApi();
    const done = vi.fn();
    renderWithProviders(
      <ScheduleSingleDialog
        company="vdtc"
        application={makeRow(1, { stage: "shortlisted" })}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interview/ });
    await within(dialog).findByRole("option", { name: "Technical" });
    await user.selectOptions(within(dialog).getByLabelText(/^Round/), "1");
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Start time/), "10:15 AM");
    await user.type(within(dialog).getByLabelText(/^Venue/), "Head office");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    const sent = lastWrite(log, "/applications/app-1/interviews");
    expect(sent.body).toMatchObject({
      roundNo: 1,
      startsAt: `${futureIso()}T04:45:00Z`, // 10:15 IST
      durationMinutes: 30,
      mode: "in_person",
      venue: "Head office",
    });
    expect(log.filter((p) => p.url.endsWith("/interviews"))).toHaveLength(1);
  });

  it("needs a venue, and for Virtual an https link", async () => {
    const log = mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    renderWithProviders(
      <ScheduleSingleDialog
        company="vdtc"
        application={makeRow(1, { stage: "shortlisted" })}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Start time/), "10:15 AM");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    expect(await within(dialog).findByText("Enter the venue")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: "Virtual" }));
    await user.type(within(dialog).getByLabelText(/^Meeting link/), "http://insecure.example/x");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    expect(
      await within(dialog).findByText("The link must start with https://"),
    ).toBeInTheDocument();
    expect(log.filter((p) => p.url.endsWith("/interviews"))).toHaveLength(0);
  });

  it("shows the J09 warning when an invitation went out in the last 24 hours", async () => {
    mockInterviewApi();
    server.use(
      http.post("*/api/v1/c/vdtc/messages/summary", () =>
        HttpResponse.json({ total: 1, byType: [], alreadySent: [], sentWithin24h: ["app-1"] }),
      ),
    );
    renderWithProviders(
      <ScheduleSingleDialog
        company="vdtc"
        application={makeRow(1, { stage: "shortlisted" })}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    expect(
      await screen.findByText(/interview invitation was already sent to this candidate/i),
    ).toBeInTheDocument();
  });

  it("shows the server's Already scheduled answer without closing", async () => {
    mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    server.use(
      http.post("*/api/v1/c/vdtc/applications/app-1/interviews", () =>
        HttpResponse.json(
          { code: "CONFLICT", title: "Conflict", detail: "Already scheduled for this round." },
          { status: 409 },
        ),
      ),
    );
    const done = vi.fn();
    renderWithProviders(
      <ScheduleSingleDialog
        company="vdtc"
        application={makeRow(1, { stage: "shortlisted" })}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Start time/), "10:15 AM");
    await user.type(within(dialog).getByLabelText(/^Venue/), "Head office");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    expect(
      await within(dialog).findByText("Already scheduled for this round."),
    ).toBeInTheDocument();
    expect(done).not.toHaveBeenCalled();
  });
});

function slotPreview(rows: { id: string; n: number; time: string | null; why?: string }[]) {
  return {
    jobId: "job-1",
    jobTitle: "Audit Associate",
    slots: rows.map((r) => ({
      applicationId: r.id,
      number: `VDTC-AUD-2026-000${r.n}`,
      candidateName: `Candidate ${r.n}`,
      eligible: r.time !== null,
      reason: r.why ?? "",
      startsAt: r.time,
      endsAt: r.time,
    })),
  };
}

describe("ScheduleBulkDialog", () => {
  async function openBulk(done = vi.fn()) {
    const log = mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    const previews: unknown[] = [];
    server.use(
      http.post("*/api/v1/c/vdtc/interviews/bulk-schedule/preview", async ({ request }) => {
        const body = (await request.json()) as { ids: string[] };
        previews.push(body);
        // 12:30 slot, 13:00-14:00 break: third candidate moves to 14:00 (computed by the server).
        return HttpResponse.json(
          slotPreview([
            { id: "app-1", n: 1, time: `${futureIso()}T07:00:00Z` }, // 12:30 IST
            { id: "app-2", n: 2, time: `${futureIso()}T08:30:00Z` }, // 14:00 IST
            { id: "app-3", n: 3, time: `${futureIso()}T09:00:00Z` }, // 14:30 IST
            { id: "app-4", n: 4, time: null, why: "Already scheduled for this round." },
          ]),
        );
      }),
      http.post("*/api/v1/c/vdtc/interviews/bulk-schedule", async ({ request }) => {
        log.push({
          method: "POST",
          url: "/api/v1/c/vdtc/interviews/bulk-schedule",
          body: await request.json(),
        });
        return HttpResponse.json({
          succeeded: 3,
          failed: 1,
          results: [],
          batchId: "b1",
        });
      }),
    );
    const rows = [1, 2, 3, 4].map((n) => makeRow(n, { stage: "shortlisted" }));
    renderWithProviders(
      <ScheduleBulkDialog
        company="vdtc"
        selection={{ mode: "ids", ids: rows.map((r) => r.id) }}
        rows={rows}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interviews for 4/ });
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^First slot/), "12:30 PM");
    await user.type(within(dialog).getByLabelText(/^Venue/), "Head office");
    await user.type(within(dialog).getByLabelText(/^Break starts/), "1:00 PM");
    await user.type(within(dialog).getByLabelText(/^Break ends/), "2:00 PM");
    return { user, dialog, log, previews, done };
  }

  it("shows the computed slots, lists who cannot be scheduled, and sends the slots as shown", async () => {
    const { user, dialog, log, previews, done } = await openBulk();
    const table = await within(dialog).findByRole("table");
    // Wait for the last recalculation (every typed field recalculates, debounced).
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Send 3 invitations" })).toBeEnabled(),
    );
    const startOf = (name: string) =>
      (within(table).getByLabelText(`Start time for ${name}`) as HTMLInputElement).value;
    await waitFor(() => expect(startOf("Candidate 2")).toBe("02:00 PM")); // after the break
    expect(startOf("Candidate 1")).toBe("12:30 PM");
    expect(startOf("Candidate 3")).toBe("02:30 PM");
    expect(within(dialog).getByText(/1 cannot be scheduled/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Already scheduled for this round/)).toBeInTheDocument();
    expect(previews.length).toBeGreaterThan(0);

    // Retype one slot, then send.
    const field = within(table).getByLabelText("Start time for Candidate 3");
    await user.clear(field);
    await user.type(field, "3:00 PM");
    await user.tab();
    await user.click(within(dialog).getByRole("button", { name: "Send 3 invitations" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    const sent = lastWrite(log, "/interviews/bulk-schedule").body as {
      ids: string[];
      slots: { applicationId: string; startsAt: string }[];
      firstSlot: string;
      gapMinutes: number;
      breakStart: string;
      breakEnd: string;
    };
    expect(sent).toMatchObject({
      firstSlot: "12:30",
      gapMinutes: 30,
      breakStart: "13:00",
      breakEnd: "14:00",
    });
    expect(sent.slots.map((s) => [s.applicationId, s.startsAt.slice(11, 16)])).toEqual([
      ["app-1", "07:00"],
      ["app-2", "08:30"],
      ["app-3", "09:30"], // edited to 15:00 IST
    ]);
    expect(sent.ids).toEqual(["app-1", "app-2", "app-3", "app-4"]);
  });

  it("reorders with the arrows: people swap places, the times stay in order", async () => {
    const { user, dialog, log } = await openBulk();
    const table = await within(dialog).findByRole("table");
    await within(table).findByLabelText("Start time for Candidate 2");
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Send 3 invitations" })).toBeEnabled(),
    );
    await user.click(within(table).getByRole("button", { name: "Move Candidate 2 up" }));
    const rowsNow = within(table).getAllByRole("row").slice(1);
    expect(rowsNow[0]).toHaveTextContent("Candidate 2");
    expect(rowsNow[1]).toHaveTextContent("Candidate 1");
    await user.click(within(dialog).getByRole("button", { name: "Send 3 invitations" }));
    await waitFor(() => expect(log.some((p) => p.url.endsWith("/bulk-schedule"))).toBe(true));
    const sent = lastWrite(log, "/interviews/bulk-schedule").body as {
      slots: { applicationId: string; startsAt: string }[];
    };
    expect(sent.slots.map((s) => [s.applicationId, s.startsAt.slice(11, 16)])).toEqual([
      ["app-2", "07:00"],
      ["app-1", "08:30"],
      ["app-3", "09:00"],
    ]);
  });
});

// BUG-U59-05: the Send button follows the preview exactly. One eligible applicant enables "Send 1
// invitation" (singular); nobody eligible leaves it disabled and says why for each person.
describe("ScheduleBulkDialog with one applicant", () => {
  async function openOne(preview: ReturnType<typeof slotPreview>) {
    const log = mockInterviewApi({ rounds: [{ no: 1, name: "Interview" }] });
    server.use(
      http.post("*/api/v1/c/vdtc/interviews/bulk-schedule/preview", () => HttpResponse.json(preview)),
      http.post("*/api/v1/c/vdtc/interviews/bulk-schedule", async ({ request }) => {
        log.push({
          method: "POST",
          url: "/api/v1/c/vdtc/interviews/bulk-schedule",
          body: await request.json(),
        });
        return HttpResponse.json({ succeeded: 1, failed: 0, results: [], batchId: "b1" });
      }),
    );
    const rows = [makeRow(1, { stage: "shortlisted" })];
    const done = vi.fn();
    renderWithProviders(
      <ScheduleBulkDialog
        company="vdtc"
        selection={{ mode: "ids", ids: rows.map((r) => r.id) }}
        rows={rows}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interviews for 1 applicant/ });
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Venue/), "Head office");
    await user.type(within(dialog).getByLabelText(/^First slot/), "11:00 AM");
    return { user, dialog, log, done };
  }

  it("enables 'Send 1 invitation' for one eligible applicant and sends it", async () => {
    const { user, dialog, log, done } = await openOne(
      slotPreview([{ id: "app-1", n: 1, time: `${futureIso()}T05:30:00Z` }]), // 11:00 IST
    );
    const send = await within(dialog).findByRole("button", { name: "Send 1 invitation" });
    await waitFor(() => expect(send).toBeEnabled());
    expect(within(dialog).getByLabelText("Start time for Candidate 1")).toHaveValue("11:00 AM");
    await user.click(send);
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(lastWrite(log, "/interviews/bulk-schedule").body).toMatchObject({
      ids: ["app-1"],
      firstSlot: "11:00",
      slots: [{ applicationId: "app-1", startsAt: `${futureIso()}T05:30:00Z` }],
    });
  });

  it("keeps Send disabled and gives the reason when the server says nobody can be scheduled", async () => {
    const { dialog } = await openOne(
      slotPreview([{ id: "app-1", n: 1, time: null, why: "Already scheduled for this round." }]),
    );
    expect(
      await within(dialog).findByText("No one in this selection can be scheduled."),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Already scheduled for this round/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Send 0 invitations" })).toBeDisabled();
  });
});

describe("row action dialogs", () => {
  it("postpone needs a reason and posts it", async () => {
    const log = mockInterviewApi();
    const done = vi.fn();
    renderWithProviders(
      <ReasonDialog
        company="vdtc"
        interview={makeInterview(1)}
        kind="postpone"
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Postpone interview/ });
    await user.click(within(dialog).getByRole("button", { name: /Postpone and email/ }));
    expect(await within(dialog).findAllByText("Give a short reason")).not.toHaveLength(0);
    expect(log).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/^Reason/), "Panel unavailable");
    await user.click(within(dialog).getByRole("button", { name: /Postpone and email/ }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(lastWrite(log, "/interviews/iv-1/postpone").body).toMatchObject({
      reason: "Panel unavailable",
      expectedUpdatedAt: "2026-12-03T05:00:00Z",
    });
  });

  it("cancel posts to /cancel", async () => {
    const log = mockInterviewApi();
    renderWithProviders(
      <ReasonDialog
        company="vdtc"
        interview={makeInterview(1)}
        kind="cancel"
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Cancel interview for/ });
    await user.type(within(dialog).getByLabelText(/^Reason/), "Position filled");
    await user.click(within(dialog).getByRole("button", { name: /Cancel interview and email/ }));
    await waitFor(() => expect(log.some((p) => p.url.endsWith("/iv-1/cancel"))).toBe(true));
  });

  it("reschedule patches the new IST time and warns that the answer resets", async () => {
    const log = mockInterviewApi();
    const done = vi.fn();
    renderWithProviders(
      <RescheduleDialog
        company="vdtc"
        interview={makeInterview(1, { response: "confirmed" })}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Reschedule/ });
    expect(within(dialog).getByText(/goes back to Awaiting/)).toBeInTheDocument();
    const date = within(dialog).getByRole("textbox", { name: /^Date/ });
    await user.clear(date);
    await user.type(date, future());
    const time = within(dialog).getByLabelText(/^Start time/);
    await user.clear(time);
    await user.type(time, "4:00 PM");
    await user.click(within(dialog).getByRole("button", { name: /Reschedule and email/ }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    const sent = log.find((p) => p.method === "PATCH");
    expect(sent?.url).toBe("/api/v1/c/vdtc/interviews/iv-1");
    expect(sent?.body).toMatchObject({ startsAt: `${futureIso()}T10:30:00Z`, mode: "in_person" });
  });

  it("a hand-entered decline needs the reason; a confirm does not", async () => {
    const log = mockInterviewApi();
    const done = vi.fn();
    renderWithProviders(
      <ResponseDialog
        company="vdtc"
        interview={makeInterview(1)}
        onDone={done}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Set response/ });
    await user.click(within(dialog).getByRole("radio", { name: "Can't attend" }));
    await user.click(within(dialog).getByRole("button", { name: "Save response" }));
    expect(await within(dialog).findAllByText("Give the reason they gave")).not.toHaveLength(0);
    expect(log).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/^Internal note/), "Family event");
    await user.click(within(dialog).getByRole("button", { name: "Save response" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(lastWrite(log, "/interviews/iv-1/response").body).toEqual({
      response: "declined",
      reason: "Family event",
    });
  });
});

describe("InterviewsPage", () => {
  function listWith(rows: ReturnType<typeof makeInterview>[]) {
    mockInterviewApi();
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({
          results: rows,
          nextCursor: null,
          prevCursor: null,
          count: rows.length,
        }),
      ),
    );
  }

  it("lists answers in words, marks declined rows red, and gates row actions", async () => {
    listWith([
      makeInterview(1, { response: "confirmed", respondedAt: "2026-12-04T05:00:00Z" }),
      makeInterview(2, {
        response: "declined",
        responseReason: "Family event",
        flagged: true,
        respondedAt: "2026-12-04T06:00:00Z",
      }),
      makeInterview(3),
    ]);
    const { container } = renderWithProviders(<InterviewsPage />, { ...opts, me: me() });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Candidate 1");
    expect(within(table).getByText("Confirmed")).toBeInTheDocument();
    expect(within(table).getByText("Declined")).toBeInTheDocument();
    expect(within(table).getByText("Awaiting answer")).toBeInTheDocument();
    expect(within(table).getByText("Family event")).toBeInTheDocument();
    expect(within(table).getAllByText("20-12-2026 10:00 AM")).toHaveLength(3);
    const flagged = within(table).getByText("Candidate 2").closest("tr");
    expect(flagged?.className).toContain("dt-row--danger");
    expect(within(table).getAllByRole("button", { name: /^Reschedule VDTC/ })).toHaveLength(3);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("hides row actions from someone without interviews.manage", async () => {
    listWith([makeInterview(1)]);
    renderWithProviders(<InterviewsPage />, { ...opts, me: me(["interviews.view"]) });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Candidate 1");
    expect(within(table).queryByRole("button", { name: /Reschedule/ })).toBeNull();
  });

  it("offers nothing for a cancelled interview", async () => {
    listWith([makeInterview(1, { state: "cancelled" })]);
    renderWithProviders(<InterviewsPage />, { ...opts, me: me() });
    const table = await screen.findByRole("grid", { name: "Interviews" });
    await within(table).findByText("Cancelled");
    expect(within(table).queryByRole("button", { name: /Reschedule/ })).toBeNull();
  });
});

describe("StatusInterviewsSectionView", () => {
  function publicAnswers() {
    const calls: { url: string; body: unknown }[] = [];
    server.use(
      http.post(
        "*/api/v1/public/applications/tok-1/interviews/:id/confirm",
        async ({ request }) => {
          calls.push({ url: new URL(request.url).pathname, body: await request.json() });
          return HttpResponse.json({ items: [] });
        },
      ),
      http.post(
        "*/api/v1/public/applications/tok-1/interviews/:id/decline",
        async ({ request }) => {
          calls.push({ url: new URL(request.url).pathname, body: await request.json() });
          return HttpResponse.json({ items: [] });
        },
      ),
    );
    return calls;
  }

  it("explains a 409 COMPANY_INACTIVE and asks the page to reload", async () => {
    server.use(
      http.post("*/api/v1/public/applications/tok-1/interviews/:id/confirm", () =>
        HttpResponse.json(
          { code: "COMPANY_INACTIVE", title: "Conflict", detail: "Server wording", traceId: "t" },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const refresh = vi.fn();
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        data={{ items: [makeStatusItem(1)] }}
        refresh={refresh}
      />,
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("This company is no longer accepting changes through this page.")).toBeInTheDocument();
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("shows the card in the documented wording and confirms once", async () => {
    const calls = publicAnswers();
    const refresh = vi.fn();
    const { container } = renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        data={{ items: [makeStatusItem(1)] }}
        refresh={refresh}
      />,
    );
    expect(screen.getByRole("heading", { name: "Your interview" })).toBeInTheDocument();
    expect(screen.getByText(/20 Dec 2026, 10:15 AM to 10:45 AM \(IST\)/)).toBeInTheDocument();
    expect(screen.getByText("Head office, 3rd floor")).toBeInTheDocument();
    expect(screen.getByText("A written test comes first.")).toBeInTheDocument();
    expect(screen.getByText("Bring your ID")).toBeInTheDocument();
    const ics = screen.getByRole("link", { name: "Add to calendar" });
    expect(ics).toHaveAttribute("href", "/api/v1/public/applications/tok-1/interviews/iv-1/ics");
    expect(await axeViolations(container)).toEqual([]);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(calls).toEqual([
      { url: "/api/v1/public/applications/tok-1/interviews/iv-1/confirm", body: {} },
    ]);
    expect(screen.getByRole("status")).toHaveTextContent(/You have confirmed your Technical/);
  });

  it("Can't attend asks for a reason, then declines", async () => {
    const calls = publicAnswers();
    const refresh = vi.fn();
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        data={{ items: [makeStatusItem(1)] }}
        refresh={refresh}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Can't attend" }));
    const dialog = await screen.findByRole("dialog", { name: /why you cannot attend/ });
    await user.click(within(dialog).getByRole("button", { name: "Send" }));
    expect(await within(dialog).findByText("Please give a short reason")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/^Reason/), "Clash with exam");
    await user.click(within(dialog).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(calls).toEqual([
      {
        url: "/api/v1/public/applications/tok-1/interviews/iv-1/decline",
        body: { reason: "Clash with exam" },
      },
    ]);
    expect(screen.getByRole("status")).toHaveTextContent(/cannot attend/);
  });

  it("Can't attend offers the list, sends the picked label and caps typing at 500", async () => {
    const calls = publicAnswers();
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        data={{ items: [makeStatusItem(1)] }}
        refresh={vi.fn()}
        reasonOptions={["Clash with exam", "Unwell"]}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Can't attend" }));
    const dialog = await screen.findByRole("dialog", { name: /why you cannot attend/ });
    await user.selectOptions(within(dialog).getByRole("combobox"), "Unwell");
    await user.click(within(dialog).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]?.body).toEqual({ reason: "Unwell" });
  });

  it("the interview reason limit is 500, the server's", () => {
    expect(REASON_MAX).toBe(500);
  });

  it("offers no buttons once answered, cancelled or postponed", () => {
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        refresh={vi.fn()}
        data={{
          items: [
            makeStatusItem(1, { response: "confirmed", canRespond: false }),
            makeStatusItem(2, { state: "cancelled", canRespond: false }),
            makeStatusItem(3, { state: "postponed", canRespond: false }),
          ],
        }}
      />,
    );
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(screen.getByText("You have confirmed this interview.")).toBeInTheDocument();
    expect(screen.getByText("This interview has been cancelled.")).toBeInTheDocument();
    expect(screen.getByText(/has been postponed/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Add to calendar" })).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Your interviews" })).toBeInTheDocument();
  });

  it("explains a 409 without losing the card", async () => {
    server.use(
      http.post("*/api/v1/public/applications/tok-1/interviews/:id/confirm", () =>
        HttpResponse.json(
          { code: "STATE_NOT_ALLOWED", title: "Not allowed", detail: "x" },
          { status: 409 },
        ),
      ),
    );
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        data={{ items: [makeStatusItem(1)] }}
        refresh={vi.fn()}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText(/can no longer be answered here/)).toBeInTheDocument();
  });

  it("links a meeting URL only when it starts with https://", () => {
    renderWithProviders(
      <StatusInterviewsSectionView
        token="tok-1"
        refresh={vi.fn()}
        data={{
          items: [
            makeStatusItem(1, {
              mode: "virtual",
              venue: "",
              meetingUrl: "https://meet.example.test/x",
            }),
            makeStatusItem(2, { mode: "virtual", venue: "", meetingUrl: "javascript:alert(1)" }),
          ],
        }}
      />,
    );
    expect(screen.getByRole("link", { name: "https://meet.example.test/x" })).toBeInTheDocument();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /javascript/ })).toBeNull();
  });

  it("renders nothing without interviews", () => {
    const { container } = renderWithProviders(
      <StatusInterviewsSectionView token="tok-1" data={null} refresh={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("InterviewsTab", () => {
  it("lists the application's interviews with their answers", async () => {
    mockInterviewApi();
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", ({ request }) => {
        expect(new URL(request.url).searchParams.get("applicationId")).toBe("app-1");
        return HttpResponse.json({
          results: [
            makeInterview(1, {
              response: "declined",
              responseReason: "Family event",
              respondedAt: "2026-12-04T06:00:00Z",
              responseSource: "staff",
            }),
            makeInterview(1, { id: "iv-9", roundNo: 2, roundName: "HR", state: "postponed" }),
          ],
          nextCursor: null,
          prevCursor: null,
          count: 2,
        });
      }),
    );
    renderWithProviders(<InterviewsTab company="vdtc" applicationId="app-1" />, {
      ...opts,
      me: me(),
    });
    expect(await screen.findByRole("heading", { name: "Technical" })).toBeInTheDocument();
    expect(screen.getByText("Declined")).toBeInTheDocument();
    expect(screen.getByText(/by phone, entered by staff.*Family event/)).toBeInTheDocument();
    expect(screen.getByText("Postponed, new date to follow")).toBeInTheDocument();
  });

  it("says so when nothing is scheduled", async () => {
    mockInterviewApi();
    server.use(
      http.get("*/api/v1/c/vdtc/interviews", () =>
        HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
      ),
    );
    renderWithProviders(<InterviewsTab company="vdtc" applicationId="app-1" />, {
      ...opts,
      me: me(),
    });
    expect(await screen.findByText("No interview has been scheduled yet.")).toBeInTheDocument();
  });
});

describe("Venue picker (locations with an address)", () => {
  const LOCATION = {
    id: "loc-1",
    name: "Head office",
    code: "HO",
    address: "12 Park Street, Kolkata",
    status: "active",
  };
  function mockLocations() {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/locations", () =>
        HttpResponse.json({
          results: [
            LOCATION,
            { id: "loc-2", name: "Branch", code: "BR", address: "", status: "active" },
          ],
          nextCursor: null,
        }),
      ),
    );
  }
  const single = () => (
    <ScheduleSingleDialog
      company="vdtc"
      application={makeRow(1, { stage: "shortlisted" })}
      onDone={vi.fn()}
      onClose={vi.fn()}
    />
  );

  it("offers only locations that have an address, and a pick fills the text it sends", async () => {
    const log = mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    mockLocations();
    renderWithProviders(single(), { ...opts, me: me() });
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interview/ });
    await within(dialog).findByRole("option", { name: "Technical" });
    await user.selectOptions(within(dialog).getByLabelText(/^Round/), "1");
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Start time/), "10:15 AM");
    const venue = within(dialog).getByRole("combobox", { name: /^Venue/ });
    await user.click(venue);
    const option = await screen.findByRole("option", {
      name: "Head office: 12 Park Street, Kolkata",
    });
    expect(screen.queryByRole("option", { name: /Branch/ })).not.toBeInTheDocument();
    await user.click(option);
    expect(venue).toHaveValue("Head office: 12 Park Street, Kolkata");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    await waitFor(() =>
      expect(lastWrite(log, "/applications/app-1/interviews").body).toMatchObject({
        venue: "Head office: 12 Park Street, Kolkata",
      }),
    );
  });

  it("still takes free text, and a typed word filters the suggestions", async () => {
    const log = mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    mockLocations();
    renderWithProviders(single(), { ...opts, me: me() });
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interview/ });
    await within(dialog).findByRole("option", { name: "Technical" });
    await user.selectOptions(within(dialog).getByLabelText(/^Round/), "1");
    await user.type(within(dialog).getByRole("textbox", { name: /^Date/ }), future());
    await user.type(within(dialog).getByLabelText(/^Start time/), "10:15 AM");
    const venue = within(dialog).getByRole("combobox", { name: /^Venue/ });
    await user.type(venue, "zzz");
    expect(screen.queryByRole("option", { name: /Head office/ })).not.toBeInTheDocument();
    await user.clear(venue);
    await user.type(venue, "Client site, Salt Lake");
    await user.click(within(dialog).getByRole("button", { name: /Schedule and send/ }));
    await waitFor(() =>
      expect(lastWrite(log, "/applications/app-1/interviews").body).toMatchObject({
        venue: "Client site, Salt Lake",
      }),
    );
  });

  it("works in the reschedule dialog and keeps the current venue as the start text", async () => {
    mockInterviewApi();
    mockLocations();
    renderWithProviders(
      <RescheduleDialog
        company="vdtc"
        interview={makeInterview(1, { response: "confirmed" })}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Reschedule/ });
    const venue = within(dialog).getByRole("combobox", { name: /^Venue/ });
    expect((venue as HTMLInputElement).value).not.toBe("");
    await user.clear(venue);
    await user.click(venue);
    await user.click(await screen.findByRole("option", { name: /^Head office/ }));
    expect(venue).toHaveValue("Head office: 12 Park Street, Kolkata");
  });

  it("works in the bulk dialog", async () => {
    mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    mockLocations();
    const rows = [1, 2].map((n) => makeRow(n, { stage: "shortlisted" }));
    renderWithProviders(
      <ScheduleBulkDialog
        company="vdtc"
        selection={{ mode: "ids", ids: rows.map((r) => r.id) }}
        rows={rows}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interviews for 2/ });
    const venue = within(dialog).getByRole("combobox", { name: /^Venue/ });
    await user.click(venue);
    await user.click(await screen.findByRole("option", { name: /^Head office/ }));
    expect(venue).toHaveValue("Head office: 12 Park Street, Kolkata");
  });

  it("falls back to a plain text box when no location has an address", async () => {
    mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    server.use(
      http.get("*/api/v1/c/vdtc/masters/locations", () =>
        HttpResponse.json({ results: [], nextCursor: null }),
      ),
    );
    renderWithProviders(single(), { ...opts, me: me() });
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Schedule interview/ });
    const venue = within(dialog).getByLabelText(/^Venue/);
    await user.type(venue, "Head office");
    expect(venue).toHaveValue("Head office");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("has no serious or critical axe issues", async () => {
    mockInterviewApi({ rounds: [{ no: 1, name: "Technical" }] });
    mockLocations();
    renderWithProviders(single(), { ...opts, me: me() });
    const dialog = await screen.findByRole("dialog", { name: /Schedule interview/ });
    await within(dialog).findByRole("combobox", { name: /^Venue/ });
    expect(await axeViolations(dialog)).toEqual([]);
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { MoveSingle } from "../actions/MoveDialog";
import { RejectDialog } from "../actions/RejectDialog";
import { AnswersTab } from "../tabs/AnswersTab";
import { ALL_PERMISSIONS, emptyAnswers, makeDetail, makeRow, mockPipeline } from "../testData";

vi.setConfig({ testTimeout: 30_000 });

function me(permissions = ALL_PERMISSIONS) {
  return makeMe({ companies: [makeCompany({ permissions })] });
}
const opts = { route: "/c/vdtc/applicants", path: "/c/:company/applicants" };

describe("RejectDialog", () => {
  it("needs a reason, then rejects once with the chosen reason", async () => {
    const log = mockPipeline([makeRow(1)]);
    const done = vi.fn();
    renderWithProviders(
      <RejectDialog company="vdtc" rows={[makeRow(1)]} onDone={done} onClose={vi.fn()} />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog", { name: /Reject VDTC-AUD-2026-0001/ });
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));
    expect((await within(dialog).findAllByText("Choose a reason")).length).toBeGreaterThan(1);
    expect(log.posts).toHaveLength(0);
    await within(dialog).findByRole("option", { name: "Position filled" });
    await user.selectOptions(within(dialog).getByLabelText(/Reason/), "r2");
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(log.posts).toHaveLength(1);
    expect(log.posts[0]?.url).toBe("/api/v1/c/vdtc/applications/app-1/reject");
    expect(log.posts[0]?.body).toMatchObject({ rejectionReasonId: "r2", sendEmail: false });
  });

  it("shows the J09 warning when the email was sent in the last 24 hours", async () => {
    mockPipeline([makeRow(1)]);
    server.use(
      http.post("*/api/v1/c/vdtc/messages/summary", () =>
        HttpResponse.json({ total: 1, byType: [], alreadySent: [], sentWithin24h: ["app-1"] }),
      ),
    );
    renderWithProviders(
      <RejectDialog company="vdtc" rows={[makeRow(1)]} onDone={vi.fn()} onClose={vi.fn()} />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("checkbox", { name: /Send rejection email/ }));
    expect(
      await within(dialog).findByText(/already sent to this candidate in the last 24 hours/),
    ).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Send from")).toBeInTheDocument();
  });

  it("refuses a CC that is not an email address", async () => {
    const log = mockPipeline([makeRow(1)]);
    renderWithProviders(
      <RejectDialog company="vdtc" rows={[makeRow(1)]} onDone={vi.fn()} onClose={vi.fn()} />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: "Not enough experience" });
    await user.selectOptions(within(dialog).getByLabelText(/Reason/), "r1");
    const send = within(dialog).getByRole("checkbox", { name: /Send rejection email/ });
    await user.click(send);
    await waitFor(() => expect(send).toBeChecked());
    // The CC field only exists once the box is ticked; wait for it before typing.
    const cc = await within(dialog).findByLabelText("CC");
    // Paste rather than type: typing letter by letter timed out on a loaded machine.
    await user.click(cc);
    await user.paste("not-an-email");
    await waitFor(() => expect(cc).toHaveValue("not-an-email"));
    await user.click(within(dialog).getByRole("button", { name: "Reject" }));
    const error = await within(dialog).findByText(/not-an-email is not a valid email/);
    expect(error).toBeInTheDocument();
    expect(log.posts.filter((p) => p.url.endsWith("/reject"))).toHaveLength(0);
  });
});

describe("MoveSingle", () => {
  it("moves to the chosen stage with one request", async () => {
    const log = mockPipeline([makeRow(1)]);
    const done = vi.fn();
    renderWithProviders(
      <MoveSingle company="vdtc" application={makeRow(1)} onDone={done} onClose={vi.fn()} />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("radio", { name: "Screening" }));
    await user.click(screen.getByRole("button", { name: "Move" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(log.posts).toHaveLength(1);
    expect(log.posts[0]?.body).toEqual({ toStage: "screening" });
    expect(screen.queryByRole("radio", { name: "Interview" })).not.toBeInTheDocument();
  });
});

describe("MoveSingle custom stages", () => {
  const columns = (...custom: string[]) => ({
    jobId: "job-1",
    templateId: null,
    templateName: null,
    usesDefault: true,
    columns: [
      { stage: "applied", label: "Applied", count: 0 },
      ...custom.map((stage) => ({ stage, label: stage, count: 0 })),
      { stage: "screening", label: "Screening", count: 0 },
    ],
    closed: [],
  });

  function open(pipeline: Record<string, unknown>) {
    mockPipeline([makeRow(1)]);
    server.use(
      http.get("*/api/v1/c/vdtc/applications/stage-options", () =>
        HttpResponse.json({
          results: [
            { value: "applied", label: "Applied" },
            { value: "screening", label: "Screening" },
            { value: "custom:a", label: "Case study" },
            { value: "custom:b", label: "Reference call" },
          ],
        }),
      ),
      http.get("*/api/v1/c/vdtc/jobs/job-1/pipeline-columns", () => HttpResponse.json(pipeline)),
    );
    renderWithProviders(
      <MoveSingle company="vdtc" application={makeRow(1)} onDone={vi.fn()} onClose={vi.fn()} />,
      { ...opts, me: me() },
    );
  }

  it("offers only the custom stages that are in the job's pipeline", async () => {
    open(columns("custom:a"));
    expect(await screen.findByRole("radio", { name: "Case study" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Screening" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Reference call" })).not.toBeInTheDocument();
  });

  it("offers no custom stage when the pipeline could not be read", async () => {
    mockPipeline([makeRow(1)]);
    open({ code: "NOT_FOUND" });
    expect(await screen.findByRole("radio", { name: "Screening" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Case study" })).not.toBeInTheDocument();
  });
});

describe("AnswersTab compensation", () => {
  it("shows salary as hidden, unmasks only with a long enough reason, then hides again", async () => {
    mockPipeline([makeRow(1)]);
    const sent: unknown[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1/answers", () =>
        HttpResponse.json(emptyAnswers({ sensitiveQuestionIds: ["qctc"], canUnmask: true })),
      ),
      http.post("*/api/v1/c/vdtc/applications/app-1/unmask-compensation", async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ answers: { qctc: { amount: 950000 } } });
      }),
    );
    renderWithProviders(
      <AnswersTab company="vdtc" application={makeDetail(1, { hasCompensationAnswers: true })} />,
      { ...opts, me: me() },
    );
    const user = userEvent.setup();
    expect(await screen.findByText("Hidden")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show salary answers" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByRole("textbox"), "hm");
    await user.click(within(dialog).getByRole("button", { name: "Show salary" }));
    expect(sent).toHaveLength(0);
    await user.type(within(dialog).getByRole("textbox"), " budget check");
    await user.click(within(dialog).getByRole("button", { name: "Show salary" }));
    await waitFor(() => expect(sent).toEqual([{ reason: "hm budget check" }]));
    await user.click(await screen.findByRole("button", { name: "Hide salary" }));
    expect(await screen.findByText("Hidden")).toBeInTheDocument();
  });

  it("offers no unmask button without the permission", async () => {
    mockPipeline([makeRow(1)]);
    server.use(
      http.get("*/api/v1/c/vdtc/applications/app-1/answers", () =>
        HttpResponse.json(emptyAnswers({ sensitiveQuestionIds: ["qctc"], canUnmask: false })),
      ),
    );
    renderWithProviders(<AnswersTab company="vdtc" application={makeDetail(1)} />, {
      ...opts,
      me: me(),
    });
    expect(await screen.findByText("Your role cannot see them.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show salary answers" })).not.toBeInTheDocument();
  });
});

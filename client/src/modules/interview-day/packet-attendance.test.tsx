import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { makeTab } from "../test-scores/testData";
import PacketPage from "./pages/PacketPage";
import InterviewDayPage from "./pages/InterviewDayPage";
import { makeDay, makeSlot, makePacket, mockDay, mockPacket, type Posted } from "./testData";

vi.mock("@/shared/components/viewer", async (importActual) => {
  const actual = await importActual<typeof import("@/shared/components/viewer")>();
  return { ...actual, DocumentViewer: () => <div data-testid="viewer" /> };
});

vi.setConfig({ testTimeout: 30_000 });

const me = makeMe({
  companies: [
    makeCompany({
      permissions: ["interviews.view", "interviews.attendance", "assessments.score"],
    }),
  ],
});
const packetOpts = {
  route: "/c/vdtc/interviews/iv-1/packet",
  path: "/c/:company/interviews/:id/packet",
  me,
};

/** A hiring manager's packet: may mark attendance and score. */
function managerPacket(over: Parameters<typeof makePacket>[0] = {}) {
  return makePacket({
    testScore: null,
    canAttend: true,
    canScore: true,
    ...over,
  });
}

function mockWrites(): { attendance: Posted[]; scores: Posted[] } {
  const attendance: Posted[] = [];
  const scores: Posted[] = [];
  server.use(
    http.post("*/api/v1/c/vdtc/interviews/:id/attendance", async ({ request }) => {
      attendance.push({ method: "POST", url: request.url, body: await request.json() });
      return HttpResponse.json({});
    }),
    http.post("*/api/v1/c/vdtc/applications/:id/assessment-result", async ({ request }) => {
      scores.push({ method: "POST", url: request.url, body: await request.json() });
      return HttpResponse.json(makeTab());
    }),
  );
  return { attendance, scores };
}

describe("packet: attendance and the written test (U64)", () => {
  it("shows Present / Absent at the top for someone who may mark, and posts the choice", async () => {
    mockPacket(managerPacket({ interview: { ...makePacket().interview!, attendance: null } }));
    const writes = mockWrites();
    renderWithProviders(<PacketPage />, packetOpts);
    const summary = await screen.findByRole("region", { name: "Candidate summary" });
    const group = within(summary).getByRole("group", { name: "Attendance of Meera Rao" });
    await userEvent.setup().click(within(group).getByRole("button", { name: "Absent" }));
    await waitFor(() => expect(writes.attendance).toHaveLength(1));
    expect(writes.attendance[0]?.body).toEqual({ attendance: "absent" });
  });

  it("has no attendance buttons without the permission", async () => {
    mockPacket(makePacket({ canAttend: false }));
    renderWithProviders(<PacketPage />, packetOpts);
    await screen.findByRole("region", { name: "Candidate summary" });
    expect(screen.queryByRole("group", { name: /Attendance of/ })).toBeNull();
  });

  it("Present: the marks are entered on the packet and sent to the score endpoint", async () => {
    mockPacket(managerPacket());
    const writes = mockWrites();
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    const user = userEvent.setup();
    await user.type(within(card).getByRole("textbox", { name: /^Marks/ }), "32.5");
    await user.selectOptions(within(card).getByLabelText(/^Test set used/), "Set B");
    await user.click(within(card).getByRole("button", { name: "Save score" }));
    await waitFor(() => expect(writes.scores).toHaveLength(1));
    expect(writes.scores[0]?.url).toContain("/applications/app-1/assessment-result");
    expect(writes.scores[0]?.body).toMatchObject({
      attended: true,
      marks: 32.5,
      setLabel: "Set B",
    });
  });

  it("rejects marks above the maximum before sending anything", async () => {
    mockPacket(managerPacket());
    const writes = mockWrites();
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    const user = userEvent.setup();
    await user.type(within(card).getByRole("textbox", { name: /^Marks/ }), "51");
    await user.selectOptions(within(card).getByLabelText(/^Test set used/), "Set A");
    await user.click(within(card).getByRole("button", { name: "Save score" }));
    expect(await within(card).findByText("Cannot be more than 50")).toBeVisible();
    expect(writes.scores).toHaveLength(0);
  });

  it("Present: Did not take the test needs a reason, then records attended=false with it", async () => {
    mockPacket(managerPacket());
    const writes = mockWrites();
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    const user = userEvent.setup();
    await user.click(within(card).getByRole("checkbox", { name: "Did not take the test" }));
    expect(within(card).queryByRole("textbox", { name: /^Marks/ })).toBeNull();
    await user.click(within(card).getByRole("button", { name: "Save score" }));
    expect(
      await within(card).findByText("Give the reason, for example: test waived"),
    ).toBeVisible();
    expect(writes.scores).toHaveLength(0);
    await user.type(
      within(card).getByRole("textbox", { name: /^Reason \(for example: test waived\)/ }),
      "Test waived by the hiring manager",
    );
    await user.click(within(card).getByRole("button", { name: "Save score" }));
    await waitFor(() => expect(writes.scores).toHaveLength(1));
    expect(writes.scores[0]?.body).toMatchObject({
      attended: false,
      marks: null,
      setLabel: "",
      remark: "Test waived by the hiring manager",
    });
  });

  it("shows a waived test as 'Did not take the test' with its reason", async () => {
    mockPacket(
      managerPacket({
        testScore: {
          ...makePacket().testScore!,
          attended: false,
          marks: null,
          passed: null,
          setLabel: "",
          remark: "Test waived",
        },
      }),
    );
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    expect(within(card).getByText("Did not take the test")).toBeVisible();
    expect(within(card).getByText("Test waived")).toBeVisible();
    expect(within(card).queryByRole("checkbox")).toBeNull();
  });

  it("Absent: the packet says Absent and says nothing about the test", async () => {
    mockPacket(managerPacket({ interview: { ...makePacket().interview!, attendance: "absent" } }));
    renderWithProviders(<PacketPage />, packetOpts);
    const summary = await screen.findByRole("region", { name: "Candidate summary" });
    expect(within(summary).getByText("Absent", { selector: "span" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Test score" })).toBeNull();
    expect(screen.queryByText(/Written test/)).toBeNull();
  });

  it("not marked yet: asks to mark Present first, with no entry form", async () => {
    mockPacket(managerPacket({ interview: { ...makePacket().interview!, attendance: null } }));
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    expect(
      within(card).getByText("Mark the candidate Present to enter the test marks."),
    ).toBeVisible();
    expect(within(card).queryByRole("textbox")).toBeNull();
  });

  it("without assessments.score there is no entry form even when Present", async () => {
    mockPacket(makePacket({ testScore: null, canAttend: true, canScore: false }));
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    expect(within(card).getByText("No test score has been entered yet.")).toBeVisible();
    expect(within(card).queryByRole("textbox")).toBeNull();
  });

  it("a job with no test set says so and offers no entry", async () => {
    mockPacket(
      managerPacket({
        testSet: { hasTestSet: false, maxMarks: null, passMarks: null, setLabels: [] },
      }),
    );
    renderWithProviders(<PacketPage />, packetOpts);
    const card = await screen.findByRole("region", { name: "Test score" });
    expect(within(card).getByText("This job has no written test.")).toBeVisible();
  });

  it("the decision form no longer points at the day sheet", async () => {
    mockPacket(
      managerPacket({
        canDecide: true,
        interview: { ...makePacket().interview!, attendance: null },
      }),
    );
    renderWithProviders(<PacketPage />, packetOpts);
    const gate = await screen.findByTestId("attendance-gate");
    expect(gate).toHaveTextContent("Mark the candidate Present at the top of this page");
    expect(gate).not.toHaveTextContent("day sheet");
  });
});

describe("interview day: marks after Present (U64)", () => {
  const dayOpts = {
    route: "/c/vdtc/interviews/day/batch-1",
    path: "/c/:company/interviews/day/:batchId",
    me,
  };

  it("offers Enter marks only for a Present candidate, opens the form and shows the state chips", async () => {
    mockDay(
      makeDay({
        slots: [
          makeSlot(1, { candidateName: "Meera Rao", attendance: "present", test: null }),
          makeSlot(2, { candidateName: "Arun Das", attendance: "absent", test: null }),
          makeSlot(3, { candidateName: "Kavya Nair", attendance: "present", test: "did_not_take" }),
          makeSlot(4, { candidateName: "Dev Reddy", attendance: null, test: null }),
        ],
      }),
    );
    server.use(
      http.get("*/api/v1/c/vdtc/applications/:id/assessment-result", () =>
        HttpResponse.json(makeTab()),
      ),
    );
    renderWithProviders(<InterviewDayPage />, dayOpts);
    const list = await screen.findByRole("list", { name: /candidates in slot order/i });
    const items = within(list).getAllByRole("listitem");
    expect(
      within(items[0]!).getByRole("button", { name: "Enter marks for Meera Rao" }),
    ).toBeVisible();
    expect(within(items[1]!).queryByRole("button", { name: /marks|score/i })).toBeNull();
    expect(within(items[1]!).getByText("Absent", { selector: "span" })).toBeVisible();
    expect(within(items[2]!).getByText("Did not take the test")).toBeVisible();
    expect(
      within(items[2]!).getByRole("button", { name: /Edit test score of Kavya Nair/ }),
    ).toBeVisible();
    expect(within(items[3]!).queryByRole("button", { name: /marks|score/i })).toBeNull();
    await userEvent
      .setup()
      .click(within(items[0]!).getByRole("button", { name: "Enter marks for Meera Rao" }));
    const dialog = await screen.findByRole("dialog", { name: "Enter test score" });
    expect(await within(dialog).findByRole("textbox", { name: /^Marks/ })).toBeVisible();
  });

  it("no Enter marks without assessments.score on the job", async () => {
    mockDay(
      makeDay({
        can: { attendance: true, packet: true, scores: false },
        slots: [makeSlot(1, { attendance: "present" })],
      }),
    );
    renderWithProviders(<InterviewDayPage />, dayOpts);
    await screen.findByRole("list", { name: /candidates in slot order/i });
    expect(screen.queryByRole("button", { name: /Enter marks/ })).toBeNull();
  });
});

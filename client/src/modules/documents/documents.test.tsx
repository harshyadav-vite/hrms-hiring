import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ReactElement } from "react";
import type {
  DocumentRequestView,
  DocumentsSection,
  RequestItem,
  RequestState,
} from "@/api/hooks/documents";
import type { FormSchema } from "@/form-engine/schema";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { makeDetail, makeRow } from "@/modules/pipeline/testData";
import { applicantActions } from "./applicantActions";
import { applicantTabs } from "./applicantTabs";
import { DocumentsStatusSection } from "./DocumentsStatusSection";
import { DocumentsTab } from "./DocumentsTab";
import { RequestDialog } from "./RequestDialog";
import { statusSections } from "./statusSections";

vi.setConfig({ testTimeout: 30_000 });

// pdf.js needs a real browser; the viewer's own tests cover it. Here it is a stub that shows which file
// is selected and offers the audited download.
vi.mock("@/shared/components/viewer", async (importActual) => {
  const actual = await importActual<typeof import("@/shared/components/viewer")>();
  return {
    ...actual,
    DocumentViewer: ({ title, download }: { title: string; download?: () => Promise<void> }) => (
      <div data-testid="viewer">
        <span>{title}</span>
        {download ? (
          <button type="button" onClick={() => void download()}>
            Download file
          </button>
        ) : null}
      </div>
    ),
  };
});

const HR = [
  "documents.view",
  "documents.request",
  "documents.verify",
  "documents.cancel",
  "messages.history.view",
];
const HM = ["documents.view", "documents.request", "documents.verify", "messages.history.view"];
const VIEW_ONLY = ["documents.view"];

function me(permissions: string[]) {
  return makeMe({ companies: [makeCompany({ permissions })] });
}
const opts = (permissions: string[]) => ({
  route: "/c/vdtc/applicants",
  path: "/c/:company/applicants",
  me: me(permissions),
});

const SCHEMA: FormSchema = {
  schemaVersion: 1,
  kind: "checklist",
  settings: { layout: "single" },
  sections: [
    {
      id: "sidentity",
      title: "Identity",
      items: [
        {
          id: "qpancard",
          type: "file",
          label: "PAN card",
          required: true,
          pii: "pii",
          validation: { accept: ["pdf", "jpg"], maxSizeMb: 1, maxFiles: 1 },
        },
        { id: "qbirthdate", type: "date", label: "Date of birth", required: true, pii: "pii" },
        { id: "qnotice", type: "short_text", label: "Notice period", required: false, pii: "none" },
      ],
    },
  ],
};

function item(over: Partial<RequestItem> & Pick<RequestItem, "itemId" | "label">): RequestItem {
  return {
    submissionId: `sub-${over.itemId}`,
    type: "file",
    required: true,
    state: "waiting",
    reason: "",
    files: [],
    answer: null,
    verifiedBy: null,
    verifiedAt: null,
    ...over,
  };
}

function request(
  state: RequestState,
  items: RequestItem[],
  over: Partial<DocumentRequestView> = {},
): DocumentRequestView {
  return {
    id: "req-1",
    state,
    dueDate: "2026-12-10",
    overdue: false,
    requestedBy: "Hari Manager",
    requestedAt: "2026-12-03T05:00:00Z",
    submittedAt: null,
    verifiedAt: null,
    sentBackAt: null,
    schema: SCHEMA,
    items,
    ...over,
  };
}

const PAN_FILE = {
  documentId: "doc-pan",
  filename: "pan.pdf",
  contentType: "application/pdf",
  sizeBytes: 2048,
};

function submitted(): DocumentRequestView {
  return request(
    "submitted",
    [
      item({ itemId: "qpancard", label: "PAN card", state: "uploaded", files: [PAN_FILE] }),
      item({
        itemId: "qbirthdate",
        label: "Date of birth",
        type: "date",
        state: "uploaded",
        answer: "1990-05-17",
      }),
    ],
    { submittedAt: "2026-12-03T06:00:00Z" },
  );
}

interface Calls {
  posts: { url: string; body: unknown }[];
}

/** Serves the staff endpoints; ``current`` can be swapped by a test between calls. */
function mockStaff(initial: DocumentRequestView | null, eligibility = { eligible: true }) {
  const calls: Calls = { posts: [] };
  const state = { current: initial as DocumentRequestView | null };
  server.use(
    http.get("*/api/v1/c/vdtc/applications/:id/document-request/eligibility", () =>
      HttpResponse.json(eligibility),
    ),
    http.get("*/api/v1/c/vdtc/applications/:id/document-request", () =>
      HttpResponse.json({ request: state.current }),
    ),
    http.get("*/api/v1/c/vdtc/jobs/:id/document-checklist", () =>
      HttpResponse.json({
        id: "chk-1",
        versionNo: 1,
        schema: SCHEMA,
        updatedAt: "2026-12-01T00:00:00Z",
      }),
    ),
    http.get("*/api/v1/c/vdtc/senders/options", () =>
      HttpResponse.json({
        results: [
          {
            id: "snd-1",
            fromName: "HR Team",
            fromEmail: "hr@vdtc.co.in",
            isDefault: true,
          },
        ],
      }),
    ),
    http.post("*/api/v1/c/vdtc/messages/summary", () =>
      HttpResponse.json({ total: 0, byType: [], alreadySent: [], sentWithin24h: [] }),
    ),
    http.get("*/api/v1/c/vdtc/applications/:id/messages", () => HttpResponse.json({ results: [] })),
    http.post("*/api/v1/c/vdtc/*", async ({ request: req }) => {
      const body: unknown = await req.json().catch(() => null);
      calls.posts.push({ url: new URL(req.url).pathname, body });
      return HttpResponse.json(state.current ?? request("sent", []));
    }),
  );
  return { calls, state };
}

function wrap(ui: ReactElement, permissions: string[]) {
  return renderWithProviders(ui, opts(permissions));
}

// --- registration ----------------------------------------------------------------------------------

describe("registration", () => {
  it("adds the request action, the documents tab (slot 70) and the status section (order 20)", () => {
    const [action] = applicantActions;
    expect(action).toMatchObject({
      id: "request-documents",
      permission: "documents.request",
      sendsEmailType: "documents_requested",
    });
    expect(action?.Bulk).toBeDefined();
    expect(applicantTabs).toHaveLength(1);
    expect(applicantTabs[0]).toMatchObject({
      id: "documents",
      order: 70,
      permission: "documents.view",
    });
    expect(statusSections[0]).toMatchObject({ id: "documents", order: 20 });
  });

  it("is eligible only for an open application in the Interview stage, and says why not", () => {
    const eligible = applicantActions[0]!.eligible;
    expect(eligible(makeRow(1, { stage: "interview" }) as never)).toBe(true);
    expect(eligible(makeRow(1, { stage: "screening" }) as never)).toMatch(/Interview stage/);
    expect(eligible(makeRow(1, { stage: "interview", isOpen: false }) as never)).toMatch(/open/);
  });
});

// --- the request dialog ----------------------------------------------------------------------------

describe("RequestDialog", () => {
  const row = makeRow(1, { stage: "interview" });

  it("sends the request with the default due date, the sender and no schema when unchanged", async () => {
    const { calls } = mockStaff(null);
    const done = vi.fn();
    wrap(<RequestDialog company="vdtc" rows={[row]} onDone={done} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog", { name: "Request documents" });
    expect(await within(dialog).findByText("PAN card")).toBeInTheDocument();
    const due = within(dialog).getByRole("textbox", { name: /Last day to upload/ });
    expect((due as HTMLInputElement).value).toMatch(/^\d{2}-\d{2}-\d{4}$/);
    await waitFor(() => expect(within(dialog).getByLabelText("Send from")).toHaveValue("snd-1"));
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Send request" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(calls.posts).toHaveLength(1);
    expect(calls.posts[0]?.url).toBe("/api/v1/c/vdtc/applications/app-1/document-requests");
    expect(calls.posts[0]?.body).toMatchObject({ senderId: "snd-1", cc: [], bcc: [] });
    expect(calls.posts[0]?.body).not.toHaveProperty("schema");
    expect((calls.posts[0]?.body as { dueDate: string }).dueDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("shows the server's plain reason and blocks the send when the candidate is not ready", async () => {
    const { calls } = mockStaff(null, {
      eligible: false,
      reason: "The decision for the last interview round is not Qualified.",
    } as never);
    wrap(<RequestDialog company="vdtc" rows={[row]} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/is not Qualified/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Send request" })).toBeDisabled();
    expect(calls.posts).toHaveLength(0);
  });

  it("shows a GATE_NOT_MET answer from the server and stays open", async () => {
    mockStaff(null);
    server.use(
      http.post("*/api/v1/c/vdtc/applications/:id/document-requests", () =>
        HttpResponse.json(
          {
            code: "GATE_NOT_MET",
            title: "Not ready",
            detail: "Documents were already requested from this candidate.",
            traceId: "t",
          },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const done = vi.fn();
    wrap(<RequestDialog company="vdtc" rows={[row]} onDone={done} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("PAN card");
    await waitFor(() => expect(within(dialog).getByLabelText("Send from")).toHaveValue("snd-1"));
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(await within(dialog).findByText(/already requested/)).toBeInTheDocument();
    expect(done).not.toHaveBeenCalled();
  });

  it("warns when the same email went out in the last 24 hours", async () => {
    mockStaff(null);
    server.use(
      http.post("*/api/v1/c/vdtc/messages/summary", () =>
        HttpResponse.json({ total: 1, byType: [], alreadySent: [], sentWithin24h: ["app-1"] }),
      ),
    );
    wrap(<RequestDialog company="vdtc" rows={[row]} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText(/already sent to this candidate in the last 24 hours/),
    ).toBeInTheDocument();
  });

  it("refuses a CC that is not an email address before sending", async () => {
    const { calls } = mockStaff(null);
    wrap(<RequestDialog company="vdtc" rows={[row]} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("PAN card");
    const user = userEvent.setup();
    await user.type(within(dialog).getByLabelText("CC"), "not-an-email");
    await user.click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(
      await within(dialog).findByText(/not-an-email is not a valid email/),
    ).toBeInTheDocument();
    expect(calls.posts).toHaveLength(0);
  });

  it("bulk: one request for the selection with the due date, then the result", async () => {
    const { calls } = mockStaff(null);
    server.use(
      http.post("*/api/v1/c/vdtc/applications/document-requests/bulk", async ({ request: req }) => {
        calls.posts.push({ url: new URL(req.url).pathname, body: await req.json() });
        return HttpResponse.json({
          succeeded: 1,
          failed: 1,
          results: [
            { id: "app-1", ok: true },
            { id: "app-2", ok: false, code: "GATE_NOT_MET", detail: "not ready" },
          ],
        });
      }),
    );
    const done = vi.fn();
    wrap(
      <RequestDialog
        company="vdtc"
        rows={[row, makeRow(2, { stage: "interview" })]}
        selection={{ mode: "ids", ids: ["app-1", "app-2"] }}
        onDone={done}
        onClose={vi.fn()}
      />,
      HM,
    );
    const dialog = await screen.findByRole("dialog", {
      name: /Request documents from 2 candidates/,
    });
    await waitFor(() => expect(within(dialog).getByLabelText("Send from")).toHaveValue("snd-1"));
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Request from 2" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(done.mock.calls[0]?.[0]).toMatchObject({ succeeded: 1, failed: 1 });
    expect(calls.posts[0]?.body).toMatchObject({ ids: ["app-1", "app-2"], senderId: "snd-1" });
    expect(calls.posts[0]?.body).not.toHaveProperty("schema");
  });
});

// --- the staff tab ---------------------------------------------------------------------------------

describe("DocumentsTab", () => {
  const detail = makeDetail(1, { stage: "documents" });

  it("says nothing was requested and why the candidate is not ready", async () => {
    mockStaff(null, { eligible: false, reason: "There is no decision yet." } as never);
    wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    expect(await screen.findByText(/No documents have been requested/)).toBeInTheDocument();
    expect(await screen.findByText("There is no decision yet.")).toBeInTheDocument();
  });

  it("lists items with their states, shows the first file in the viewer and passes axe", async () => {
    mockStaff(submitted());
    const { container } = wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    expect(await screen.findByText("Submitted to check")).toBeInTheDocument();
    expect(screen.getByText("Due 10-12-2026")).toBeInTheDocument();
    expect(screen.getByTestId("viewer")).toHaveTextContent("pan.pdf");
    expect(screen.getByText("17-05-1990")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("verifies an item with one request", async () => {
    const { calls } = mockStaff(submitted());
    wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Verify PAN card" }));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    expect(calls.posts[0]?.url).toBe("/api/v1/c/vdtc/document-submissions/sub-qpancard/verify");
  });

  it("asks for a re-upload with a required reason; Send back stays off until one is marked", async () => {
    const { calls, state } = mockStaff(submitted());
    wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    const user = userEvent.setup();
    const sendBack = await screen.findByRole("button", { name: "Send back" });
    expect(sendBack).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Ask for re-upload of PAN card" }));
    const dialog = await screen.findByRole("alertdialog");
    const confirmButton = within(dialog).getByRole("button", { name: "Ask for re-upload" });
    await user.click(confirmButton);
    expect(calls.posts).toHaveLength(0); // the reason is required
    await user.type(
      within(dialog).getByLabelText(/What should the candidate fix/),
      "Scan is blurred",
    );
    state.current = request("submitted", [
      item({
        itemId: "qpancard",
        label: "PAN card",
        state: "needs_reupload",
        reason: "Scan is blurred",
        files: [PAN_FILE],
      }),
    ]);
    await user.click(within(dialog).getByRole("button", { name: "Ask for re-upload" }));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    expect(calls.posts[0]).toMatchObject({
      url: "/api/v1/c/vdtc/document-submissions/sub-qpancard/send-back",
      body: { reason: "Scan is blurred" },
    });
    expect(await screen.findByText("Reason given: Scan is blurred")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Send back" })).toBeEnabled());
  });

  it("Send back lists the items and sends one email request", async () => {
    const flagged = request(
      "submitted",
      [
        item({
          itemId: "qpancard",
          label: "PAN card",
          state: "needs_reupload",
          reason: "Scan is blurred",
          files: [PAN_FILE],
        }),
        item({ itemId: "qnotice", label: "Notice period", type: "short_text", state: "uploaded" }),
      ],
      { submittedAt: "2026-12-03T06:00:00Z" },
    );
    const { calls } = mockStaff(flagged);
    wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Send back" }));
    const dialog = await screen.findByRole("dialog", { name: "Send back to the candidate" });
    expect(within(dialog).getByText("PAN card")).toBeInTheDocument();
    expect(within(dialog).getByText(/Scan is blurred/)).toBeInTheDocument();
    expect(within(dialog).queryByText("Notice period")).not.toBeInTheDocument();
    await waitFor(() => expect(within(dialog).getByLabelText("Send from")).toHaveValue("snd-1"));
    await user.click(within(dialog).getByRole("button", { name: "Send back" }));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    expect(calls.posts[0]?.url).toBe("/api/v1/c/vdtc/document-requests/req-1/return");
    expect(calls.posts[0]?.body).toMatchObject({ senderId: "snd-1" });
  });

  it("shows the Documents verified banner and no review buttons once everything is verified", async () => {
    mockStaff(
      request(
        "verified",
        [
          item({
            itemId: "qpancard",
            label: "PAN card",
            state: "verified",
            files: [PAN_FILE],
            verifiedBy: "Hari Manager",
            verifiedAt: "2026-12-03T07:00:00Z",
          }),
        ],
        { verifiedAt: "2026-12-03T07:00:00Z" },
      ),
    );
    wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    expect(await screen.findByText(/Documents verified/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send back" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Verify PAN card/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Verified by Hari Manager/)).toBeInTheDocument();
  });

  it("cancels with a typed reason, for the HR admin only", async () => {
    const { calls } = mockStaff(submitted());
    const first = wrap(<DocumentsTab company="vdtc" application={detail} />, HR);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Cancel request" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel request" }));
    expect(calls.posts).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/Reason/), "Candidate withdrew");
    await user.click(within(dialog).getByRole("button", { name: "Cancel request" }));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    expect(calls.posts[0]).toMatchObject({
      url: "/api/v1/c/vdtc/document-requests/req-1/cancel",
      body: { reason: "Candidate withdrew" },
    });
    first.unmount();
  });

  it("hides cancel from the hiring manager and every review button from a view-only user", async () => {
    mockStaff(submitted());
    const hm = wrap(<DocumentsTab company="vdtc" application={detail} />, HM);
    await screen.findByText("Submitted to check");
    expect(screen.queryByRole("button", { name: "Cancel request" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Verify PAN card" })).toBeInTheDocument();
    hm.unmount();
    wrap(<DocumentsTab company="vdtc" application={detail} />, VIEW_ONLY);
    await screen.findByText("Submitted to check");
    expect(screen.queryByRole("button", { name: /Verify PAN card/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send back" })).not.toBeInTheDocument();
  });
});

// --- the candidate's section -----------------------------------------------------------------------

function section(over: Partial<DocumentsSection> = {}): DocumentsSection {
  return {
    requestId: "req-1",
    state: "sent",
    dueDate: "2026-12-10",
    overdue: false,
    canEdit: true,
    canSubmit: false,
    schema: SCHEMA,
    answers: {},
    itemStatus: {
      qpancard: { state: "waiting" },
      qbirthdate: { state: "waiting" },
      qnotice: { state: "waiting" },
    },
    ...over,
  };
}

function renderSection(data: DocumentsSection, refresh = vi.fn()) {
  const result = renderWithProviders(
    <DocumentsStatusSection token="tok123" data={data} refresh={refresh} />,
  );
  return { ...result, refresh };
}

const BASE = "*/api/v1/public/applications/tok123/documents";
const pdf = (name = "pan.pdf") => new File(["%PDF-1.4"], name, { type: "application/pdf" });

describe("DocumentsStatusSection", () => {
  it("shows the due date, one card per item with its state, and passes axe", async () => {
    const { container } = renderSection(section());
    expect(screen.getByRole("heading", { name: "Your documents" })).toBeInTheDocument();
    expect(screen.getByText("10-12-2026")).toBeInTheDocument();
    expect(screen.getByText("Waiting for your documents")).toBeInTheDocument();
    expect(screen.getAllByText("Waiting").length).toBeGreaterThanOrEqual(3);
    expect(screen.getByRole("button", { name: "Submit documents" })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("notes an overdue request but keeps uploads open", () => {
    renderSection(section({ overdue: true }));
    expect(screen.getByText(/The due date has passed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit documents" })).toBeEnabled();
  });

  it("uploads a picked file at once and shows the stored name and size", async () => {
    const posts: string[] = [];
    server.use(
      http.post(`${BASE}/uploads`, async ({ request: req }) => {
        posts.push(await req.text());
        return HttpResponse.json(
          section({
            answers: { qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }] },
            itemStatus: {
              qpancard: { state: "uploaded" },
              qbirthdate: { state: "waiting" },
              qnotice: { state: "waiting" },
            },
          }),
          { status: 201 },
        );
      }),
    );
    renderSection(section());
    await userEvent
      .setup({ delay: null, applyAccept: false })
      .upload(screen.getByTestId("file-input-qpancard"), pdf());
    const list = await screen.findByRole("list", { name: /Files for PAN card/ });
    expect(within(list).getByText("pan.pdf")).toBeInTheDocument();
    expect(posts).toHaveLength(1);
    expect(posts[0]).toContain('name="itemId"');
    expect(posts[0]).toContain("qpancard");
    expect(posts[0]).toContain('filename="pan.pdf"');
    expect(await screen.findByText("Uploaded")).toBeInTheDocument();
  });

  it("removes the old file first when an item takes one file and a new one is picked", async () => {
    const order: string[] = [];
    server.use(
      http.post(`${BASE}/items/qpancard/remove-file`, async ({ request: req }) => {
        order.push(`remove:${((await req.json()) as { documentId: string }).documentId}`);
        return HttpResponse.json(section());
      }),
      http.post(`${BASE}/uploads`, () => {
        order.push("upload");
        return HttpResponse.json(
          section({
            answers: { qpancard: [{ documentId: "doc-2", filename: "new.pdf", sizeBytes: 8 }] },
          }),
          { status: 201 },
        );
      }),
    );
    renderSection(
      section({
        answers: { qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }] },
        itemStatus: {
          qpancard: { state: "uploaded" },
          qbirthdate: { state: "waiting" },
          qnotice: { state: "waiting" },
        },
      }),
    );
    await userEvent
      .setup({ delay: null, applyAccept: false })
      .upload(screen.getByTestId("file-input-qpancard"), pdf("new.pdf"));
    await screen.findByText("new.pdf");
    expect(order).toEqual(["remove:doc-1", "upload"]);
  });

  it("explains a 409 COMPANY_INACTIVE on upload and asks the page to reload", async () => {
    server.use(
      http.post(`${BASE}/uploads`, () =>
        HttpResponse.json(
          { code: "COMPANY_INACTIVE", title: "Conflict", detail: "Server wording", traceId: "t" },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const { refresh } = renderSection(section());
    await userEvent
      .setup({ delay: null, applyAccept: false })
      .upload(screen.getByTestId("file-input-qpancard"), pdf());
    expect(await screen.findByText("This company is no longer accepting changes through this page.")).toBeInTheDocument();
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("shows the server's reason when an upload is refused", async () => {
    server.use(
      http.post(`${BASE}/uploads`, () =>
        HttpResponse.json(
          {
            code: "FILE_CONTENT_MISMATCH",
            title: "That file cannot be accepted",
            detail: "The file content does not match its type. Save it again in the right format.",
            traceId: "t",
          },
          { status: 400, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    renderSection(section());
    await userEvent
      .setup({ delay: null, applyAccept: false })
      .upload(screen.getByTestId("file-input-qpancard"), pdf());
    expect(await screen.findByText(/does not match its type/)).toBeInTheDocument();
    expect(screen.getByText("Upload failed.")).toBeInTheDocument();
  });

  it("saves a typed answer after a pause", async () => {
    const saved: unknown[] = [];
    server.use(
      http.post(`${BASE}/items/qnotice/value`, async ({ request: req }) => {
        saved.push(await req.json());
        return HttpResponse.json(section({ answers: { qnotice: "30 days" } }));
      }),
    );
    renderSection(section());
    await userEvent.setup().type(screen.getByLabelText(/Notice period/), "30 days");
    await waitFor(() => expect(saved).toHaveLength(1), { timeout: 3000 });
    expect(saved[0]).toEqual({ value: "30 days" });
  });

  it("submits, refreshes the page and becomes read-only", async () => {
    server.use(
      http.post(`${BASE}/submit`, () =>
        HttpResponse.json(
          section({
            state: "submitted",
            canEdit: false,
            answers: {
              qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }],
              qbirthdate: "1990-05-17",
            },
            itemStatus: {
              qpancard: { state: "uploaded" },
              qbirthdate: { state: "uploaded" },
              qnotice: { state: "waiting" },
            },
          }),
        ),
      ),
    );
    const { refresh } = renderSection(
      section({
        answers: {
          qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }],
          qbirthdate: "1990-05-17",
        },
        canSubmit: true,
      }),
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Submit documents" }));
    expect(await screen.findByText(/being checked/)).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Submit documents" })).not.toBeInTheDocument();
  });

  it("does not submit while a required item is empty and says which", async () => {
    let posted = 0;
    server.use(
      http.post(`${BASE}/submit`, () => {
        posted += 1;
        return HttpResponse.json(section());
      }),
    );
    renderSection(section());
    await userEvent.setup().click(screen.getByRole("button", { name: "Submit documents" }));
    expect((await screen.findAllByText(/PAN card/)).length).toBeGreaterThan(0);
    expect(posted).toBe(0);
  });

  it("shows the server's per-item errors when the submit is refused", async () => {
    server.use(
      http.post(`${BASE}/submit`, () =>
        HttpResponse.json(
          {
            code: "VALIDATION_ERROR",
            title: "Check the form",
            detail: "Some documents still need attention.",
            fieldErrors: { qpancard: ["This file type is not allowed."] },
            traceId: "t",
          },
          { status: 400, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    renderSection(
      section({
        answers: {
          qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }],
          qbirthdate: "1990-05-17",
        },
      }),
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Submit documents" }));
    expect((await screen.findAllByText(/This file type is not allowed/)).length).toBeGreaterThan(0);
  });

  it("shows the reason beside an item sent back and locks the verified ones", () => {
    renderSection(
      section({
        state: "sent_back",
        answers: {
          qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }],
          qbirthdate: "1990-05-17",
        },
        itemStatus: {
          qpancard: { state: "needs_reupload", reason: "Scan is blurred" },
          qbirthdate: { state: "verified" },
          qnotice: { state: "waiting" },
        },
      }),
    );
    expect(screen.getByText("Please fix the marked items")).toBeInTheDocument();
    expect(screen.getByText(/Scan is blurred/)).toBeInTheDocument();
    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(screen.getByLabelText(/Date of birth/)).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Replace file for PAN card" })).toBeInTheDocument();
  });

  it("a verified request is read-only and never names who checked", () => {
    const { container } = renderSection(
      section({
        state: "verified",
        canEdit: false,
        answers: { qpancard: [{ documentId: "doc-1", filename: "pan.pdf", sizeBytes: 8 }] },
        itemStatus: {
          qpancard: { state: "verified" },
          qbirthdate: { state: "verified" },
          qnotice: { state: "waiting" },
        },
      }),
    );
    expect(screen.getByText("All verified")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit documents" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove pan.pdf/ })).not.toBeInTheDocument();
    expect(container.textContent).not.toMatch(/Verified by/);
  });
});

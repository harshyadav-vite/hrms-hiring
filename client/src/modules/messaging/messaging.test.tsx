import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { TemplateDetail, TemplatePreview, TemplateSummary } from "@/api/hooks/messages";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { SafeHtml, sanitizeMessageHtml } from "./components/SafeHtml";
import { applyFormat, insertAt, mergeSnippet } from "./components/templateText";

const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: toasts.success, error: toasts.error } }));

beforeEach(() => {
  toasts.success.mockClear();
  toasts.error.mockClear();
});

const HR = makeMe({
  companies: [makeCompany({ permissions: ["email_templates.manage"] })],
});

beforeAll(async () => {
  await import("./pages/EmailTemplatesPage");
});

const summary = (over: Partial<TemplateSummary> = {}): TemplateSummary => ({
  emailType: "rejection",
  label: "Rejection",
  version: 1,
  subject: "Your application",
  customised: true,
  updatedAt: "2026-12-01T09:00:00Z",
  updatedBy: "Asha Verma",
  ...over,
});

const detail = (over: Partial<TemplateDetail> = {}): TemplateDetail => ({
  ...summary({ version: 2 }),
  subject: "Your application for {{ job_title }}",
  bodyHtml: "<p>Dear {{ candidate_name }},</p>",
  mergeFields: [
    { key: "candidate_name", label: "Candidate's name", kind: "text" },
    { key: "job_title", label: "Job title", kind: "text" },
    { key: "items", label: "Documents", kind: "list" },
  ],
  versions: [
    {
      version: 2,
      subject: "Your application for {{ job_title }}",
      bodyHtml: "<p>Dear {{ candidate_name }},</p>",
      active: true,
      savedAt: "2026-12-01T09:00:00Z",
      savedBy: "Asha Verma",
    },
    {
      version: 1,
      subject: "Older subject",
      bodyHtml: "<p>Older text</p>",
      active: false,
      savedAt: "2026-11-30T09:00:00Z",
      savedBy: "System",
    },
  ],
  ...over,
});

const okPreview = (over: Partial<TemplatePreview> = {}): TemplatePreview => ({
  subject: "Your application for Audit Associate",
  bodyHtml: "<p>Dear Asha Verma,</p>",
  unknownVariables: [],
  warnings: [],
  ...over,
});

interface Calls {
  saves: Array<Record<string, unknown>>;
  previews: Array<Record<string, unknown>>;
  tests: Array<Record<string, unknown>>;
}

async function renderPage(options: { preview?: TemplatePreview | (() => TemplatePreview) } = {}) {
  const calls: Calls = { saves: [], previews: [], tests: [] };
  server.use(
    ...sessionHandlers(HR),
    http.get("*/api/v1/c/vdtc/email-templates", () =>
      HttpResponse.json({
        results: [
          summary(),
          summary({ emailType: "interview_invitation", label: "Interview invitation" }),
          summary({
            emailType: "offer_letter",
            label: "Offer letter",
            version: null,
            customised: false,
          }),
        ],
      }),
    ),
    http.get("*/api/v1/c/vdtc/email-templates/:type", ({ params }) =>
      HttpResponse.json(
        detail({
          emailType: String(params.type),
          label: String(params.type) === "rejection" ? "Rejection" : "Interview invitation",
        }),
      ),
    ),
    http.post("*/api/v1/c/vdtc/email-templates/:type/preview", async ({ request }) => {
      calls.previews.push((await request.json()) as Record<string, unknown>);
      const p = options.preview ?? okPreview();
      return HttpResponse.json(typeof p === "function" ? p() : p);
    }),
    http.put("*/api/v1/c/vdtc/email-templates/:type", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      calls.saves.push(body);
      return HttpResponse.json(
        {
          ...detail({ version: 3, subject: String(body.subject), bodyHtml: String(body.bodyHtml) }),
          created: true,
        },
        { status: 201 },
      );
    }),
    http.get("*/api/v1/c/vdtc/senders/options", () =>
      HttpResponse.json({
        results: [
          {
            id: "s1",
            fromName: "VDTC Careers",
            fromEmail: "careers@vdtc.co.in",
            isDefault: true,
            lastTestOk: true,
          },
        ],
      }),
    ),
    http.post("*/api/v1/c/vdtc/email-templates/:type/test-send", async ({ request }) => {
      calls.tests.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(
        { messageId: "m1", state: "queued", to: "asha@vdtc.co.in" },
        { status: 202 },
      );
    }),
  );
  const { default: Page } = await import("./pages/EmailTemplatesPage");
  const view = renderWithProviders(<Page />, {
    route: "/c/vdtc/settings/email-templates",
    path: "/c/:company/settings/email-templates",
    me: HR,
  });
  return { calls, ...view };
}

describe("email templates screen", () => {
  it("lists the types and opens the first one with its text and versions", async () => {
    await renderPage();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Email templates" }),
    ).toBeInTheDocument();
    const nav = await screen.findByRole("navigation", { name: "Email types" });
    expect(within(nav).getByRole("button", { name: /Interview invitation/ })).toBeInTheDocument();
    expect(within(nav).getByText("Not saved yet")).toBeInTheDocument();
    expect(
      await screen.findByDisplayValue("Your application for {{ job_title }}"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^Message/)).toHaveValue("<p>Dear {{ candidate_name }},</p>");
    const versions = screen.getByRole("region", { name: "Versions" });
    expect(within(versions).getByText("Version 2")).toBeInTheDocument();
    expect(within(versions).getByText("Version 1")).toBeInTheDocument();
  });

  it("shows warnings for unknown variables in the preview", async () => {
    await renderPage({
      preview: okPreview({
        unknownVariables: ["nonsense"],
        warnings: [
          {
            code: "UNKNOWN_VARIABLE",
            variable: "nonsense",
            message: "'nonsense' is not a merge field of this email, so it shows as empty.",
          },
        ],
      }),
    });
    expect(
      await screen.findByText(
        "'nonsense' is not a merge field of this email, so it shows as empty.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Rendered preview" })).toHaveTextContent(
      "Dear Asha Verma,",
    );
    expect(screen.getByText(/Your application for Audit Associate/)).toBeInTheDocument();
  });

  it("previews the draft as it is typed", async () => {
    const user = userEvent.setup();
    const { calls } = await renderPage();
    const subject = await screen.findByDisplayValue("Your application for {{ job_title }}");
    await user.clear(subject);
    await user.type(subject, "Brand new subject");
    await waitFor(() => expect(calls.previews.at(-1)?.subject).toBe("Brand new subject"), {
      timeout: 5000,
    });
  });

  it("sends one request when saving, with the version it started from", async () => {
    const user = userEvent.setup();
    const { calls } = await renderPage();
    const subject = await screen.findByDisplayValue("Your application for {{ job_title }}");
    await user.clear(subject);
    await user.type(subject, "Changed subject");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.saves).toHaveLength(1));
    expect(calls.saves[0]).toMatchObject({
      subject: "Changed subject",
      bodyHtml: "<p>Dear {{ candidate_name }},</p>",
      expectedVersion: 2,
    });
    await waitFor(() => expect(toasts.success).toHaveBeenCalledWith("Saved as version 3"));
    await new Promise((r) => setTimeout(r, 200));
    expect(calls.saves).toHaveLength(1);
  });

  it("inserts a merge field where the cursor is", async () => {
    const user = userEvent.setup();
    await renderPage();
    const body = (await screen.findByLabelText(/^Message/)) as HTMLTextAreaElement;
    body.focus();
    body.setSelectionRange(3, 3);
    await user.click(screen.getByRole("button", { name: "job_title" }));
    await waitFor(() =>
      expect(body.value).toBe("<p>{{ job_title }}Dear {{ candidate_name }},</p>"),
    );
  });

  it("will not send a test while there are unsaved changes", async () => {
    const user = userEvent.setup();
    const { calls } = await renderPage();
    const button = await screen.findByRole("button", { name: "Send test to me" });
    expect(button).toBeEnabled();
    await user.click(button);
    await waitFor(() => expect(calls.tests).toHaveLength(1));
    await waitFor(() =>
      expect(toasts.success).toHaveBeenCalledWith("Test email queued to asha@vdtc.co.in"),
    );
    await user.type(screen.getByDisplayValue("Your application for {{ job_title }}"), "x");
    expect(screen.getByRole("button", { name: "Send test to me" })).toBeDisabled();
  });

  it("offers the company senders in the test-send dropdown", async () => {
    const user = userEvent.setup();
    const { calls } = await renderPage();
    const select = await screen.findByLabelText("Send the test from");
    await waitFor(() =>
      expect(
        within(select).getByRole("option", { name: /VDTC Careers <careers@vdtc.co.in>/ }),
      ).toBeInTheDocument(),
    );
    await user.selectOptions(select, "s1");
    await user.click(screen.getByRole("button", { name: "Send test to me" }));
    await waitFor(() => expect(calls.tests[0]).toEqual({ senderId: "s1" }));
  });

  it("shows a problem returned by the server on the field", async () => {
    const user = userEvent.setup();
    await renderPage();
    server.use(
      http.put("*/api/v1/c/vdtc/email-templates/:type", () =>
        problem(400, "VALIDATION_ERROR", "Please correct the highlighted fields.", {
          fieldErrors: { bodyHtml: ["The tag '{% include %}' is not allowed."] },
        }),
      ),
    );
    const subject = await screen.findByDisplayValue("Your application for {{ job_title }}");
    await user.type(subject, "!");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/is not allowed/)).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = await renderPage();
    await screen.findByDisplayValue("Your application for {{ job_title }}");
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("template text helpers", () => {
  it("wraps a selection or a placeholder", () => {
    expect(applyFormat("hello world", 0, 5, "bold")).toEqual({
      text: "<strong>hello</strong> world",
      start: 8,
      end: 13,
    });
    expect(applyFormat("", 0, 0, "italic").text).toBe("<em>italic text</em>");
    expect(applyFormat("x", 0, 1, "bullets").text).toBe("<ul><li>x</li></ul>");
  });

  it("inserts a snippet and puts the caret after it", () => {
    expect(insertAt("ab", 1, 1, "{{ x }}")).toEqual({ text: "a{{ x }}b", start: 8, end: 8 });
  });

  it("builds a loop for list fields", () => {
    expect(mergeSnippet({ key: "candidate_name", label: "", kind: "text" })).toBe(
      "{{ candidate_name }}",
    );
    expect(mergeSnippet({ key: "items", label: "", kind: "list" })).toBe(
      "<ul>{% for item in items %}<li>{{ item }}</li>{% endfor %}</ul>",
    );
    expect(
      mergeSnippet({ key: "items", label: "", kind: "list", itemKeys: ["label", "reason"] }),
    ).toContain("{{ item.reason }}");
  });
});

describe("SafeHtml", () => {
  it("removes scripts, handlers and javascript links", () => {
    const out = sanitizeMessageHtml(
      '<p onclick="x()">Hi</p><script>alert(1)</script><a href="javascript:alert(1)">bad</a><a href="https://x.test">ok</a><img src=x onerror=alert(1)>',
    );
    expect(out).not.toMatch(/script|onclick|javascript|onerror|<img/i);
    expect(out).toContain('href="https://x.test"');
  });

  it("renders sanitised markup in a labelled region", () => {
    renderWithProviders(
      <SafeHtml
        html={'<p>Hello <b onmouseover="x()">there</b></p><script>1</script>'}
        label="Message body"
      />,
    );
    const region = screen.getByRole("region", { name: "Message body" });
    expect(region.querySelector("script")).toBeNull();
    expect(region).toHaveTextContent("Hello there");
  });
});

// --- send log (C3) ---------------------------------------------------------------------------

import type { MessageDetail, MessageRow } from "@/api/hooks/messages";

const LOG_ME = makeMe({
  companies: [makeCompany({ permissions: ["messages.log.view", "messages.resend"] })],
});

const row = (over: Partial<MessageRow> = {}): MessageRow => ({
  id: "m1",
  queuedAt: "2026-12-01T09:00:00Z",
  sentAt: "2026-12-01T09:00:05Z",
  emailType: "interview_invitation",
  typeLabel: "Interview invitation",
  to: ["as****@example.org"],
  subject: "Interview invitation",
  fromEmail: "careers@vdtc.co.in",
  triggeredBy: "System",
  state: "sent",
  attempts: 1,
  channel: "email",
  ...over,
});

const messageDetail = (over: Partial<MessageDetail> = {}): MessageDetail => ({
  ...row(),
  fromName: "VDTC Careers",
  cc: [],
  bcc: [],
  bodyHtml: "<p>Dear Asha, see you soon.</p><script>alert(1)</script>",
  bodyHidden: false,
  attachments: [],
  errorCode: "",
  error: "",
  applicationId: null,
  canResend: true,
  resendBlockedReason: null,
  ...over,
});

async function renderLog(route: string, detailBody: MessageDetail = messageDetail()) {
  const resends: string[] = [];
  server.use(
    ...sessionHandlers(LOG_ME),
    http.get("*/api/v1/c/vdtc/outbound-messages", () =>
      HttpResponse.json({
        results: [row(), row({ id: "m2", state: "failed", subject: "Second" })],
        nextCursor: null,
        prevCursor: null,
        count: 2,
      }),
    ),
    http.get("*/api/v1/c/vdtc/outbound-messages/:id", () => HttpResponse.json(detailBody)),
    http.post("*/api/v1/c/vdtc/outbound-messages/:id/resend", ({ params }) => {
      resends.push(String(params.id));
      return HttpResponse.json(row({ id: "m3" }), { status: 201 });
    }),
  );
  const { default: Page } = await import("./pages/SendLogPage");
  const view = renderWithProviders(<Page />, {
    route,
    path: "/c/:company/settings/send-log",
    me: LOG_ME,
  });
  return { resends, ...view };
}

describe("send log screen", () => {
  it("lists company messages with state chips", async () => {
    await renderLog("/c/vdtc/settings/send-log");
    expect(await screen.findByRole("heading", { level: 1, name: "Send log" })).toBeInTheDocument();
    expect(await screen.findByText("Second")).toBeInTheDocument();
    expect(screen.getAllByText("Sent").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Failed").length).toBeGreaterThan(0);
    expect(screen.getAllByText("as****@example.org").length).toBeGreaterThan(0);
  });

  it("opens the message named in ?message= (the (i) View message link)", async () => {
    await renderLog("/c/vdtc/settings/send-log?message=m1");
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("region", { name: "Message text" })).toHaveTextContent(
      "Dear Asha, see you soon.",
    );
    expect(dialog.querySelector("script")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Resend" })).toBeInTheDocument();
  });

  it("shows a notice instead of the text of a message that holds a secret", async () => {
    await renderLog(
      "/c/vdtc/settings/send-log?message=m1",
      messageDetail({
        emailType: "staff_password_reset",
        bodyHidden: true,
        bodyHtml: "<p>hidden</p>",
      }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/one-time link or code/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("region", { name: "Message text" })).toBeNull();
  });

  it("resends after confirming", async () => {
    const user = userEvent.setup();
    const { resends } = await renderLog("/c/vdtc/settings/send-log?message=m1");
    const dialog = await screen.findByRole("dialog");
    await user.click(await within(dialog).findByRole("button", { name: "Resend" }));
    const confirmDialog = await screen.findByRole("alertdialog");
    await user.click(within(confirmDialog).getByRole("button", { name: "Resend" }));
    await waitFor(() => expect(resends).toEqual(["m1"]));
    await waitFor(() =>
      expect(toasts.success).toHaveBeenCalledWith("The email was queued to be sent again"),
    );
  });

  it("explains why a message cannot be resent", async () => {
    await renderLog(
      "/c/vdtc/settings/send-log?message=m1",
      messageDetail({
        canResend: false,
        resendBlockedReason: "A verification code cannot be resent.",
      }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText("A verification code cannot be resent."),
    ).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Resend" })).toBeNull();
  });

  it("has no accessibility violations", async () => {
    const { container } = await renderLog("/c/vdtc/settings/send-log");
    await screen.findByText("Second");
    expect(await axeViolations(container)).toEqual([]);
  });
});

// --- WhatsApp screen (C4) --------------------------------------------------------------------

import type { WhatsAppSettings } from "@/api/hooks/messages";

const TA_ME = makeMe({
  user: { ...makeMe().user, isTechnicalAdmin: true },
  companies: [makeCompany({ permissions: ["whatsapp.manage"], roles: ["technical_admin"] })],
});

const waSettings = (over: Partial<WhatsAppSettings> = {}): WhatsAppSettings => ({
  providerName: "acmewa",
  apiBaseUrl: "https://api.acmewa.example/v1",
  senderNumber: "+919876543210",
  accessTokenSet: true,
  webhookSecretSet: true,
  active: false,
  lockedReason: "No provider connected",
  templates: [
    {
      emailType: "rejection",
      label: "Rejection",
      providerTemplate: "rejected_v1",
      params: ["candidate_name"],
    },
    {
      emailType: "interview_invitation",
      label: "Interview invitation",
      providerTemplate: "",
      params: [],
    },
  ],
  updatedAt: "2026-12-01T09:00:00Z",
  ...over,
});

async function renderWhatsApp() {
  const saves: Array<Record<string, unknown>> = [];
  server.use(
    ...sessionHandlers(TA_ME),
    http.get("*/api/v1/c/vdtc/whatsapp", () => HttpResponse.json(waSettings())),
    http.put("*/api/v1/c/vdtc/whatsapp", async ({ request }) => {
      saves.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json(waSettings());
    }),
  );
  const { default: Page } = await import("./pages/WhatsAppPage");
  const view = renderWithProviders(<Page />, {
    route: "/c/vdtc/settings/whatsapp",
    path: "/c/:company/settings/whatsapp",
    me: TA_ME,
  });
  return { saves, ...view };
}

describe("WhatsApp screen", () => {
  it("locks the On switch with the reason and never shows a stored secret", async () => {
    await renderWhatsApp();
    expect(await screen.findByRole("heading", { level: 1, name: "WhatsApp" })).toBeInTheDocument();
    const toggle = await screen.findByRole("switch", { name: "WhatsApp is on" });
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
    expect(screen.getAllByText(/No provider connected/).length).toBeGreaterThan(0);
    expect(document.querySelectorAll('input[type="password"]')).toHaveLength(0);
    expect(screen.getAllByRole("button", { name: "Replace" })).toHaveLength(2);
  });

  it("sends a secret only when one was typed, and the template map", async () => {
    const user = userEvent.setup();
    const { saves } = await renderWhatsApp();
    const params = await screen.findByLabelText("Rejection: parameters");
    await user.clear(params);
    await user.type(params, "candidate_name, job_title");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saves).toHaveLength(1));
    const first = saves[0] as { templates: Array<Record<string, unknown>> } & Record<
      string,
      unknown
    >;
    expect("accessToken" in first).toBe(false);
    expect("webhookSecret" in first).toBe(false);
    expect("active" in first).toBe(false);
    expect(first.templates[0]).toEqual({
      emailType: "rejection",
      providerTemplate: "rejected_v1",
      params: ["candidate_name", "job_title"],
    });
    await user.click(screen.getAllByRole("button", { name: "Replace" })[0]!);
    await user.type(
      document.querySelector<HTMLInputElement>('input[type="password"]')!,
      "new-token",
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saves).toHaveLength(2));
    expect(saves[1]?.accessToken).toBe("new-token");
  });

  it("has no accessibility violations", async () => {
    const { container } = await renderWhatsApp();
    await screen.findByRole("switch", { name: "WhatsApp is on" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import type { SenderRow, SmtpConfigView } from "@/api/hooks/companies";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp, renderWithProviders } from "@/test/render";
import { SetupChecklistBanner } from "./components/SetupChecklistBanner";

vi.setConfig({ testTimeout: 20_000, hookTimeout: 60_000 });

const SECRET = "Super-Secret-Pw-999";
const ADMIN_KEYS = ["companies.manage", "senders.manage"];
const admin = () =>
  makeMe({
    user: { ...makeMe().user, isTechnicalAdmin: true },
    companies: [makeCompany({ permissions: ADMIN_KEYS, roles: ["technical_admin"] })],
  });

beforeAll(async () => {
  await Promise.all([
    import("./pages/SmtpSettingsPage"),
    import("./pages/SendersPage"),
    import("./pages/CompanySettingsPage"),
  ]);
});

const smtpView = (over: Partial<SmtpConfigView> = {}): SmtpConfigView => ({
  configured: true,
  smtp: {
    host: "smtp.example.com",
    port: 587,
    security: "starttls",
    username: "mailer@vdtc.co.in",
    passwordSet: true,
  },
  imap: {
    host: "imap.example.com",
    port: 993,
    security: "ssl",
    username: "",
    passwordSet: true,
    sentFolder: "Sent",
  },
  lastTest: null,
  updatedAt: "2026-12-01T09:00:00Z",
  ...over,
});

async function renderSmtp(view: SmtpConfigView | (() => SmtpConfigView)) {
  server.use(
    ...sessionHandlers(admin()),
    http.get("*/api/v1/c/vdtc/smtp", () =>
      HttpResponse.json(typeof view === "function" ? view() : view),
    ),
    http.get("*/api/v1/c/vdtc/setup-status", () =>
      HttpResponse.json({
        complete: true,
        smtpOk: true,
        domainsOk: true,
        senderOk: true,
        missing: [],
      }),
    ),
  );
  const { default: Page } = await import("./pages/SmtpSettingsPage");
  return renderWithProviders(<Page />, {
    route: "/c/vdtc/settings/smtp",
    path: "/c/:company/settings/smtp",
    me: admin(),
  });
}

describe("mail server screen", () => {
  it("never pre-fills a stored secret and offers Replace instead", async () => {
    await renderSmtp(smtpView());
    expect(await screen.findByDisplayValue("smtp.example.com")).toBeInTheDocument();
    expect(document.querySelectorAll('input[type="password"]')).toHaveLength(0);
    expect(document.body.textContent).not.toContain(SECRET);
    const replace = screen.getAllByRole("button", { name: "Replace" });
    expect(replace).toHaveLength(2);
    await userEvent.setup().click(replace[0]!);
    const input = document.querySelector<HTMLInputElement>('input[type="password"]')!;
    expect(input).toHaveAttribute("autocomplete", "new-password");
    expect(input.value).toBe("");
  });

  it("sends a new password only when one was typed", async () => {
    const user = userEvent.setup();
    const bodies: Array<Record<string, unknown>> = [];
    server.use(
      http.put("*/api/v1/c/vdtc/smtp", async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(smtpView());
      }),
    );
    await renderSmtp(smtpView());
    const host = await screen.findByDisplayValue("smtp.example.com");
    await user.clear(host);
    await user.type(host, "smtp2.example.com");
    await user.click(screen.getByRole("button", { name: "Save mail server" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    const first = bodies[0] as { smtp: Record<string, unknown>; imap: Record<string, unknown> };
    expect(first.smtp.host).toBe("smtp2.example.com");
    expect("password" in first.smtp).toBe(false);
    expect("password" in first.imap).toBe(false);

    await user.click(screen.getAllByRole("button", { name: "Replace" })[0]!);
    await user.type(document.querySelector<HTMLInputElement>('input[type="password"]')!, SECRET);
    await user.click(screen.getByRole("button", { name: "Save mail server" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect((bodies[1] as { smtp: Record<string, unknown> }).smtp.password).toBe(SECRET);
  });

  it("disables Test until the settings are saved and shows a passing result", async () => {
    const user = userEvent.setup();
    let tested = false;
    server.use(
      http.post("*/api/v1/c/vdtc/smtp/test", () => {
        tested = true;
        return HttpResponse.json({
          ok: true,
          testedAt: "2026-12-01T09:30:00Z",
          smtp: { ok: true, detail: "Connected, logged in and the server answered." },
          imap: { ok: true, detail: "Logged in and opened the Sent folder." },
        });
      }),
    );
    let view = smtpView();
    await renderSmtp(() => view);
    await screen.findByDisplayValue("smtp.example.com");
    expect(screen.getByText(/not been tested/)).toBeInTheDocument();
    expect(screen.getByText("Not tested")).toBeInTheDocument();

    view = smtpView({
      lastTest: {
        ok: true,
        testedAt: "2026-12-01T09:30:00Z",
        smtp: { ok: true, detail: "Connected, logged in and the server answered." },
        imap: { ok: true, detail: "Logged in and opened the Sent folder." },
      },
    });
    await user.click(screen.getByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(tested).toBe(true));
    expect(await screen.findByText("Logged in and opened the Sent folder.")).toBeInTheDocument();
    expect(screen.getAllByText("Test passed").length).toBeGreaterThan(0);
    expect(screen.getByText("01-12-2026 03:00 PM")).toBeInTheDocument(); // IST, 12-hour
  });

  it("shows which part failed, as text, when the Test fails", async () => {
    const user = userEvent.setup();
    let view = smtpView();
    server.use(
      http.post("*/api/v1/c/vdtc/smtp/test", () => {
        view = smtpView({
          lastTest: {
            ok: false,
            testedAt: "2026-12-01T09:30:00Z",
            smtp: {
              ok: false,
              detail: "The server refused the login (535). Check the username and password.",
            },
            imap: { ok: true, detail: "Logged in and opened the Sent folder." },
          },
        });
        return problem(
          400,
          "SMTP_TEST_FAILED",
          "The mail server test failed. See the details below.",
          {
            fieldErrors: {
              smtp: ["The server refused the login (535). Check the username and password."],
            },
          },
        );
      }),
    );
    await renderSmtp(() => view);
    await screen.findByDisplayValue("smtp.example.com");
    await user.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/refused the login \(535\)/)).toBeInTheDocument();
    expect(screen.getAllByText("Test failed")).toHaveLength(2); // overall and the SMTP part
    expect(screen.getByText("Test passed")).toBeInTheDocument(); // the IMAP half
  });

  it("blocks Test while there are unsaved changes", async () => {
    const user = userEvent.setup();
    await renderSmtp(smtpView());
    const host = await screen.findByDisplayValue("smtp.example.com");
    await user.type(host, "x");
    expect(screen.getByRole("button", { name: "Test connection" })).toBeDisabled();
    expect(screen.getByText("Save your changes first.")).toBeInTheDocument();
  });
});

const sender = (over: Partial<SenderRow> = {}): SenderRow => ({
  id: "s1",
  fromName: "VDTC Careers",
  fromEmail: "careers@vdtc.co.in",
  loginUsername: "",
  passwordSet: false,
  isDefault: false,
  status: "active",
  lastTestOk: null,
  lastTestedAt: null,
  lastTestDetail: "",
  createdAt: "2026-12-01T09:00:00Z",
  updatedAt: "2026-12-01T09:00:00Z",
  ...over,
});

async function renderSenders(rows: SenderRow[]) {
  server.use(
    ...sessionHandlers(admin()),
    http.get("*/api/v1/c/vdtc/senders", () =>
      HttpResponse.json({ results: rows, nextCursor: null, prevCursor: null, count: rows.length }),
    ),
    http.get("*/api/v1/c/vdtc/allowed-domains", () =>
      HttpResponse.json({
        domains: ["vdtc.co.in"],
        devExceptionDomains: [],
        updatedAt: "2026-12-01T09:00:00Z",
      }),
    ),
    http.get("*/api/v1/c/vdtc/setup-status", () =>
      HttpResponse.json({
        complete: true,
        smtpOk: true,
        domainsOk: true,
        senderOk: true,
        missing: [],
      }),
    ),
  );
  const { default: Page } = await import("./pages/SendersPage");
  return renderWithProviders(<Page />, {
    route: "/c/vdtc/settings/senders",
    path: "/c/:company/settings/senders",
    me: admin(),
  });
}

describe("senders screen", () => {
  it("lists senders with text status and gates Make default on a passing test", async () => {
    await renderSenders([
      sender(),
      sender({
        id: "s2",
        fromEmail: "hr@vdtc.co.in",
        fromName: "HR",
        lastTestOk: true,
        lastTestedAt: "2026-12-01T09:30:00Z",
      }),
    ]);
    expect(await screen.findByText("careers@vdtc.co.in")).toBeInTheDocument();
    expect(screen.getByText("Not tested")).toBeInTheDocument();
    expect(screen.getByText("Test passed")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Make careers@vdtc.co.in the default" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "Make hr@vdtc.co.in the default" })).toBeEnabled();
  });

  it("shows the server's field error when the email is outside the allowed domains", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/c/vdtc/senders", () =>
        problem(400, "SENDER_DOMAIN_NOT_ALLOWED", "hr@gmail.com is not on an allowed domain.", {
          fieldErrors: { fromEmail: ["This domain is not in the company's allowed domains."] },
        }),
      ),
    );
    await renderSenders([]);
    await user.click(await screen.findByRole("button", { name: "Add sender" }));
    const dialog = await screen.findByRole("dialog", { name: "Add sender" });
    await user.type(within(dialog).getByLabelText(/Display name/), "HR");
    await user.type(within(dialog).getByLabelText(/Sender email/), "hr@gmail.com");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("This domain is not in the company's allowed domains."),
    ).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/Sender email/)).toHaveAttribute("aria-invalid", "true");
    expect(
      within(dialog).getByText(/Must be on an allowed domain: vdtc.co.in/),
    ).toBeInTheDocument();
  });

  it("never pre-fills the mailbox password when editing", async () => {
    const user = userEvent.setup();
    await renderSenders([sender({ loginUsername: "box", passwordSet: true })]);
    await user.click(await screen.findByRole("button", { name: "Edit careers@vdtc.co.in" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit sender" });
    expect(within(dialog).getByDisplayValue("box")).toBeInTheDocument();
    expect(dialog.querySelectorAll('input[type="password"]')).toHaveLength(0);
    expect(within(dialog).getByRole("button", { name: "Replace" })).toBeInTheDocument();
  });

  it("posts the test and refreshes the list", async () => {
    const user = userEvent.setup();
    let called = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/senders/s1/test", () => {
        called += 1;
        return HttpResponse.json({
          ok: true,
          testedAt: "2026-12-01T09:30:00Z",
          detail: "Test message sent.",
          messageId: "m1",
          redirected: false,
        });
      }),
    );
    await renderSenders([sender()]);
    await user.click(
      await screen.findByRole("button", { name: "Send a test from careers@vdtc.co.in" }),
    );
    await waitFor(() => expect(called).toBe(1));
  });

  it("confirms before deactivating", async () => {
    const user = userEvent.setup();
    let called = 0;
    server.use(
      http.post("*/api/v1/c/vdtc/senders/s1/deactivate", () => {
        called += 1;
        return HttpResponse.json(sender({ status: "inactive" }));
      }),
    );
    await renderSenders([sender({ isDefault: true, lastTestOk: true })]);
    await user.click(await screen.findByRole("button", { name: "Deactivate careers@vdtc.co.in" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(/default sender/);
    expect(called).toBe(0);
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(called).toBe(1));
  });
});

describe("company settings screen", () => {
  it("rejects wildcard domains before calling the server and saves clean lists", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      ...sessionHandlers(admin()),
      http.get("*/api/v1/c/vdtc/settings", () =>
        HttpResponse.json({
          id: "c1",
          slug: "vdtc",
          name: "V. D. Tiwari & Co.",
          legalName: "V. D. Tiwari & Co.",
          code: "VDTC",
          address: "",
          brandTokens: {
            primary: "#1B2A4A",
            accent: "#E8692E",
            headingFont: "Cormorant Garamond",
            bodyFont: "Inter",
          },
          declarationText: "I declare that the information I have given is true and complete.",
          logoUrl: null,
          setupComplete: true,
          updatedAt: "2026-12-01T09:00:00Z",
        }),
      ),
      http.get("*/api/v1/c/vdtc/allowed-domains", () =>
        HttpResponse.json({
          domains: ["vdtc.co.in"],
          devExceptionDomains: [],
          updatedAt: "2026-12-01T09:00:00Z",
        }),
      ),
      http.get("*/api/v1/c/vdtc/allowed-origins", () =>
        HttpResponse.json({ origins: ["https://vdtc.co.in"], updatedAt: "2026-12-01T09:00:00Z" }),
      ),
      http.get("*/api/v1/c/vdtc/setup-status", () =>
        HttpResponse.json({
          complete: true,
          smtpOk: true,
          domainsOk: true,
          senderOk: true,
          missing: [],
        }),
      ),
      http.put("*/api/v1/c/vdtc/allowed-domains", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({
          domains: ["vdtc.co.in", "careers.vdtc.co.in"],
          devExceptionDomains: [],
          updatedAt: "2026-12-01T09:05:00Z",
        });
      }),
    );
    const { default: Page } = await import("./pages/CompanySettingsPage");
    renderWithProviders(<Page />, {
      route: "/c/vdtc/settings/company",
      path: "/c/:company/settings/company",
      me: admin(),
    });
    const box = await screen.findByLabelText(/Domains \(one per line\)/);
    await waitFor(() => expect(box).toHaveValue("vdtc.co.in"));
    await user.type(box, "{enter}*.vdtc.co.in");
    const card = box.closest("section")!;
    await user.click(within(card).getByRole("button", { name: "Save" }));
    expect(await within(card).findByText(/wildcards are not allowed/)).toBeInTheDocument();
    expect(bodies).toHaveLength(0);
    await user.clear(box);
    await user.type(box, "vdtc.co.in{enter}careers.vdtc.co.in");
    await user.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(bodies).toEqual([{ domains: ["vdtc.co.in", "careers.vdtc.co.in"] }]),
    );
    expect(await screen.findByLabelText("Branding preview")).toBeInTheDocument();
  });
});

describe("set-up banner", () => {
  const status = (missing: string[]) =>
    http.get("*/api/v1/c/vdtc/setup-status", () =>
      HttpResponse.json({
        complete: missing.length === 0,
        smtpOk: !missing.includes("SMTP"),
        domainsOk: !missing.includes("DOMAINS"),
        senderOk: !missing.includes("SENDER"),
        missing,
      }),
    );

  it("lists missing steps with links for the technical admin", async () => {
    server.use(status(["SMTP", "SENDER"]));
    renderWithProviders(<SetupChecklistBanner company="vdtc" />, {
      route: "/c/vdtc/jobs",
      path: "/c/:company/jobs",
      me: admin(),
    });
    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent("Company set-up is not finished");
    expect(within(banner).getByRole("link", { name: /Mail server settings/ })).toHaveAttribute(
      "href",
      "/c/vdtc/settings/smtp",
    );
    expect(within(banner).getByRole("link", { name: /default sender/ })).toHaveAttribute(
      "href",
      "/c/vdtc/settings/senders",
    );
    expect(within(banner).queryByText(/Allowed email domains/)).toBeNull();
  });

  it("tells everyone else to ask the administrator, with no links", async () => {
    server.use(status(["DOMAINS"]));
    renderWithProviders(<SetupChecklistBanner company="vdtc" />, {
      route: "/c/vdtc/jobs",
      path: "/c/:company/jobs",
      me: makeMe(),
    });
    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent(/Ask the technical administrator/);
    expect(within(banner).queryByRole("link")).toBeNull();
  });

  it("renders nothing when set-up is complete", async () => {
    server.use(status([]));
    const { container } = renderWithProviders(<SetupChecklistBanner company="vdtc" />, {
      route: "/c/vdtc/jobs",
      path: "/c/:company/jobs",
      me: admin(),
    });
    await new Promise((r) => setTimeout(r, 100));
    expect(container.querySelector('[role="status"]')).toBeNull();
  });
});

describe("routes and permissions", () => {
  it("registers the three setup screens and nav items under Company and messages", () => {
    const paths = registry.routes.filter((r) => r.path.startsWith("settings/")).map((r) => r.path);
    expect(paths).toEqual(
      expect.arrayContaining(["settings/company", "settings/smtp", "settings/senders"]),
    );
    const items = registry.nav.filter((n) => n.section === "Company and messages").map((n) => n.to);
    expect(items).toEqual(
      expect.arrayContaining(["settings/company", "settings/smtp", "settings/senders"]),
    );
  });

  it("shows a 403 page to someone without senders.manage", async () => {
    const me = makeMe({ companies: [makeCompany({ permissions: ["companies.manage"] })] });
    server.use(...sessionHandlers(me));
    renderApp(registry, { route: "/c/vdtc/settings/smtp", me });
    expect(
      await screen.findByRole("heading", { level: 1, name: /not allowed|permission|access/i }),
    ).toBeInTheDocument();
  });
});

describe("accessibility", () => {
  it("has no axe violations on the mail server screen", async () => {
    const { axeViolations } = await import("@/test/axe");
    const { container } = await renderSmtp(smtpView());
    await screen.findByDisplayValue("smtp.example.com");
    expect(await axeViolations(container)).toEqual([]);
  });
});

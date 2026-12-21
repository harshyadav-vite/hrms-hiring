import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import type { StatusPayload } from "@/api/hooks/status";
import { axeViolations } from "@/test/axe";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";
import { SectionHost, collectSections, type StatusSection } from "./sectionHost";

vi.setConfig({ testTimeout: 30000 });

beforeAll(async () => {
  await import("./pages/StatusPage");
});

const TOKEN = "tok_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789";
const ROUTE = `/status/${TOKEN}`;
const URL_PATTERN = `*/api/v1/public/applications/${TOKEN}`;

function payload(
  overrides: Partial<StatusPayload["application"]> = {},
  extra: Partial<StatusPayload> = {},
): StatusPayload {
  return {
    application: {
      number: "VDTC-AUD-2026-0007",
      jobTitle: "Audit Associate",
      companyName: "V. D. Tiwari & Co.",
      companySlug: "vdtc",
      submittedAt: "2026-11-30T09:00:00Z",
      status: "Under review",
      canWithdraw: true,
      isClosed: false,
      ...overrides,
    },
    timeline: [
      { label: "Received", at: "2026-11-30T09:00:00Z" },
      { label: "Under review", at: "2026-12-01T05:30:00Z" },
    ],
    sections: {},
    branding: {
      primary: "#1B2A4A",
      accent: null,
      headingFont: "Cormorant Garamond",
      bodyFont: null,
      logoUrl: null,
    },
    ...extra,
  };
}

const user = () => userEvent.setup({ delay: null });

describe("status page", () => {
  it("shows the application, a dated timeline in IST and the withdraw button", async () => {
    server.use(http.get(URL_PATTERN, () => HttpResponse.json(payload())));
    renderApp(registry, { route: ROUTE });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Your application" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText("VDTC-AUD-2026-0007")).toBeInTheDocument();
    expect(screen.getByText("Audit Associate")).toBeInTheDocument();
    const items = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Received");
    expect(items[0]).toHaveTextContent("30 Nov 2026, 02:30 PM"); // 09:00 UTC is 02:30 PM IST
    expect(items[1]).toHaveTextContent("01 Dec 2026, 11:00 AM");
    expect(items[1]).toHaveAttribute("aria-current", "step");
    expect(screen.getByRole("button", { name: "Withdraw application" })).toBeInTheDocument();
    // no export / correction / erasure controls (DPDP is out of scope)
    expect(
      screen.queryByRole("button", { name: /export|download|delete|erase|correct/i }),
    ).toBeNull();
  });

  it("never puts the token on the page or in the document title", async () => {
    server.use(http.get(URL_PATTERN, () => HttpResponse.json(payload())));
    const { container } = renderApp(registry, { route: ROUTE });
    await screen.findByRole("heading", { level: 1, name: "Your application" });
    expect(container.innerHTML).not.toContain(TOKEN);
    expect(document.title).not.toContain(TOKEN);
    expect(document.head.querySelector('meta[name="referrer"]')).toHaveAttribute(
      "content",
      "no-referrer",
    );
  });

  it("on a new device asks for the code to the masked address, then shows the page", async () => {
    let trusted = false;
    const sent: Record<string, unknown>[] = [];
    server.use(
      http.get(URL_PATTERN, () =>
        trusted
          ? HttpResponse.json(payload())
          : problem(401, "OTP_REQUIRED", "Please verify your email address to continue.", {
              maskedEmail: "ra****@example.test",
            }),
      ),
      http.post("*/api/v1/public/otp/send", async ({ request }) => {
        sent.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json({
          sent: true,
          maskedEmail: "ra****@example.test",
          resendAfterSeconds: 60,
          expiresInMinutes: 10,
        });
      }),
      http.post("*/api/v1/public/otp/verify", () => {
        trusted = true;
        return HttpResponse.json({ verified: true, maskedEmail: "ra****@example.test" });
      }),
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    expect(await screen.findByText(/ra\*\*\*\*@example\.test/)).toBeInTheDocument();
    expect(sent).toEqual([{ purpose: "status", token: TOKEN }]); // no typed email
    await u.type(await screen.findByLabelText(/6-digit code/), "123456");
    await u.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("VDTC-AUD-2026-0007")).toBeInTheDocument();
  });

  it("answers an unknown or wrong link with one neutral message", async () => {
    server.use(
      http.get(URL_PATTERN, () => problem(404, "NOT_FOUND", "We could not find that status link.")),
    );
    renderApp(registry, { route: ROUTE });
    expect(
      await screen.findByRole("heading", { level: 1, name: "We could not find this page" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Check that you copied the whole link/)).toBeInTheDocument();
  });

  it("withdraws after a confirmation with an optional reason, and then shows the closed state", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.get(URL_PATTERN, () => HttpResponse.json(payload())),
      http.post(`${URL_PATTERN}/withdraw`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(
          payload(
            { status: "Withdrawn", canWithdraw: false, isClosed: true },
            {
              timeline: [
                { label: "Received", at: "2026-11-30T09:00:00Z" },
                { label: "Withdrawn", at: "2026-12-02T06:00:00Z" },
              ],
            },
          ),
        );
      }),
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    await u.click(await screen.findByRole("button", { name: "Withdraw application" }));
    const dialog = await screen.findByRole("alertdialog");
    await u.type(within(dialog).getByLabelText(/Reason/), "Found another job");
    await u.click(within(dialog).getByRole("button", { name: "Withdraw application" }));
    expect(
      await screen.findByText(/You withdrew this application on 02 Dec 2026/),
    ).toBeInTheDocument();
    expect(bodies).toEqual([{ reason: "Found another job" }]);
    expect(screen.queryByRole("button", { name: "Withdraw application" })).toBeNull();
  });

  it("explains a 409 COMPANY_INACTIVE on withdraw and reloads the page", async () => {
    let loads = 0;
    server.use(
      http.get(URL_PATTERN, () => {
        loads += 1;
        return HttpResponse.json(payload(loads > 1 ? { canWithdraw: false } : {}));
      }),
      http.post(`${URL_PATTERN}/withdraw`, () =>
        problem(409, "COMPANY_INACTIVE", "This employer is not taking changes."),
      ),
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    await u.click(await screen.findByRole("button", { name: "Withdraw application" }));
    const dialog = await screen.findByRole("alertdialog");
    await u.click(within(dialog).getByRole("button", { name: "Withdraw application" }));
    expect(
      await screen.findByText("This company is no longer accepting changes through this page."),
    ).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Withdraw application" })).toBeNull());
  });

  it("offers the company's withdraw reasons, sends the picked text, and Other lets them type", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.get(URL_PATTERN, () =>
        HttpResponse.json(
          payload(
            {},
            {
              reasonOptions: {
                offerDecline: [],
                candidateWithdraw: ["Found another job", "Personal reasons"],
                interviewCantAttend: [],
              },
            },
          ),
        ),
      ),
      http.post(`${URL_PATTERN}/withdraw`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(
          payload({ status: "Withdrawn", canWithdraw: false, isClosed: true }),
        );
      }),
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    await u.click(await screen.findByRole("button", { name: "Withdraw application" }));
    const dialog = await screen.findByRole("alertdialog");
    await u.selectOptions(within(dialog).getByLabelText(/^Reason/), "Personal reasons");
    await u.click(within(dialog).getByRole("button", { name: "Withdraw application" }));
    await screen.findByText(/You withdrew this application/);
    expect(bodies).toEqual([{ reason: "Personal reasons" }]);
  });

  it("falls back to a text box when the lists are empty or absent", async () => {
    server.use(
      http.get(URL_PATTERN, () =>
        HttpResponse.json(
          payload(
            {},
            { reasonOptions: { offerDecline: [], candidateWithdraw: [], interviewCantAttend: [] } },
          ),
        ),
      ),
    );
    renderApp(registry, { route: ROUTE });
    await user().click(await screen.findByRole("button", { name: "Withdraw application" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(within(dialog).getByLabelText(/Reason/)).toHaveAttribute("maxlength", "500");
  });

  it("does not withdraw when the candidate cancels", async () => {
    let calls = 0;
    server.use(
      http.get(URL_PATTERN, () => HttpResponse.json(payload())),
      http.post(`${URL_PATTERN}/withdraw`, () => {
        calls += 1;
        return HttpResponse.json(payload());
      }),
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    await u.click(await screen.findByRole("button", { name: "Withdraw application" }));
    await u.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel" }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls).toBe(0);
  });

  it.each([
    ["Hired", /Congratulations/],
    ["Not selected", /We will not be taking this application further/],
    ["Withdrawn", /You withdrew this application/],
  ])("shows only the outcome for %s", async (status, text) => {
    server.use(
      http.get(URL_PATTERN, () =>
        HttpResponse.json(payload({ status, canWithdraw: false, isClosed: true })),
      ),
    );
    renderApp(registry, { route: ROUTE });
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Withdraw application" })).toBeNull();
  });

  it("has no accessibility violations", async () => {
    server.use(http.get(URL_PATTERN, () => HttpResponse.json(payload())));
    const { container } = renderApp(registry, { route: ROUTE });
    await screen.findByRole("heading", { level: 1, name: "Your application" });
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("section host", () => {
  const Hello: StatusSection["Component"] = ({ data, token, refresh }) => (
    <div>
      <h2>Interviews</h2>
      <p>{String((data as { when: string }).when)}</p>
      <p>{token}</p>
      <button onClick={refresh}>Reload</button>
    </div>
  );
  const Broken: StatusSection["Component"] = () => {
    throw new Error("section blew up");
  };

  it("renders only sections the server sent data for, in order, with token, data and refresh", async () => {
    const refresh = vi.fn();
    const registered: StatusSection[] = [
      { id: "documents", order: 20, Component: () => <p>Documents part</p> },
      { id: "interviews", order: 10, Component: Hello },
      { id: "offer", order: 30, Component: () => <p>Offer part</p> },
    ];
    render(
      <SectionHost
        token="abc"
        sections={{ documents: {}, interviews: { when: "Tomorrow" } }}
        refresh={refresh}
        registered={registered}
      />,
    );
    const parts = document.querySelectorAll("[data-status-section]");
    expect([...parts].map((p) => p.getAttribute("data-status-section"))).toEqual([
      "interviews",
      "documents",
    ]);
    expect(screen.getByText("Tomorrow")).toBeInTheDocument();
    expect(screen.getByText("abc")).toBeInTheDocument();
    expect(screen.queryByText("Offer part")).toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Reload" }));
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("isolates a section that throws", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <SectionHost
        token="abc"
        sections={{ bad: {}, good: {} }}
        refresh={() => undefined}
        registered={[
          { id: "bad", order: 1, Component: Broken },
          { id: "good", order: 2, Component: () => <p>Still here</p> },
        ]}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("This part could not be shown");
    expect(screen.getByText("Still here")).toBeInTheDocument();
    spy.mockRestore();
  });

  it("refuses two sections with the same id in development", () => {
    const a = { statusSections: [{ id: "x", order: 1, Component: () => null }] };
    const b = { statusSections: [{ id: "x", order: 2, Component: () => null }] };
    expect(() =>
      collectSections(
        { "/src/modules/a/statusSections.tsx": a, "/src/modules/b/statusSections.tsx": b },
        true,
      ),
    ).toThrow(/Duplicate/);
    const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect(collectSections({ "/a": a, "/b": b }, false)).toHaveLength(1);
    quiet.mockRestore();
  });
});

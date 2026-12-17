import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axeViolations } from "@/shared/hooks/testing";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithDataRouter } from "@/test/render";
import { listBody, makeAdminCompany, techAdminMe } from "../testData";
import NewCompanyWizard from "./NewCompanyWizard";

vi.setConfig({ testTimeout: 120_000 }); // heavy MUI dialogs; never below the global 30 s on a loaded PC
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const vdtc = makeAdminCompany();
const vite = makeAdminCompany({
  id: "c-2",
  name: "Vite Knowledge Pvt. Ltd.",
  code: "VITE",
  slug: "vite",
  brandTokens: { primary: "#0A5C36", accent: "#C0392B" },
});

interface Sent {
  body: Record<string, unknown> | null;
  key: string | null;
}

function serve(opts: { taken?: boolean; created?: () => Response | Promise<Response> } = {}): Sent {
  const sent: Sent = { body: null, key: null };
  server.use(
    http.get("*/api/v1/admin/companies/check", ({ request }) => {
      const url = new URL(request.url);
      const out: Record<string, unknown> = {};
      const slug = url.searchParams.get("slug");
      const code = url.searchParams.get("code");
      if (slug !== null) {
        out.slug = opts.taken
          ? {
              value: slug,
              valid: true,
              available: false,
              reason: "taken",
              message: "Another company already uses this web address.",
            }
          : { value: slug, valid: true, available: true };
      }
      if (code !== null) out.code = { value: code, valid: true, available: true };
      return HttpResponse.json(out);
    }),
    http.get("*/api/v1/admin/companies", () => HttpResponse.json(listBody([vdtc, vite]))),
    http.get("*/api/v1/users", () =>
      HttpResponse.json(
        listBody([
          {
            id: "u-9",
            fullName: "Ravi Kumar",
            email: "ravi@vdtc.co.in",
            employeeId: "E-9",
            status: "active",
          },
        ]),
      ),
    ),
    http.get("*/api/v1/me", () => HttpResponse.json(techAdminMe())),
    http.post("*/api/v1/admin/companies", async ({ request }) => {
      sent.body = (await request.json()) as Record<string, unknown>;
      sent.key = request.headers.get("Idempotency-Key");
      if (opts.created) return opts.created();
      return HttpResponse.json(
        {
          ...makeAdminCompany({ id: "c-3", name: "Newco", code: "NEWCO", slug: "newco" }),
          initialised: {},
          members: 1,
          warnings: [],
        },
        { status: 201 },
      );
    }),
  );
  return sent;
}

function open(onClose = vi.fn()) {
  const result = renderWithDataRouter(<NewCompanyWizard open onClose={onClose} />, {
    me: techAdminMe(),
    route: "/c/vdtc/jobs",
  });
  return { ...result, onClose };
}

beforeEach(() => {
  window.localStorage.clear();
  toast.success.mockClear();
  toast.error.mockClear();
});

async function fillStep1(user: ReturnType<typeof userEvent.setup>, code = "NEWCO") {
  await user.type(await screen.findByLabelText(/Display name/), "Newco Pvt. Ltd.");
  await user.type(screen.getByLabelText(/Short code/), code);
}

const next = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole("button", { name: "Next" }));

describe("New company wizard", () => {
  it("suggests the web address from the name, shows the careers link and warns it is permanent", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    expect(screen.getByLabelText(/Web address/)).toHaveValue("newco");
    expect(screen.getByText(/Careers link:.*\/careers\/newco\/jobs/)).toBeInTheDocument();
    expect(screen.getByText(/cannot be changed later/)).toBeInTheDocument();
    // The live check answers in a status region.
    expect(await screen.findByText("This web address is free.")).toBeInTheDocument();
    expect(screen.getByText("This short code is free.")).toBeInTheDocument();
  });

  it("stops on step 1 with announced errors for missing and invalid values", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await screen.findByLabelText(/Display name/);
    await next(user);
    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent(/Enter the company name/);
    expect(screen.getByLabelText(/Display name/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/Short code/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("heading", { name: /Step 1 of 4/ })).toBeInTheDocument();
  });

  it("refuses a web address the server says is taken", async () => {
    serve({ taken: true });
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    await next(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(/already uses this web address/);
    expect(screen.getByRole("heading", { name: /Step 1 of 4/ })).toBeInTheDocument();
  });

  it("validates domains and origins on step 2 and takes colours from the chosen company", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    await next(user);
    await screen.findByRole("heading", { name: /Step 2 of 4/ });
    // Default source is the company the admin is in (vdtc): its colours are filled in.
    await waitFor(() => expect(screen.getByLabelText(/Primary colour/)).toHaveValue("#112233"));
    await user.selectOptions(screen.getByLabelText(/Start from the look of/), "vite");
    await waitFor(() => expect(screen.getByLabelText(/Primary colour/)).toHaveValue("#0A5C36"));
    // Origins follow the domains until edited.
    await user.type(screen.getByLabelText(/Allowed email domains/), "newco.in");
    await waitFor(() =>
      expect(screen.getByLabelText(/Allowed browser origins/)).toHaveValue(
        "https://newco.in\nhttps://www.newco.in",
      ),
    );
    await user.clear(screen.getByLabelText(/Allowed email domains/));
    await user.type(screen.getByLabelText(/Allowed email domains/), "*.newco.in");
    await next(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(/wildcards are not allowed/);
  });

  it("creates the company with every choice, one Idempotency-Key, and lands on set-up", async () => {
    const sent = serve();
    const user = userEvent.setup();
    const { router, onClose } = open();
    await fillStep1(user);
    await next(user);
    await screen.findByRole("heading", { name: /Step 2 of 4/ });
    await user.type(screen.getByLabelText(/Allowed email domains/), "newco.in");
    await next(user);
    // Step 3: departments copied from vdtc; email templates copied; the rest default.
    await screen.findByRole("heading", { name: /Step 3 of 4/ });
    await user.selectOptions(screen.getByLabelText("Departments"), "copy");
    await user.selectOptions(screen.getByLabelText(/Copy departments from/), "vdtc");
    await user.click(
      screen.getByRole("checkbox", { name: /Copy email templates from a company/i }),
    );
    await user.selectOptions(screen.getByLabelText(/Source company for email templates/), "vdtc");
    await next(user);
    // Step 4: one person with a role.
    await screen.findByRole("heading", { name: /Step 4 of 4/ });
    expect(screen.getByText(/No HR admin is chosen/)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Find a person/), "ravi");
    await user.click(await screen.findByRole("button", { name: "Add Ravi Kumar" }));
    const roles = screen.getByRole("group", { name: "Roles for Ravi Kumar" });
    await user.click(within(roles).getByRole("checkbox", { name: "HR admin" }));
    expect(screen.queryByText(/No HR admin is chosen/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create company" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/c/newco/settings/smtp"));
    expect(onClose).toHaveBeenCalled();
    expect(sent.key).toBeTruthy();
    expect(sent.body).toMatchObject({
      name: "Newco Pvt. Ltd.",
      code: "NEWCO",
      slug: "newco",
      allowedEmailDomains: ["newco.in"],
      allowedOrigins: ["https://newco.in", "https://www.newco.in"],
      branding: { source: "vdtc", brandTokens: { primary: "#112233", accent: "#445566" } },
      emailTemplates: { mode: "copy", source: "vdtc" },
      offerTemplates: { mode: "standard" },
      stages: { mode: "none" },
      members: [{ userId: "u-9", roles: ["hr_admin"] }],
    });
    const masters = sent.body?.masters as Array<{ kind: string; mode: string; source?: string }>;
    expect(masters.find((m) => m.kind === "departments")).toEqual({
      kind: "departments",
      mode: "copy",
      source: "vdtc",
    });
    expect(masters.find((m) => m.kind === "employment-types")?.mode).toBe("standard");
    expect(toast.success).toHaveBeenCalled();
  });

  it("asks for a source company before leaving step 3", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    await next(user);
    await screen.findByRole("heading", { name: /Step 2 of 4/ });
    await next(user);
    await screen.findByRole("heading", { name: /Step 3 of 4/ });
    await user.selectOptions(screen.getByLabelText("Skills"), "copy");
    await next(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Skills: choose the company/);
    expect(screen.getByRole("heading", { name: /Step 3 of 4/ })).toBeInTheDocument();
  });

  it("goes back to the step a server conflict belongs to", async () => {
    serve({
      created: () =>
        problem(409, "CONFLICT", "A company with these details already exists.", {
          fieldErrors: { slug: ["Another company already uses this web address."] },
        }),
    });
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    for (const step of [2, 3, 4]) {
      await next(user);
      await screen.findByRole("heading", { name: new RegExp(`Step ${step} of 4`) });
    }
    await user.click(screen.getByRole("button", { name: "Create company" }));
    await screen.findByRole("heading", { name: /Step 1 of 4/ });
    expect(await screen.findByRole("alert")).toHaveTextContent(/already uses this web address/);
  });

  it("goes back one step and keeps what was typed", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    await next(user);
    await screen.findByRole("heading", { name: /Step 2 of 4/ });
    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByLabelText(/Display name/)).toHaveValue("Newco Pvt. Ltd.");
  });

  it("has no serious accessibility problems on any step", async () => {
    serve();
    const user = userEvent.setup();
    open();
    await fillStep1(user);
    for (let step = 1; step <= 4; step += 1) {
      const dialog = await screen.findByRole("dialog");
      await screen.findByRole("heading", { name: new RegExp(`Step ${step} of 4`) });
      expect(await axeViolations(dialog)).toEqual([]);
      if (step < 4) await next(user);
    }
  });
});

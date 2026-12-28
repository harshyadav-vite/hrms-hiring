import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import { buildRegistry } from "@/app/registry";
import type { ModuleRoute, NavItem } from "@/app/registry-types";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";

vi.setConfig({ testTimeout: 15_000, hookTimeout: 60_000 });

describe("accessibility (axe, WCAG 2.1 A/AA)", () => {
  beforeAll(async () => {
    await Promise.all([
      import("@/modules/auth/pages/LoginPage"),
      import("@/modules/account/pages/AccountPage"),
    ]);
  });

  it("login page has no violations", async () => {
    const { container } = renderApp(registry, { route: "/login" });
    await screen.findByRole("heading", { level: 1, name: "Sign in" });
    expect(await axeViolations(container)).toEqual([]);
  });

  it("login page with an error shown has no violations", async () => {
    server.use(
      http.post("*/api/v1/auth/login", () =>
        HttpResponse.json(
          {
            code: "INVALID_CREDENTIALS",
            title: "x",
            detail: "The email or password is incorrect.",
          },
          { status: 400 },
        ),
      ),
    );
    const { container } = renderApp(registry, { route: "/login" });
    const { default: userEvent } = await import("@testing-library/user-event");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/^Email/), "a@b.co");
    await user.type(screen.getByLabelText(/^Password/), "whatever");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("alert");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("the staff shell (AppLayout) with a page has no violations", async () => {
    const routes: ModuleRoute[] = [
      {
        path: "jobs",
        area: "company",
        permission: "jobs.view",
        title: "Jobs",
        load: () => Promise.resolve({ default: () => <h1>Jobs page</h1> }),
      },
    ];
    const nav: NavItem[] = [
      {
        id: "jobs",
        label: "Jobs",
        to: "jobs",
        area: "company",
        section: "Hiring",
        order: 1,
        icon: "Briefcase",
        permission: "jobs.view",
      },
      {
        id: "smtp",
        label: "SMTP",
        to: "settings/smtp",
        area: "company",
        section: "Hiring setup",
        order: 1,
        icon: "Settings",
        permission: "jobs.view",
      },
    ];
    const reg = buildRegistry(
      { routes: { a: { routes } }, nav: { a: { navItems: nav } }, commands: {} },
      { strict: true },
    );
    const me = makeMe({
      companies: [
        makeCompany({ slug: "vdtc", permissions: ["jobs.view"] }),
        makeCompany({ slug: "vite", permissions: ["jobs.view"] }),
      ],
    });
    server.use(...sessionHandlers(me));
    const { container } = renderApp(reg, { route: "/c/vdtc/jobs", me });
    await screen.findByRole("heading", { level: 1, name: "Jobs page" });
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(1);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("the 403 company page and the account page have no violations", async () => {
    server.use(
      http.get("*/api/v1/notifications/preferences", () =>
        HttpResponse.json({
          preferences: [
            { type: "offer.accepted", label: "A candidate accepted an offer", email: true },
          ],
        }),
      ),
      ...sessionHandlers(makeMe()),
    );
    const denied = renderApp(registry, { route: "/c/other/", me: true });
    await screen.findByRole("heading", { level: 1, name: "You don't have access to this company" });
    expect(await axeViolations(denied.container)).toEqual([]);
    denied.unmount();
    const account = renderApp(registry, { route: "/account", me: true });
    await screen.findByRole("switch", { name: "A candidate accepted an offer" });
    expect(await axeViolations(account.container)).toEqual([]);
  });
});

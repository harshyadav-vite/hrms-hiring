import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ComponentType } from "react";
import { App } from "@/app/App";
import { buildRegistry, type Registry } from "@/app/registry";
import type { ModuleRoute, NavItem } from "@/app/registry-types";
import { resetBootstrapForTests } from "@/shared/auth/bootstrap";
import { useAuthStore } from "@/shared/auth/authStore";
import { isUnderItem, matchesQuery, resolveTo, switchCompanyPath } from "@/shared/layout/navModel";
import { makeCompany, makeMe, resetAuthStore } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";

function page(title: string): () => Promise<{ default: ComponentType }> {
  return () => Promise.resolve({ default: () => <h1>{title}</h1> });
}

const fakeA = {
  routes: [
    {
      path: "requisitions",
      area: "company",
      permission: "requisitions.view",
      title: "Requisitions",
      load: page("Requisitions page"),
    },
    {
      path: "jobs",
      area: "company",
      permission: "jobs.view",
      title: "Jobs",
      load: page("Jobs page"),
    },
    {
      path: "jobs/:id/build",
      area: "company",
      permission: "jobs.create",
      title: "Job builder",
      load: page("Builder page"),
    },
    {
      path: "users",
      area: "admin",
      permission: "users.manage",
      title: "Users",
      load: page("Users page"),
    },
    { path: "/account", area: "staff", title: "Account", load: page("Account page") },
  ] satisfies ModuleRoute[],
  nav: [
    {
      id: "requisitions",
      label: "Requisitions",
      to: "requisitions",
      area: "company",
      section: "Hiring",
      order: 10,
      icon: "ClipboardList",
      permission: "requisitions.view",
    },
    {
      id: "jobs",
      label: "Jobs",
      to: "jobs",
      area: "company",
      section: "Hiring",
      order: 20,
      icon: "Briefcase",
      permission: "jobs.view",
    },
  ] satisfies NavItem[],
};
const fakeB = {
  routes: [
    {
      path: "settings/smtp",
      area: "company",
      permission: "companies.manage",
      title: "SMTP",
      load: page("SMTP page"),
    },
  ] satisfies ModuleRoute[],
  nav: [
    {
      id: "smtp",
      label: "SMTP settings",
      to: "settings/smtp",
      area: "company",
      section: "Hiring setup",
      order: 10,
      icon: "Settings",
      permission: "companies.manage",
    },
    {
      id: "users",
      label: "Users",
      to: "users",
      area: "admin",
      section: "Administration",
      order: 10,
      icon: "Users",
      permission: "users.manage",
    },
  ] satisfies NavItem[],
};

function fakeRegistry(): Registry {
  return buildRegistry(
    {
      routes: {
        "/src/modules/a/routes.tsx": { routes: fakeA.routes },
        "/src/modules/b/routes.tsx": { routes: fakeB.routes },
      },
      nav: {
        "/src/modules/a/nav.ts": { navItems: fakeA.nav },
        "/src/modules/b/nav.ts": { navItems: fakeB.nav },
      },
      commands: {
        "/src/modules/a/commands.ts": {
          commands: [
            {
              id: "new-req",
              label: "New requisition",
              to: "requisitions",
              permission: "requisitions.view",
            },
          ],
        },
      },
    },
    { strict: true },
  );
}

const twoCompanies = () =>
  makeMe({
    companies: [
      makeCompany({ slug: "vdtc", permissions: ["requisitions.view", "jobs.view", "jobs.create"] }),
      makeCompany({ slug: "vite", permissions: ["jobs.view", "companies.manage"] }),
    ],
  });

beforeEach(() => {
  resetAuthStore("anonymous");
});

describe("registry", () => {
  it("picks up two fake modules, merged and ordered", () => {
    const reg = fakeRegistry();
    expect(reg.routes.map((r) => r.path)).toEqual([
      "requisitions",
      "jobs",
      "jobs/:id/build",
      "users",
      "/account",
      "settings/smtp",
    ]);
    expect(reg.nav.map((n) => n.id)).toEqual(["requisitions", "jobs", "smtp", "users"]);
    expect(reg.commands).toHaveLength(1);
  });

  it("fails loudly on a duplicate route path in strict mode", () => {
    expect(() =>
      buildRegistry(
        {
          routes: {
            "/a": { routes: [fakeA.routes[0] as ModuleRoute] },
            "/b": { routes: [fakeA.routes[0] as ModuleRoute] },
          },
          nav: {},
          commands: {},
        },
        { strict: true },
      ),
    ).toThrow(/Duplicate route company:requisitions/);
  });

  it("keeps the first and logs in non-strict mode", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const reg = buildRegistry(
      {
        routes: {
          "/a": { routes: [fakeA.routes[0] as ModuleRoute] },
          "/b": { routes: [fakeA.routes[0] as ModuleRoute] },
        },
        nav: {},
        commands: {},
      },
      { strict: false },
    );
    expect(reg.routes).toHaveLength(1);
    expect(spy).toHaveBeenCalled();
    spy.mockRestore();
  });
});

describe("navModel", () => {
  it("resolves relative and absolute targets", () => {
    expect(resolveTo("jobs", "company", "vdtc")).toBe("/c/vdtc/jobs");
    expect(resolveTo("/jobs", "company", "vdtc")).toBe("/c/vdtc/jobs");
    expect(resolveTo("users", "admin", null)).toBe("/admin/users");
    expect(resolveTo("/c/vite/jobs", "company", "vdtc")).toBe("/c/vite/jobs");
  });

  it("keeps the section when switching company, only if the new company allows it", () => {
    const reg = fakeRegistry();
    const args = { routes: reg.routes, newSlug: "vite" };
    expect(
      switchCompanyPath({
        ...args,
        pathname: "/c/vdtc/jobs/123/build",
        newCompanyPermissions: new Set(["jobs.view"]),
      }),
    ).toBe("/c/vite/jobs");
    expect(
      switchCompanyPath({
        ...args,
        pathname: "/c/vdtc/requisitions",
        newCompanyPermissions: new Set(["jobs.view"]),
      }),
    ).toBe("/c/vite/");
    expect(
      switchCompanyPath({
        ...args,
        pathname: "/c/vdtc/settings/smtp",
        newCompanyPermissions: new Set(["companies.manage"]),
      }),
    ).toBe("/c/vite/settings/smtp");
  });
});

describe("shell: routing and redirects", () => {
  beforeEach(() => {
    server.use(...sessionHandlers(makeMe()));
  });

  it("sends / to the default company and on to the first permitted menu item (AS-26)", async () => {
    const me = makeMe({ companies: [makeCompany({ slug: "vdtc", permissions: ["jobs.view"] })] });
    renderApp(fakeRegistry(), { route: "/", me });
    expect(await screen.findByRole("heading", { level: 1, name: "Jobs page" })).toBeInTheDocument();
  });

  it("shows the no-company message to a user with zero companies", async () => {
    renderApp(fakeRegistry(), { route: "/", me: makeMe({ companies: [], defaultCompany: null }) });
    expect(
      await screen.findByText("Your account has no company access yet. Contact the administrator."),
    ).toBeInTheDocument();
  });

  it("refuses an unassigned company instead of switching", async () => {
    renderApp(fakeRegistry(), { route: "/c/other/jobs", me: true });
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "You don't have access to this company",
      }),
    ).toBeInTheDocument();
  });

  it("shows a permission message when the key is missing", async () => {
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs/9/build", me: true });
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "You don't have permission to open this page",
      }),
    ).toBeInTheDocument();
  });

  it("renders 404 inside the layout for an unknown company page", async () => {
    renderApp(fakeRegistry(), { route: "/c/vdtc/nothing-here", me: true });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument();
  });

  it("keeps /admin for the technical admin", async () => {
    renderApp(fakeRegistry(), { route: "/admin/users", me: true });
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "You don't have permission to open this page",
      }),
    ).toBeInTheDocument();
  });

  it("renders the admin page for a technical admin and the staff page without a company", async () => {
    const me = makeMe();
    me.user.isTechnicalAdmin = true;
    const first = renderApp(fakeRegistry(), { route: "/admin/users", me });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Users page" }),
    ).toBeInTheDocument();
    first.unmount();
    renderApp(fakeRegistry(), { route: "/account", me: true });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Account page" }),
    ).toBeInTheDocument();
  });

  it("shows the user's roles in the account menu", async () => {
    const me = makeMe({
      companies: [
        makeCompany({ roles: ["panel_member", "recruiter"], permissions: ["jobs.view"] }),
      ],
    });
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /account menu/ }));
    const chips = within(await screen.findByRole("list", { name: "Your roles" }))
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    expect(chips).toEqual(["Panel member", "Recruiter"]);
  });

  it("shows a technical admin once, as /me reports the role", async () => {
    const me = makeMe({
      companies: [makeCompany({ roles: ["technical_admin"], permissions: ["jobs.view"] })],
    });
    me.user.isTechnicalAdmin = true;
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /account menu/ }));
    const chips = within(await screen.findByRole("list", { name: "Your roles" }))
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    expect(chips).toEqual(["Technical admin (full access)"]);
  });
  it("announces the page title, sets document.title and moves focus into the page", async () => {
    const { router } = renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await screen.findByRole("heading", { name: "Jobs page" });
    await act(async () => {
      await router.navigate("/c/vdtc/requisitions");
    });
    await screen.findByRole("heading", { name: "Requisitions page" });
    expect(document.title).toBe("Requisitions · HRMS");
    expect(screen.getAllByRole("status").some((el) => el.textContent === "Requisitions")).toBe(
      true,
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("heading", { name: "Requisitions page" }),
      ),
    );
  });
});

describe("shell: menu", () => {
  beforeEach(() => {
    server.use(...sessionHandlers(twoCompanies()));
  });

  it("hides menu items the user lacks the permission for", async () => {
    renderApp(fakeRegistry(), { route: "/c/vite/jobs", me: twoCompanies() });
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Jobs" })).toBeInTheDocument();
    // The setup group starts folded; opening it shows the permitted item.
    await userEvent.setup().click(within(nav).getByRole("button", { name: "Hiring setup" }));
    expect(within(nav).getByRole("link", { name: "SMTP settings" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Requisitions" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Users" })).not.toBeInTheDocument(); // admin item, not technical admin
  });

  it("folds the setup group, remembers the choice and opens it for the current page", async () => {
    window.localStorage.removeItem("nav:open:Hiring setup");
    const user = userEvent.setup();
    const first = renderApp(fakeRegistry(), { route: "/c/vite/jobs", me: twoCompanies() });
    let nav = await screen.findByRole("navigation", { name: "Primary" });
    const toggle = within(nav).getByRole("button", { name: "Hiring setup" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).queryByRole("link", { name: "SMTP settings" })).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(window.localStorage.getItem("nav:open:Hiring setup")).toBe("1");
    await user.click(toggle);
    expect(window.localStorage.getItem("nav:open:Hiring setup")).toBe("0");
    first.unmount();

    // On a screen inside the group, the group is open even though it was folded.
    renderApp(fakeRegistry(), { route: "/c/vite/settings/smtp", me: twoCompanies() });
    nav = await screen.findByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "SMTP settings" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("marks the current page", async () => {
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: twoCompanies() });
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Jobs" })).toHaveAttribute("aria-current", "page");
  });

  it("collapses to icons and back, keeping accessible names", async () => {
    const user = userEvent.setup();
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: twoCompanies() });
    await user.click(await screen.findByRole("button", { name: "Collapse menu" }));
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Jobs" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Expand menu" }));
    expect(screen.getByRole("button", { name: "Collapse menu" })).toBeInTheDocument();
  });

  it("lists only assigned companies in the switcher and keeps the section on switch", async () => {
    const user = userEvent.setup();
    const { router } = renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: twoCompanies() });
    await user.click(await screen.findByRole("button", { name: /Company: VDTC/ }));
    const items = screen.getAllByRole("menuitem");
    expect(items).toHaveLength(2);
    await user.click(screen.getByRole("menuitem", { name: /VITE/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/c/vite/jobs"));
  });

  it("hides the switcher when the user has one company", async () => {
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await screen.findByRole("heading", { name: "Jobs page" });
    expect(screen.queryByRole("button", { name: /Company:/ })).not.toBeInTheDocument();
  });
});

describe("shell: command palette", () => {
  beforeEach(() => {
    server.use(...sessionHandlers(twoCompanies()));
  });

  it("opens on Ctrl+K, filters, and navigates with the keyboard", async () => {
    const user = userEvent.setup();
    const { router } = renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: twoCompanies() });
    await screen.findByRole("heading", { name: "Jobs page" });
    await user.keyboard("{Control>}k{/Control}");
    const input = await screen.findByRole("combobox", { name: "Type a screen or command" });
    await waitFor(() => expect(input).toHaveFocus());
    expect(screen.getAllByRole("option").length).toBeGreaterThanOrEqual(3);
    await user.keyboard("requisi");
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
      "RequisitionsHiring",
      "New requisitionCommand",
    ]);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/c/vdtc/requisitions"));
    await waitFor(() =>
      expect(
        screen.queryByRole("combobox", { name: "Type a screen or command" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("closes on Escape", async () => {
    const user = userEvent.setup();
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: twoCompanies() });
    await screen.findByRole("heading", { name: "Jobs page" });
    await user.keyboard("{Control>}k{/Control}");
    await screen.findByRole("combobox", { name: "Type a screen or command" });
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(
        screen.queryByRole("combobox", { name: "Type a screen or command" }),
      ).not.toBeInTheDocument(),
    );
  });
});

describe("shell: global search", () => {
  it("debounces, lists results, and Enter opens the first", async () => {
    const user = userEvent.setup();
    const seen: string[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/search", ({ request }) => {
        seen.push(new URL(request.url).searchParams.get("search") ?? "");
        return HttpResponse.json({
          results: [
            {
              kind: "application",
              id: "a1",
              title: "Ravi Kumar",
              subtitle: "VDTC-AUD-2026-0001",
              to: "/c/vdtc/requisitions",
            },
            {
              kind: "job",
              id: "j1",
              title: "Audit Associate",
              subtitle: "Open",
              to: "/c/vdtc/jobs",
            },
          ],
        });
      }),
      ...sessionHandlers(makeMe()),
    );
    const { router } = renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await screen.findByRole("heading", { name: "Jobs page" });
    await user.keyboard("/"); // global shortcut focuses the box
    const box = screen.getByRole("combobox", { name: "Search applicants and jobs" });
    expect(box).toHaveFocus();
    await user.type(box, "rav");
    expect(await screen.findByRole("option", { name: /Ravi Kumar/ })).toBeInTheDocument();
    expect(seen).toEqual(["rav"]); // one request for the settled term, not one per keystroke
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/c/vdtc/requisitions"));
  });

  it("does not search for a single character", async () => {
    const user = userEvent.setup();
    server.use(...sessionHandlers(makeMe()));
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await user.type(
      await screen.findByRole("combobox", { name: "Search applicants and jobs" }),
      "r",
    );
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});

describe("shell: notification bell", () => {
  it("shows the unread count, lists items, marks one read and follows its link", async () => {
    const user = userEvent.setup();
    const marked: string[] = [];
    let unread = 2;
    server.use(
      http.get("*/api/v1/notifications/unread-count", () => HttpResponse.json({ count: unread })),
      http.get("*/api/v1/notifications", () =>
        HttpResponse.json({
          results: [
            {
              id: "n1",
              companySlug: "vite",
              type: "job.awaiting_review",
              title: "Job awaiting review",
              body: "Audit Associate",
              link: "/c/vdtc/jobs",
              createdAt: "2026-11-30T09:00:00Z",
              readAt: null,
            },
            {
              id: "n2",
              companySlug: "vdtc",
              type: "export.ready",
              title: "Export ready",
              body: "",
              link: "https://evil.example/x",
              createdAt: "2026-11-29T09:00:00Z",
              readAt: "2026-11-29T10:00:00Z",
            },
          ],
          nextCursor: null,
          prevCursor: null,
          count: 2,
        }),
      ),
      http.post("*/api/v1/notifications/:id/read", ({ params }) => {
        marked.push(String(params.id));
        unread = 1;
        return new HttpResponse(null, { status: 204 });
      }),
      ...sessionHandlers(twoCompanies()),
    );
    const { router } = renderApp(fakeRegistry(), { route: "/c/vite/jobs", me: twoCompanies() });
    const bell = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    await user.click(bell);
    expect(await screen.findByText("Job awaiting review")).toBeInTheDocument();
    expect(screen.getByText("30-11-2026 02:30 PM")).toBeInTheDocument(); // IST, formatted
    expect(
      within(screen.getByRole("dialog", { name: "Notifications" })).getByText("VITE"),
    ).toBeInTheDocument(); // company badge (user has two companies)
    await user.click(screen.getByRole("button", { name: /Job awaiting review/ }));
    await waitFor(() => expect(marked).toEqual(["n1"]));
    await waitFor(() => expect(router.state.location.pathname).toBe("/c/vdtc/jobs"));
  });

  it("marks all as read", async () => {
    const user = userEvent.setup();
    let called = 0;
    server.use(
      http.get("*/api/v1/notifications/unread-count", () => HttpResponse.json({ count: 3 })),
      http.post("*/api/v1/notifications/read-all", () => {
        called += 1;
        return new HttpResponse(null, { status: 204 });
      }),
      ...sessionHandlers(makeMe()),
    );
    renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await user.click(await screen.findByRole("button", { name: "Notifications, 3 unread" }));
    fireEvent.click(await screen.findByRole("button", { name: "Mark all as read" }));
    await waitFor(() => expect(called).toBe(1));
  });
});

describe("shell: user menu", () => {
  it("opens the account page and signs out", async () => {
    const user = userEvent.setup();
    server.use(...sessionHandlers(makeMe()));
    const { router } = renderApp(fakeRegistry(), { route: "/c/vdtc/jobs", me: true });
    await user.click(await screen.findByRole("button", { name: /Asha Verma/ }));
    expect(screen.getByText("asha@vdtc.co.in")).toBeInTheDocument();
    await user.click(screen.getByRole("menuitem", { name: "My account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account"));
    await user.click(screen.getByRole("button", { name: /Asha Verma/ }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    await waitFor(() => expect(useAuthStore.getState().status).toBe("anonymous"));
  });
});

describe("App", () => {
  it("leaves the boot screen once the session check answers", async () => {
    resetBootstrapForTests();
    resetAuthStore("booting");
    server.use(http.post("*/api/v1/auth/refresh", () => problem(401, "REFRESH_INVALID")));
    window.history.pushState({}, "", "/");
    const { render } = await import("@testing-library/react");
    render(<App />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
  });
});

describe("menu helpers (v1.7)", () => {
  it("knows which menu item holds a page", () => {
    expect(isUnderItem("/c/vdtc/jobs/12/build", "/c/vdtc/jobs")).toBe(true);
    expect(
      isUnderItem("/c/vdtc/settings/masters/skills", "/c/vdtc/settings/masters/departments"),
    ).toBe(true);
    expect(isUnderItem("/c/vdtc/settings/smtp", "/c/vdtc/settings/senders")).toBe(false);
    expect(isUnderItem("/c/vite/jobs", "/c/vdtc/jobs")).toBe(false);
    expect(isUnderItem("/admin/users", "/admin/users")).toBe(true);
    expect(isUnderItem("/admin/events", "/admin/users")).toBe(false);
  });

  it("finds screens by every word of the query, in the label or the group", () => {
    const item: NavItem = {
      id: "x",
      label: "Sent messages",
      to: "settings/send-log",
      area: "company",
      section: "Company and messages",
      order: 1,
      icon: "ScrollText",
    };
    expect(matchesQuery(item, "sent")).toBe(true);
    expect(matchesQuery(item, "SENT mess")).toBe(true);
    expect(matchesQuery(item, "company sent")).toBe(true);
    expect(matchesQuery(item, "jobs")).toBe(false);
  });
});

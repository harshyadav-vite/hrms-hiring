import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { getQueryClient } from "@/app/queryClient";
import { registry } from "@/app/registry";
import { useAuthStore } from "@/shared/auth/authStore";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";

// The "Welcome to <company>" landing shows only when no menu item is open to the user. Modules keep
// adding menu items (jobs.view opens Jobs), so these tests use a user who holds no screen keys.
const meWithoutScreens = () => makeMe({ companies: [makeCompany({ permissions: [] })] });

const GOOD = "correct horse battery";

// Deterministic under load: compile every lazily imported page once, up front, so no test waits on a
// cold dynamic import; the longer per-file timeout is only a backstop.
vi.setConfig({ testTimeout: 15_000, hookTimeout: 60_000 });
beforeAll(async () => {
  await Promise.all([
    import("./pages/LoginPage"),
    import("./pages/ChangePasswordPage"),
    import("./pages/ForgotPasswordPage"),
    import("./pages/ResetPasswordPage"),
    import("@/modules/account/pages/AccountPage"),
  ]);
});

async function signIn(
  user: ReturnType<typeof userEvent.setup>,
  email = "asha@vdtc.co.in",
  password = GOOD,
) {
  await user.type(await screen.findByLabelText(/^Email/, undefined, { timeout: 5000 }), email);
  await user.type(screen.getByLabelText(/^Password/), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("login page", () => {
  it.each([
    ["INVALID_CREDENTIALS", 400, "The email or password is incorrect."],
    ["LOGIN_LOCKED", 429, "Too many failed attempts. Try again in 15 minutes."],
    [
      "NO_COMPANY_ACCESS",
      403,
      "Your account has no company access yet. Contact the administrator.",
    ],
  ])("shows the server's message for %s", async (code, status, detail) => {
    const user = userEvent.setup();
    server.use(http.post("*/api/v1/auth/login", () => problem(status, code, detail)));
    renderApp(registry, { route: "/login" });
    await signIn(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
    expect(useAuthStore.getState().status).toBe("anonymous");
  });

  it("uses the plan wording for NO_COMPANY_ACCESS even if the server sent other text", async () => {
    const user = userEvent.setup();
    server.use(http.post("*/api/v1/auth/login", () => problem(403, "NO_COMPANY_ACCESS", "nope")));
    renderApp(registry, { route: "/login" });
    await signIn(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your account has no company access yet. Contact the administrator.",
    );
  });

  it("validates before calling the server", async () => {
    const user = userEvent.setup();
    let calls = 0;
    server.use(
      http.post("*/api/v1/auth/login", () => ((calls += 1), problem(400, "INVALID_CREDENTIALS"))),
    );
    renderApp(registry, { route: "/login" });
    await user.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Email/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/^Email/)).toHaveFocus();
    expect(calls).toBe(0);
  });

  it("signs in and lands in the default company", async () => {
    const user = userEvent.setup();
    const me = meWithoutScreens();
    server.use(
      http.post("*/api/v1/auth/login", () =>
        HttpResponse.json({
          accessToken: "tok",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: false,
        }),
      ),
      http.get("*/api/v1/me", () => HttpResponse.json(me)),
    );
    renderApp(registry, { route: "/login" });
    await signIn(user);
    expect(
      await screen.findByRole("heading", { level: 1, name: /Welcome to V\. D\. Tiwari/ }),
    ).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBe("tok");
  });

  it("does not keep the typed password in the mutation cache after signing in", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/auth/login", () =>
        HttpResponse.json({
          accessToken: "tok",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: false,
        }),
      ),
      http.get("*/api/v1/me", () => HttpResponse.json(meWithoutScreens())),
    );
    renderApp(registry, { route: "/login" });
    await signIn(user);
    await screen.findByRole("heading", { level: 1, name: /Welcome to/ });
    const cached = getQueryClient().getMutationCache().getAll();
    expect(JSON.stringify(cached.map((m) => m.state.variables ?? null))).not.toContain(GOOD);
  });

  it("goes back to the page the user was heading for, only if it is a same-site path", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/auth/login", () =>
        HttpResponse.json({
          accessToken: "tok",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: false,
        }),
      ),
      http.get("*/api/v1/me", () => HttpResponse.json(makeMe())),
    );
    const { router } = renderApp(registry, { route: "/login?next=%2Faccount" });
    await signIn(user);
    await waitFor(() => expect(router.state.location.pathname).toBe("/account"));
  });

  it("explains why the last session ended", async () => {
    renderApp(registry, { route: "/login" });
    useAuthStore.setState({ logoutReason: "SESSION_IDLE" });
    expect(await screen.findByText(/inactive/)).toBeInTheDocument();
  });
});

describe("forced password change on first login (C08)", () => {
  it("redirects to /change-password, then on to the app once changed", async () => {
    const user = userEvent.setup();
    let changed = false;
    const me = () => {
      const m = meWithoutScreens();
      m.user.mustChangePassword = !changed;
      return m;
    };
    let body: unknown = null;
    server.use(
      http.post("*/api/v1/auth/login", () =>
        HttpResponse.json({
          accessToken: "tok",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: true,
        }),
      ),
      http.get("*/api/v1/me", () => HttpResponse.json(me())),
      http.post("*/api/v1/auth/password/change", async ({ request }) => {
        body = await request.json();
        changed = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/v1/auth/refresh", () =>
        HttpResponse.json({
          accessToken: "tok2",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: false,
        }),
      ),
    );
    renderApp(registry, { route: "/login" });
    await signIn(user);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Set a new password" }),
    ).toBeInTheDocument();

    await user.type(screen.getByLabelText(/^Current password/), GOOD);
    await user.type(screen.getByLabelText(/^New password/), "a much longer password");
    await user.type(screen.getByLabelText(/^Confirm new password/), "a much longer password");
    await user.click(screen.getByRole("button", { name: "Change password" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: /Welcome to/ }),
    ).toBeInTheDocument();
    expect(body).toEqual({ currentPassword: GOOD, newPassword: "a much longer password" });
    expect(useAuthStore.getState().me?.user.mustChangePassword).toBe(false);
  });

  it("enforces 12 characters and matching entries, showing the rules", async () => {
    const user = userEvent.setup();
    const me = makeMe();
    me.user.mustChangePassword = true;
    server.use(http.get("*/api/v1/me", () => HttpResponse.json(me)));
    renderApp(registry, { route: "/change-password", me });
    await user.type(await screen.findByLabelText(/^Current password/), GOOD);
    await user.type(screen.getByLabelText(/^New password/), "short");
    await user.type(screen.getByLabelText(/^Confirm new password/), "different");
    const rules = screen.getByRole("list", { name: "Password rules" });
    expect(rules).toHaveTextContent("At least 12 characters (not met)");
    expect(rules).toHaveTextContent("Both entries match (not met)");
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Use at least 12 characters")).toBeInTheDocument();
    expect(screen.getByText("The two entries do not match")).toBeInTheDocument();
  });

  it("puts PASSWORD_WRONG on the current-password field", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/auth/password/change", () =>
        problem(400, "PASSWORD_WRONG", "That is not your current password."),
      ),
    );
    renderApp(registry, { route: "/change-password", me: true });
    await user.type(await screen.findByLabelText(/^Current password/), "wrong");
    await user.type(screen.getByLabelText(/^New password/), "a much longer password");
    await user.type(screen.getByLabelText(/^Confirm new password/), "a much longer password");
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("That is not your current password.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Current password/)).toHaveAttribute("aria-invalid", "true");
  });

  it("sends an anonymous visitor to the login page", async () => {
    const { router } = renderApp(registry, { route: "/change-password" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });
});

describe("forgot password", () => {
  it("always says the same thing", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post("*/api/v1/auth/password/forgot", async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderApp(registry, { route: "/forgot-password" });
    await user.type(await screen.findByLabelText(/^Email/), "nobody@example.com");
    await user.click(screen.getByRole("button", { name: "Send link" }));
    expect(await screen.findByText("If the email exists, we've sent a link")).toBeInTheDocument();
    expect(body).toEqual({ email: "nobody@example.com" });
  });

  it("shows the rate-limit message from the server", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/auth/password/forgot", () =>
        problem(429, "RATE_LIMITED", "Too many requests. Try again in 10 minutes."),
      ),
    );
    renderApp(registry, { route: "/forgot-password" });
    await user.type(await screen.findByLabelText(/^Email/), "a@b.co");
    await user.click(screen.getByRole("button", { name: "Send link" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 10 minutes");
  });
});

describe("reset password", () => {
  it("sets the new password using the token from the link", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post("*/api/v1/auth/password/reset", async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderApp(registry, { route: "/reset-password/tok-123" });
    await user.type(await screen.findByLabelText(/^New password/), "a much longer password");
    await user.type(screen.getByLabelText(/^Confirm new password/), "a much longer password");
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Password updated" }),
    ).toBeInTheDocument();
    expect(body).toEqual({ token: "tok-123", newPassword: "a much longer password" });
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute("href", "/login");
  });

  it("removes the token from the address bar once read, and still uses it", async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post("*/api/v1/auth/password/reset", async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    window.history.pushState({}, "", "/reset-password/secret-token-1");
    renderApp(registry, { route: "/reset-password/secret-token-1" });
    await user.type(await screen.findByLabelText(/^New password/), "a much longer password");
    expect(window.location.pathname).toBe("/reset-password");
    await user.type(screen.getByLabelText(/^Confirm new password/), "a much longer password");
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    await screen.findByRole("heading", { level: 1, name: "Password updated" });
    expect(body).toEqual({ token: "secret-token-1", newPassword: "a much longer password" });
  });

  it("explains an invalid or expired link", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/v1/auth/password/reset", () => problem(400, "RESET_TOKEN_INVALID")),
    );
    renderApp(registry, { route: "/reset-password/old" });
    await user.type(await screen.findByLabelText(/^New password/), "a much longer password");
    await user.type(screen.getByLabelText(/^Confirm new password/), "a much longer password");
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid or has expired");
    expect(screen.getByRole("link", { name: "Send me a new link" })).toHaveAttribute(
      "href",
      "/forgot-password",
    );
  });
});

describe("account page", () => {
  const prefs = () => ({
    preferences: [
      {
        type: "requisition.awaiting_approval",
        label: "A requisition is waiting for my approval",
        email: true,
      },
      { type: "offer.accepted", label: "A candidate accepted an offer", email: false },
    ],
  });

  it("saves a toggled preference with an idempotency key", async () => {
    const user = userEvent.setup();
    let put: { key: string | null; body: unknown } | null = null;
    let stored = prefs();
    server.use(
      http.get("*/api/v1/notifications/preferences", () => HttpResponse.json(stored)),
      http.put("*/api/v1/notifications/preferences", async ({ request }) => {
        const body = (await request.json()) as {
          preferences: Array<{ type: string; email: boolean }>;
        };
        put = { key: request.headers.get("Idempotency-Key"), body };
        stored = {
          preferences: stored.preferences.map((p) => ({
            ...p,
            email: body.preferences.find((b) => b.type === p.type)?.email ?? p.email,
          })),
        };
        return new HttpResponse(null, { status: 204 });
      }),
      ...sessionHandlers(makeMe()),
    );
    renderApp(registry, { route: "/account", me: true });
    const toggle = await screen.findByRole("switch", { name: "A candidate accepted an offer" });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);
    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({
      key: expect.stringMatching(/^[0-9a-f-]{36}$/),
      body: {
        preferences: [
          { type: "requisition.awaiting_approval", email: true },
          { type: "offer.accepted", email: true },
        ],
      },
    });
    expect(toggle).toBeChecked();
  });

  it("rolls the toggle back when saving fails", async () => {
    const user = userEvent.setup();
    server.use(
      http.get("*/api/v1/notifications/preferences", () => HttpResponse.json(prefs())),
      http.put("*/api/v1/notifications/preferences", () =>
        problem(500, "INTERNAL_ERROR", "Server error"),
      ),
    );
    renderApp(registry, { route: "/account", me: true });
    const toggle = await screen.findByRole("switch", { name: "A candidate accepted an offer" });
    await user.click(toggle);
    await waitFor(() => expect(toggle).not.toBeChecked());
  });

  it("shows who you are and has a change-password section", async () => {
    server.use(http.get("*/api/v1/notifications/preferences", () => HttpResponse.json(prefs())));
    renderApp(registry, { route: "/account", me: true });
    expect(
      await screen.findByRole("heading", { level: 1, name: "My account" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/asha@vdtc.co.in/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Change password" })).toBeInTheDocument();
    const roles = screen.getByRole("list", { name: "Your roles" });
    expect(roles).toHaveTextContent("HR admin");
    expect(roles).not.toHaveTextContent("Technical admin");
  });
});

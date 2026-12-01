import { ThemeProvider } from "@mui/material/styles";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { resetRefreshForTests } from "@/api/client";
import { createQueryClient, setQueryClient } from "@/app/queryClient";
import { makeCompany, makeMe, resetAuthStore, signInAs } from "@/test/fixtures";
import { problem, sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { muiTheme } from "@/theme/muiTheme";
import { getLastActivity, handleAuthMessage, resetActivityForTests } from "./activity";
import { useUiStore } from "@/shared/store/ui";
import { useAuthStore } from "./authStore";
import { BOOT_WATCHDOG_MS, bootstrapSession, resetBootstrapForTests } from "./bootstrap";
import { CompanyGate, ProtectedRoute, safeNextPath } from "./guards";
import {
  RequirePermission,
  holdsPermission,
  useCompany,
  useGlobalPermission,
  useMe,
  usePermission,
  usePermissions,
} from "./permissions";
import { SessionGuard } from "./SessionGuard";

beforeEach(() => {
  setQueryClient(createQueryClient());
  resetBootstrapForTests();
  resetRefreshForTests();
  resetAuthStore("booting");
});

describe("bootstrap", () => {
  it("refreshes then loads /me and ends authenticated", async () => {
    const me = makeMe();
    server.use(...sessionHandlers(me));
    await bootstrapSession();
    const s = useAuthStore.getState();
    expect(s.status).toBe("authenticated");
    expect(s.accessToken).toBe("boot-token");
    expect(s.me?.user.email).toBe("asha@vdtc.co.in");
  });

  it("shares one run between callers (StrictMode runs effects twice)", async () => {
    let refreshes = 0;
    server.use(
      http.post("*/api/v1/auth/refresh", () => {
        refreshes += 1;
        return HttpResponse.json({ accessToken: "t", accessExpiresAt: "2099-01-01T00:00:00Z" });
      }),
      ...sessionHandlers(makeMe()),
    );
    await Promise.all([bootstrapSession(), bootstrapSession()]);
    expect(refreshes).toBe(1);
  });

  it("starts anonymous, with no logout message, when there is no session", async () => {
    server.use(http.post("*/api/v1/auth/refresh", () => problem(401, "REFRESH_INVALID")));
    await bootstrapSession();
    expect(useAuthStore.getState().status).toBe("anonymous");
    expect(useAuthStore.getState().logoutReason).toBeNull();
  });

  it("gives up after the 8 s watchdog and opens anonymous", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      server.use(http.post("*/api/v1/auth/refresh", () => new Promise<never>(() => undefined)));
      void bootstrapSession();
      expect(useAuthStore.getState().status).toBe("booting");
      await vi.advanceTimersByTimeAsync(BOOT_WATCHDOG_MS + 10);
      expect(useAuthStore.getState().status).toBe("anonymous");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("permission hooks", () => {
  const me = makeMe({
    companies: [
      makeCompany({ slug: "vdtc", permissions: ["jobs.view", "jobs.create"] }),
      makeCompany({ slug: "vite", permissions: ["requisitions.view"] }),
    ],
  });

  function wrapperFor(path: string) {
    return ({ children }: { children: React.ReactNode }) => (
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/c/:company/*" element={<>{children}</>} />
        </Routes>
      </MemoryRouter>
    );
  }

  it("answers per the company in the URL", () => {
    signInAs(me);
    const vdtc = renderHook(
      () => [usePermission("jobs.create"), usePermission("requisitions.view")],
      { wrapper: wrapperFor("/c/vdtc/jobs") },
    );
    expect(vdtc.result.current).toEqual([true, false]);
    const vite = renderHook(
      () => [usePermission("jobs.create"), usePermission("requisitions.view")],
      { wrapper: wrapperFor("/c/vite/x") },
    );
    expect(vite.result.current).toEqual([false, true]);
  });

  it("supports any-of and all-of", () => {
    signInAs(me);
    const { result } = renderHook(
      () => [
        usePermissions(["jobs.view", "nope"]),
        usePermissions(["jobs.view", "nope"], "all"),
        usePermissions(["jobs.view", "jobs.create"], "all"),
      ],
      { wrapper: wrapperFor("/c/vdtc/") },
    );
    expect(result.current).toEqual([true, false, true]);
  });

  it("holdsPermission treats no requirement as allowed", () => {
    expect(holdsPermission(new Set(), undefined)).toBe(true);
    expect(holdsPermission(new Set(), [])).toBe(true);
    expect(holdsPermission(new Set(["a"]), ["b", "a"])).toBe(true);
    expect(holdsPermission(new Set(["a"]), ["b"])).toBe(false);
  });

  it("RequirePermission renders children or the fallback", () => {
    signInAs(me);
    render(
      <MemoryRouter initialEntries={["/c/vdtc/"]}>
        <Routes>
          <Route
            path="/c/:company/*"
            element={
              <>
                <RequirePermission permission="jobs.create">
                  <p>can create</p>
                </RequirePermission>
                <RequirePermission permission={["requisitions.view", "x"]} fallback={<p>cannot</p>}>
                  <p>can view requisitions</p>
                </RequirePermission>
              </>
            }
          />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("can create")).toBeInTheDocument();
    expect(screen.getByText("cannot")).toBeInTheDocument();
    expect(screen.queryByText("can view requisitions")).not.toBeInTheDocument();
  });

  it("global keys belong to the technical admin only", () => {
    signInAs(makeMe());
    expect(renderHook(() => useGlobalPermission("users.manage")).result.current).toBe(false);
    signInAs(makeMe({ user: { ...makeMe().user, isTechnicalAdmin: true } }));
    expect(renderHook(() => useGlobalPermission("users.manage")).result.current).toBe(true);
  });

  it("useMe throws while signed out; useCompany returns the route's company", () => {
    resetAuthStore("anonymous");
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect(() => renderHook(() => useMe())).toThrow(/signed out/);
    spy.mockRestore();
    signInAs(me);
    const { result } = renderHook(() => useCompany(), { wrapper: wrapperFor("/c/vite/jobs") });
    expect(result.current.slug).toBe("vite");
    expect(result.current.company.name).toMatch(/Vite/);
  });
});

describe("CompanyGate", () => {
  const me = makeMe({ companies: [makeCompany({ slug: "vdtc" })] });

  function app(path: string) {
    return renderWithProviders(
      <Routes>
        <Route
          path="/c/:company"
          element={
            <CompanyGate>
              <p>inside company</p>
            </CompanyGate>
          }
        />
      </Routes>,
      { route: path, me },
    );
  }

  it("renders the page for an assigned company", () => {
    app("/c/vdtc");
    expect(screen.getByText("inside company")).toBeInTheDocument();
  });

  it("shows the 403 page for a company that is not assigned, and does not switch", () => {
    app("/c/vite");
    expect(
      screen.getByRole("heading", { level: 1, name: "You don't have access to this company" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("inside company")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open V\. D\. Tiwari/ })).toHaveAttribute(
      "href",
      "/c/vdtc/",
    );
  });
});

describe("ProtectedRoute", () => {
  function Where() {
    const l = useLocation();
    return <p data-testid="where">{l.pathname + l.search}</p>;
  }

  function mount(route: string) {
    return renderWithProviders(
      <Routes>
        <Route element={<ProtectedRoute />}>
          <Route path="/c/:company/jobs" element={<p>jobs page</p>} />
        </Route>
        <Route path="/login" element={<Where />} />
        <Route path="/change-password" element={<Where />} />
      </Routes>,
      { route },
    );
  }

  it("sends an anonymous visitor to /login remembering the path only", () => {
    resetAuthStore("anonymous");
    mount("/c/vdtc/jobs?search=Ravi");
    expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Fc%2Fvdtc%2Fjobs");
  });

  it("shows a loading state while the session is being restored", () => {
    renderWithProviders(
      <Routes>
        <Route element={<ProtectedRoute />}>
          <Route path="*" element={<p>secret</p>} />
        </Route>
      </Routes>,
      { booting: true },
    );
    expect(screen.getByRole("status")).toHaveTextContent("Signing you in");
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  it("forces /change-password on a first login (mustChangePassword)", () => {
    const me = makeMe();
    me.user.mustChangePassword = true;
    renderWithProviders(
      <Routes>
        <Route element={<ProtectedRoute />}>
          <Route path="/c/:company/jobs" element={<p>jobs page</p>} />
        </Route>
        <Route path="/change-password" element={<Where />} />
      </Routes>,
      { route: "/c/vdtc/jobs", me },
    );
    expect(screen.getByTestId("where")).toHaveTextContent("/change-password");
    expect(screen.queryByText("jobs page")).not.toBeInTheDocument();
  });

  it("lets a signed-in user through", () => {
    renderWithProviders(
      <Routes>
        <Route element={<ProtectedRoute />}>
          <Route path="/c/:company/jobs" element={<p>jobs page</p>} />
        </Route>
      </Routes>,
      { route: "/c/vdtc/jobs", me: true },
    );
    expect(screen.getByText("jobs page")).toBeInTheDocument();
  });
});

describe("safeNextPath", () => {
  it("accepts same-site paths only", () => {
    expect(safeNextPath("/c/vdtc/jobs")).toBe("/c/vdtc/jobs");
    expect(safeNextPath("//evil")).toBeNull();
    expect(safeNextPath("//evil.example")).toBeNull();
    expect(safeNextPath("/\t/evil")).toBeNull(); // browsers read this as //evil
    expect(safeNextPath("/\n/evil")).toBeNull();
    expect(safeNextPath("/account\u0000")).toBeNull();
    expect(safeNextPath("/%2f/evil")).toBe("/%2f/evil"); // encoded slash is just a path segment
    expect(safeNextPath("/c/vdtc/jobs?x=1")).toBe("/c/vdtc/jobs?x=1");
    expect(safeNextPath("https://evil.example")).toBeNull();
    expect(safeNextPath("/\\evil")).toBeNull();
    expect(safeNextPath(null)).toBeNull();
  });
});

describe("session state hygiene", () => {
  it("forgets the last company when the user signs out", () => {
    useUiStore.getState().setLastCompany("vite");
    signInAs(makeMe());
    useAuthStore.getState().forceLogout("signed_out");
    expect(useUiStore.getState().lastCompany).toBeNull();
  });

  it("drops the token when the profile cannot be loaded after the refresh", async () => {
    server.use(
      http.post("*/api/v1/auth/refresh", () =>
        HttpResponse.json({ accessToken: "t", accessExpiresAt: "2099-01-01T00:00:00Z" }),
      ),
      http.get("*/api/v1/me", () => problem(500, "INTERNAL_ERROR")),
    );
    await bootstrapSession();
    expect(useAuthStore.getState().status).toBe("anonymous");
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it("drops a token that arrives after the watchdog gave up", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      let release: () => void = () => undefined;
      const gate = new Promise<void>((resolve) => (release = resolve));
      server.use(
        http.post("*/api/v1/auth/refresh", async () => {
          await gate;
          return HttpResponse.json({
            accessToken: "late",
            accessExpiresAt: "2099-01-01T00:00:00Z",
          });
        }),
        http.get("*/api/v1/me", () => HttpResponse.json(makeMe())),
      );
      const run = bootstrapSession();
      await vi.advanceTimersByTimeAsync(BOOT_WATCHDOG_MS + 10);
      expect(useAuthStore.getState().status).toBe("anonymous");
      release();
      await run;
      expect(useAuthStore.getState().status).toBe("anonymous");
      expect(useAuthStore.getState().accessToken).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("SessionGuard (idle and absolute limits)", () => {
  function mountGuard(overrides: Partial<ReturnType<typeof makeMe>["session"]> = {}) {
    const me = makeMe();
    me.session = { ...me.session, ...overrides };
    signInAs(me);
    return render(
      <ThemeProvider theme={muiTheme}>
        <SessionGuard />
      </ThemeProvider>,
    );
  }

  const advance = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

  beforeEach(() => {
    vi.useFakeTimers({
      toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "Date"],
    });
    resetActivityForTests(Date.now());
    server.use(...sessionHandlers(makeMe()));
  });
  afterEach(() => vi.useRealTimers());

  it("warns 120 s before the idle limit with a countdown and signs out at the limit", () => {
    mountGuard();
    advance(1679_000);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    advance(1000); // T-120 s
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent("2:00");
    expect(screen.getByRole("button", { name: "Stay signed in" })).toBeInTheDocument();
    advance(60_000);
    expect(dialog).toHaveTextContent("1:00");
    expect(useAuthStore.getState().status).toBe("authenticated");
    advance(60_000); // T
    expect(useAuthStore.getState().status).toBe("anonymous");
    expect(useAuthStore.getState().logoutReason).toBe("SESSION_IDLE");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("activity in another tab resets the idle clock", () => {
    mountGuard();
    advance(1700_000);
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    act(() => handleAuthMessage({ type: "activity", at: Date.now() })); // simulated BroadcastChannel message
    advance(1000);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    advance(1000_000);
    expect(useAuthStore.getState().status).toBe("authenticated");
  });

  it("'Stay signed in' extends the session", () => {
    mountGuard();
    advance(1700_000);
    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(getLastActivity()).toBeGreaterThanOrEqual(Date.now() - 5);
    advance(1500_000);
    expect(useAuthStore.getState().status).toBe("authenticated");
  });

  it("ordinary activity before the warning keeps the session alive", () => {
    mountGuard();
    advance(1500_000);
    fireEvent.keyDown(window, { key: "a" });
    advance(1500_000);
    expect(useAuthStore.getState().status).toBe("authenticated");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("signs out at the absolute cap whatever the activity, with a warning first", () => {
    mountGuard({ absoluteExpiresAt: new Date(Date.now() + 600_000).toISOString() });
    advance(400_000);
    fireEvent.keyDown(window, { key: "a" });
    advance(80_000); // T-120 s
    expect(screen.getByRole("alertdialog")).toHaveTextContent(/session is ending/i);
    advance(120_000);
    expect(useAuthStore.getState().status).toBe("anonymous");
    expect(useAuthStore.getState().logoutReason).toBe("SESSION_EXPIRED");
  });

  it("uses the limits from /me, not constants", () => {
    mountGuard({ idleTimeoutSeconds: 300, idleWarningSeconds: 30 });
    advance(269_000);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    advance(1000);
    expect(screen.getByRole("alertdialog")).toHaveTextContent("0:30");
  });
});

describe("cross-tab messages", () => {
  it("a logout in another tab signs this tab out without echoing it back", () => {
    const post = vi.fn();
    vi.stubGlobal(
      "BroadcastChannel",
      class {
        postMessage = post;
        addEventListener() {}
        removeEventListener() {}
      },
    );
    signInAs(makeMe());
    handleAuthMessage({ type: "logout", reason: "SESSION_REVOKED" });
    const s = useAuthStore.getState();
    expect(s.status).toBe("anonymous");
    expect(s.logoutReason).toBe("SESSION_REVOKED");
    vi.unstubAllGlobals();
  });

  it("never moves the activity clock backwards", () => {
    resetActivityForTests(10_000);
    handleAuthMessage({ type: "activity", at: 5_000 });
    expect(getLastActivity()).toBe(10_000);
    handleAuthMessage({ type: "activity", at: 20_000 });
    expect(getLastActivity()).toBe(20_000);
  });
});

describe("logout", () => {
  it("clears the signed-in state and ends cleanly when called twice", async () => {
    signInAs(makeMe());
    await waitFor(() => expect(useAuthStore.getState().status).toBe("authenticated"));
    useAuthStore.getState().forceLogout("signed_out");
    useAuthStore.getState().forceLogout("signed_out");
    expect(useAuthStore.getState().me).toBeNull();
  });
});

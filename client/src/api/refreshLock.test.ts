import { http, HttpResponse } from "msw";
import { useAuthStore } from "@/shared/auth/authStore";
import { server } from "@/test/msw";
import { refreshSession, resetRefreshForTests } from "./client";
import { EPOCH_KEY, LEASE_KEY, REFRESH_LOCK_NAME, withRefreshLock } from "./refreshLock";

const pair = { accessToken: "fresh", accessExpiresAt: "2099-01-01T00:00:00Z" };

function stubLocks(request: unknown) {
  Object.defineProperty(navigator, "locks", { value: request ? { request } : undefined, configurable: true });
}

afterEach(() => {
  stubLocks(undefined);
  window.localStorage.clear();
  resetRefreshForTests();
});

describe("refreshSession is single flight", () => {
  it("two simultaneous calls make one network request", async () => {
    let calls = 0;
    server.use(
      http.post("*/api/v1/auth/refresh", () => {
        calls += 1;
        return HttpResponse.json(pair);
      }),
    );
    await Promise.all([refreshSession({ silent: true }), refreshSession({ silent: true })]);
    expect(calls).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe("fresh");
  });

  it("goes through the cross-tab lock exactly once, named hrms-refresh", async () => {
    const request = vi.fn(async (_name: string, _opts: unknown, cb: () => Promise<unknown>) => cb());
    stubLocks(request);
    server.use(http.post("*/api/v1/auth/refresh", () => HttpResponse.json(pair)));
    await Promise.all([refreshSession(), refreshSession(), refreshSession()]);
    expect(request).toHaveBeenCalledTimes(1);
    expect(request.mock.calls[0]?.[0]).toBe(REFRESH_LOCK_NAME);
  });
});

describe("a tab that waited for the lock while another tab refreshed", () => {
  type Cb = () => Promise<unknown>;
  // The lock is granted only after "another tab" finished: it bumps the shared epoch first.
  const otherTabRefreshesFirst = async (_n: string, _o: unknown, cb: Cb) => {
    window.localStorage.setItem(EPOCH_KEY, "other-tab-just-refreshed");
    return cb();
  };
  const liveToken = () =>
    useAuthStore.setState({ accessToken: "mine", accessExpiresAt: "2099-01-01T00:00:00Z" });
  let calls = 0;
  beforeEach(() => {
    calls = 0;
    server.use(
      http.post("*/api/v1/auth/refresh", () => {
        calls += 1;
        return HttpResponse.json(pair);
      }),
    );
  });

  it("skips its own rotation when it still holds a live token", async () => {
    stubLocks(otherTabRefreshesFirst);
    liveToken();
    await refreshSession();
    expect(calls).toBe(0);
    expect(useAuthStore.getState().accessToken).toBe("mine");
  });

  it("refreshes anyway when the caller's token was rejected", async () => {
    stubLocks(otherTabRefreshesFirst);
    liveToken();
    await refreshSession({ tokenRejected: true });
    expect(calls).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe("fresh");
  });

  it("refreshes when it has no usable token (the token lives in this tab's memory only)", async () => {
    stubLocks(otherTabRefreshesFirst);
    useAuthStore.setState({ accessToken: null, accessExpiresAt: null });
    await refreshSession({ silent: true });
    expect(calls).toBe(1);
  });

  it("refreshes when no other tab did, and tells the others afterwards (no secret stored)", async () => {
    stubLocks(async (_n: string, _o: unknown, cb: Cb) => cb());
    window.localStorage.removeItem(EPOCH_KEY);
    liveToken();
    await refreshSession();
    expect(calls).toBe(1);
    const epoch = window.localStorage.getItem(EPOCH_KEY) ?? "";
    expect(epoch).not.toBe("");
    expect(epoch).not.toContain("fresh");
  });
});

describe("withRefreshLock", () => {
  it("runs the task inside navigator.locks and returns its value", async () => {
    let inside = false;
    stubLocks(async (_n: string, _o: unknown, cb: () => Promise<unknown>) => {
      inside = true;
      try {
        return await cb();
      } finally {
        inside = false;
      }
    });
    let sawLock = false;
    const value = await withRefreshLock(async () => {
      sawLock = inside;
      return 42;
    });
    expect(value).toBe(42);
    expect(sawLock).toBe(true);
  });

  it("propagates an error thrown by the task (not retried without the lock)", async () => {
    stubLocks(async (_n: string, _o: unknown, cb: () => Promise<unknown>) => cb());
    const task = vi.fn(async () => {
      throw new Error("boom");
    });
    await expect(withRefreshLock(task)).rejects.toThrow("boom");
    expect(task).toHaveBeenCalledTimes(1);
  });

  it("without navigator.locks, serialises through a localStorage lease and releases it", async () => {
    stubLocks(undefined);
    const order: string[] = [];
    const slow = (name: string) =>
      withRefreshLock(async () => {
        order.push(`${name}:start`);
        expect(window.localStorage.getItem(LEASE_KEY)).not.toBeNull();
        await new Promise((r) => setTimeout(r, 120));
        order.push(`${name}:end`);
      });
    await Promise.all([slow("a"), slow("b")]);
    // never interleaved: one finished before the other started
    expect(order[1]).toMatch(/:end$/);
    expect(order[0]?.[0]).toBe(order[1]?.[0]);
    expect(window.localStorage.getItem(LEASE_KEY)).toBeNull();
  });

  it("takes over an expired lease left by a crashed tab", async () => {
    stubLocks(undefined);
    window.localStorage.setItem(LEASE_KEY, JSON.stringify({ owner: "dead-tab", expires: Date.now() - 1 }));
    expect(await withRefreshLock(async () => "ok")).toBe("ok");
  });
});

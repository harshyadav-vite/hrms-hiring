import { renderHook, act, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { createElement, type ReactNode } from "react";
import { createQueryClient, setQueryClient } from "@/app/queryClient";
import { useAuthStore } from "@/shared/auth/authStore";
import { server } from "@/test/msw";
import { api, cpath, newIdempotencyKey, refreshSession, resetRefreshForTests } from "./client";
import { ApiRequestError, useIdempotentMutation, type ApiError } from "./errors";

const problem = (status: number, code: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json(
    { code, title: code, detail: `${code} detail`, traceId: "trace-1234567890", ...extra },
    { status },
  );

function signIn(token = "old-token") {
  useAuthStore.setState({
    accessToken: token,
    accessExpiresAt: "2099-01-01T00:00:00Z",
    status: "authenticated",
  });
}

beforeEach(() => {
  setQueryClient(createQueryClient());
  useAuthStore.setState({
    accessToken: null,
    accessExpiresAt: null,
    me: null,
    status: "booting",
    logoutReason: null,
  });
});

describe("cpath", () => {
  it("prefixes the company slug", () => {
    expect(cpath("vdtc", "/jobs")).toBe("/c/vdtc/jobs");
  });
  it("adds a missing leading slash", () => {
    expect(cpath("vite", "jobs/1/publish")).toBe("/c/vite/jobs/1/publish");
  });
});

describe("request interceptors", () => {
  it("generates a uuid", () => {
    expect(newIdempotencyKey()).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("sends Idempotency-Key on writes only, and the bearer token when signed in", async () => {
    const seen: Array<{ key: string | null; auth: string | null }> = [];
    const record = ({ request }: { request: Request }) => {
      seen.push({
        key: request.headers.get("Idempotency-Key"),
        auth: request.headers.get("Authorization"),
      });
      return HttpResponse.json({ ok: true });
    };
    server.use(http.post("*/api/v1/x", record), http.get("*/api/v1/x", record));
    signIn("abc");
    await api.post("/x", {});
    await api.get("/x");
    expect(seen[0]?.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(seen[0]?.auth).toBe("Bearer abc");
    expect(seen[1]?.key).toBeNull();
  });

  it("uses the key given in the request config", async () => {
    let key: string | null = null;
    server.use(
      http.put("*/api/v1/x", ({ request }) => {
        key = request.headers.get("Idempotency-Key");
        return HttpResponse.json({});
      }),
    );
    await api.put("/x", {}, { idempotencyKey: "fixed-key-1" });
    expect(key).toBe("fixed-key-1");
  });
});

describe("silent refresh on 401 TOKEN_EXPIRED", () => {
  it("makes exactly one refresh call for five concurrent 401s, then retries each once", async () => {
    let refreshCalls = 0;
    let thingCalls = 0;
    server.use(
      http.post("*/api/v1/auth/refresh", async () => {
        refreshCalls += 1;
        await delay(30);
        return HttpResponse.json({
          accessToken: "new-token",
          accessExpiresAt: "2099-01-01T00:00:00Z",
          mustChangePassword: false,
        });
      }),
      http.get("*/api/v1/things/:n", ({ request, params }) => {
        thingCalls += 1;
        if (request.headers.get("Authorization") !== "Bearer new-token")
          return problem(401, "TOKEN_EXPIRED");
        return HttpResponse.json({ n: params.n });
      }),
    );
    signIn("old-token");
    const results = await Promise.all(
      [1, 2, 3, 4, 5].map((n) => api.get<{ n: string }>(`/things/${n}`)),
    );
    expect(results.map((r) => r.data.n)).toEqual(["1", "2", "3", "4", "5"]);
    expect(refreshCalls).toBe(1);
    expect(thingCalls).toBe(10); // 5 rejected + 5 replayed
    expect(useAuthStore.getState().accessToken).toBe("new-token");
  });

  it("does not loop: a second 401 after the retry is returned as an error", async () => {
    let refreshCalls = 0;
    server.use(
      http.post("*/api/v1/auth/refresh", () => {
        refreshCalls += 1;
        return HttpResponse.json({ accessToken: "t2", accessExpiresAt: "2099-01-01T00:00:00Z" });
      }),
      http.get("*/api/v1/always", () => problem(401, "TOKEN_EXPIRED")),
    );
    signIn();
    await expect(api.get("/always")).rejects.toMatchObject({ code: "TOKEN_EXPIRED", status: 401 });
    expect(refreshCalls).toBe(1);
  });

  it("keeps the same Idempotency-Key when a write is replayed after the refresh", async () => {
    const keys: Array<string | null> = [];
    server.use(
      http.post("*/api/v1/auth/refresh", () =>
        HttpResponse.json({ accessToken: "new-token", accessExpiresAt: "2099-01-01T00:00:00Z" }),
      ),
      http.post("*/api/v1/orders", ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        if (request.headers.get("Authorization") !== "Bearer new-token")
          return problem(401, "TOKEN_EXPIRED");
        return HttpResponse.json({ id: "o1" }, { status: 201 });
      }),
    );
    signIn();
    const res = await api.post("/orders", { a: 1 });
    expect(res.status).toBe(201);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });
});

describe("session-ending codes", () => {
  it.each([
    "TOKEN_REUSED",
    "SESSION_EXPIRED",
    "SESSION_IDLE",
    "SESSION_REVOKED",
    "REFRESH_INVALID",
  ])("%s on a normal call signs the user out with that reason", async (code) => {
    server.use(http.get("*/api/v1/secret", () => problem(401, code)));
    signIn();
    await expect(api.get("/secret")).rejects.toMatchObject({ code });
    const s = useAuthStore.getState();
    expect(s.status).toBe("anonymous");
    expect(s.accessToken).toBeNull();
    expect(s.logoutReason).toBe(code);
  });

  it("TOKEN_REUSED from the refresh call itself signs out", async () => {
    server.use(
      http.post("*/api/v1/auth/refresh", () => problem(401, "TOKEN_REUSED")),
      http.get("*/api/v1/secret", () => problem(401, "TOKEN_EXPIRED")),
    );
    signIn();
    await expect(api.get("/secret")).rejects.toMatchObject({ code: "TOKEN_REUSED" });
    expect(useAuthStore.getState().logoutReason).toBe("TOKEN_REUSED");
    expect(useAuthStore.getState().status).toBe("anonymous");
  });

  it("a silent call does not sign out", async () => {
    server.use(http.get("*/api/v1/quiet", () => problem(401, "REFRESH_INVALID")));
    await expect(api.get("/quiet", { silentAuthFailure: true })).rejects.toMatchObject({
      code: "REFRESH_INVALID",
    });
    expect(useAuthStore.getState().logoutReason).toBeNull();
  });

  it("logout clears the query cache", async () => {
    const client = createQueryClient();
    setQueryClient(client);
    client.setQueryData(["jobs", "vdtc", "list"], [1]);
    signIn();
    useAuthStore.getState().forceLogout("signed_out");
    expect(client.getQueryData(["jobs", "vdtc", "list"])).toBeUndefined();
  });

  it("rejects with ApiRequestError carrying the trace id", async () => {
    server.use(http.get("*/api/v1/nope", () => problem(404, "NOT_FOUND")));
    const error = await api.get("/nope").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiRequestError);
    expect(error).toMatchObject({ status: 404, code: "NOT_FOUND", traceId: "trace-1234567890" });
  });
});

describe("useIdempotentMutation", () => {
  function setup() {
    const client = createQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    const keys: string[] = [];
    const hook = renderHook(
      () =>
        useIdempotentMutation<{ name: string }, { id: string }>({
          mutationFn: async (vars, ctx) => {
            keys.push(ctx.idempotencyKey);
            const res = await api.post<{ id: string }>("/things", vars, {
              idempotencyKey: ctx.idempotencyKey,
            });
            return res.data;
          },
        }),
      { wrapper },
    );
    return { hook, keys };
  }

  async function run(
    hook: ReturnType<typeof setup>["hook"],
    vars: { name: string },
  ): Promise<ApiError | null> {
    let caught: ApiError | null = null;
    await act(async () => {
      try {
        await hook.result.current.mutateAsync(vars);
      } catch (e) {
        caught = e as ApiError;
      }
    });
    return caught;
  }

  it("reuses the key when the same values are retried after a network failure", async () => {
    const wire: Array<string | null> = [];
    let attempt = 0;
    server.use(
      http.post("*/api/v1/things", ({ request }) => {
        wire.push(request.headers.get("Idempotency-Key"));
        attempt += 1;
        return attempt === 1
          ? HttpResponse.error()
          : HttpResponse.json({ id: "t1" }, { status: 201 });
      }),
    );
    const { hook, keys } = setup();
    const first = await run(hook, { name: "A" });
    expect(first?.code).toBe("NETWORK_ERROR");
    expect(await run(hook, { name: "A" })).toBeNull();
    expect(keys[0]).toBe(keys[1]);
    expect(wire[0]).toBe(wire[1]);
    // a later, successful intent gets a fresh key
    await run(hook, { name: "A" });
    expect(keys[2]).not.toBe(keys[1]);
  });

  it("uses a new key when the values changed or the server gave a domain answer", async () => {
    let attempt = 0;
    server.use(
      http.post("*/api/v1/things", () => {
        attempt += 1;
        return attempt <= 2
          ? problem(409, "STATE_NOT_ALLOWED")
          : HttpResponse.json({ id: "t" }, { status: 201 });
      }),
    );
    const { hook, keys } = setup();
    await run(hook, { name: "A" });
    await run(hook, { name: "A" }); // same values, but the 409 was stored for that key: new key
    await run(hook, { name: "B" });
    expect(new Set(keys).size).toBe(3);
  });

  it("never retries by itself", async () => {
    let calls = 0;
    server.use(
      http.post("*/api/v1/things", () => {
        calls += 1;
        return problem(500, "INTERNAL_ERROR");
      }),
    );
    const { hook } = setup();
    await run(hook, { name: "A" });
    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(calls).toBe(1);
  });
});

describe("silent refresh request shape", () => {
  it("sends a JSON body, because the sign-in endpoints accept JSON only (BUG-U33-01)", async () => {
    let contentType: string | null = null;
    server.use(
      http.post("*/api/v1/auth/refresh", ({ request }) => {
        contentType = request.headers.get("Content-Type");
        return HttpResponse.json({ accessToken: "t3", accessExpiresAt: "2099-01-01T00:00:00Z" });
      }),
    );
    resetRefreshForTests();
    await refreshSession({ silent: true });
    expect(contentType ?? "").toMatch(/^application\/json/);
  });
});

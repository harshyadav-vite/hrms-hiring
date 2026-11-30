import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { api, cpath, newIdempotencyKey } from "./client";

describe("cpath", () => {
  it("prefixes the company slug", () => {
    expect(cpath("vdtc", "/jobs")).toBe("/c/vdtc/jobs");
  });
  it("adds a missing leading slash", () => {
    expect(cpath("vite", "jobs/1/publish")).toBe("/c/vite/jobs/1/publish");
  });
});

describe("idempotency key", () => {
  it("generates a uuid", () => {
    expect(newIdempotencyKey()).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("is sent on writes only", async () => {
    const seen: Array<string | null> = [];
    server.use(
      http.post("*/api/v1/x", ({ request }) => {
        seen.push(request.headers.get("Idempotency-Key"));
        return HttpResponse.json({ ok: true });
      }),
      http.get("*/api/v1/x", ({ request }) => {
        seen.push(request.headers.get("Idempotency-Key"));
        return HttpResponse.json({ ok: true });
      }),
    );
    await api.post("/x", {});
    await api.get("/x");
    expect(seen[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(seen[1]).toBeNull();
  });
});

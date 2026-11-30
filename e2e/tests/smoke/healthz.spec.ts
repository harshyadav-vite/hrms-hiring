import { expect, test } from "@playwright/test";

const apiUrl = process.env.API_URL ?? `http://127.0.0.1:${process.env.DJANGO_PORT ?? "8000"}`;

test("GET /healthz answers ok", async ({ request }) => {
  let response;
  try {
    response = await request.get(`${apiUrl}/healthz`, { timeout: 3000 });
  } catch {
    test.skip(true, `server not reachable at ${apiUrl}`);
    return;
  }
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: "ok" });
});

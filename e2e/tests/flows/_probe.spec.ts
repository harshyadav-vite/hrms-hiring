// Exploration only (not committed): dumps aria snapshots of screens to test-results/u33-probe.
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test } from "../../support/test";
import { signInBootstrapAdmin } from "../../support/users";

const out = (name: string) => fileURLToPath(new URL(`../../test-results/u33-probe/${name}.txt`, import.meta.url));
const routes = (process.env.PROBE_ROUTES ?? "/admin/users").split(",");

test("probe screens", async ({ page, request }) => {
  test.setTimeout(300_000);
  await signInBootstrapAdmin(page, request);
  for (const route of routes) {
    await page.goto(route);
    await page.waitForLoadState("networkidle");
    const snap = await page.locator("body").ariaSnapshot();
    writeFileSync(out(route.replace(/[^\w]+/g, "_")), snap, "utf8");
  }
});

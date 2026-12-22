// U18 smoke: a seeded technical admin signs in, changes the bootstrap password (the server forces
// it at first sign-in), switches company VDTC -> VITE and opens each admin and settings screen.
// No console errors after sign-in, and axe reports no serious or critical violations on /login and
// on an AppLayout page.
//
// Needs the dev stack for this worktree: scripts\dev-up.ps1 on database hrms_u18 (reset with
// scripts\reset-db.ps1 -Name hrms_u18). When the stack or the worktree .env is missing the tests are
// skipped with the reason. The bootstrap password is read from .env at run time and never printed.
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

// Playwright runs from e2e/ (where playwright.config.ts lives): the worktree root is one level up.
const envFile = process.env.HRMS_ENV_FILE ?? path.resolve(process.cwd(), "../.env");
const apiUrl = process.env.API_URL ?? `http://127.0.0.1:${process.env.DJANGO_PORT ?? "8000"}`;

interface Bootstrap {
  email: string;
  password: string;
}

let bootstrap: Bootstrap | null = null;
let stackUp = false;
let skipReason = "";
let signInSkipReason = "";
let context: BrowserContext;
let page: Page;
const consoleErrors: string[] = [];
// A new password the server accepts: long, not the bootstrap one, not built from the email.
const NEW_PASSWORD = `Smoke-${randomUUID()}-Aa1!`;

async function readBootstrap(): Promise<Bootstrap | null> {
  let text: string;
  try {
    text = await readFile(envFile, "utf8");
  } catch {
    return null;
  }
  const values = new Map<string, string>();
  for (const line of text.split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line.trim());
    if (match?.[1] !== undefined) values.set(match[1], match[2] ?? "");
  }
  const email = values.get("TECHNICAL_ADMIN_EMAIL") ?? "";
  const password = values.get("TECHNICAL_ADMIN_INITIAL_PASSWORD") ?? "";
  return email && password ? { email, password } : null;
}

async function serverUp(): Promise<boolean> {
  try {
    const response = await fetch(`${apiUrl}/healthz`, { signal: AbortSignal.timeout(3000) });
    return response.status === 200;
  } catch {
    return false;
  }
}

test.beforeAll(async ({ browser }) => {
  bootstrap = await readBootstrap();
  stackUp = await serverUp();
  if (!stackUp) {
    skipReason = `dev stack not reachable at ${apiUrl} (start it with scripts\\dev-up.ps1 on hrms_u18)`;
    return;
  }
  if (!bootstrap) {
    // The sign-in tests are skipped; the public login page is still checked.
    signInSkipReason =
      `TECHNICAL_ADMIN_EMAIL or TECHNICAL_ADMIN_INITIAL_PASSWORD is empty in ${envFile}; ` +
      "the technical admin cannot sign in until the operator sets it (make-env.ps1 leaves it blank)";
  }
  context = await browser.newContext();
  page = await context.newPage();
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(`${message.location().url}: ${message.text()}`);
  });
  page.on("pageerror", (error) => consoleErrors.push(`pageerror: ${error.message}`));
});

test.afterAll(async () => {
  await context?.close();
});

async function signIn(target: Page, who: Bootstrap): Promise<void> {
  await target.goto("/login");
  await target.getByLabel("Email").fill(who.email);
  await target.getByRole("textbox", { name: /^Password/ }).fill(who.password);
  await target.getByRole("button", { name: "Sign in" }).click();
  await target.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 20_000 });
  if (new URL(target.url()).pathname.startsWith("/change-password")) {
    await target.getByRole("textbox", { name: /^Current password/ }).fill(who.password);
    await target.getByRole("textbox", { name: /^New password/ }).fill(NEW_PASSWORD);
    await target.getByRole("textbox", { name: /^Confirm new password/ }).fill(NEW_PASSWORD);
    await target.getByRole("button", { name: "Change password" }).click();
    await target.waitForURL((url) => !url.pathname.startsWith("/change-password"), {
      timeout: 20_000,
    });
  }
}

async function openScreen(target: Page, route: string): Promise<void> {
  await target.goto(route);
  // PageHeader renders exactly one h1 per screen.
  await expect(target.locator("h1")).toHaveCount(1, { timeout: 20_000 });
}

function blockingViolations(results: { violations: { id: string; help: string; impact?: string | null }[] }) {
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.help}`);
}

test("the login page has no serious or critical accessibility violations", async ({ browser }) => {
  test.skip(!stackUp, skipReason);
  const anonymous = await browser.newContext();
  const target = await anonymous.newPage();
  try {
    await target.goto("/login");
    await expect(target.getByRole("heading", { name: "Sign in" })).toBeVisible({ timeout: 20_000 });
    const results = await new AxeBuilder({ page: target }).analyze();
    expect(blockingViolations(results)).toEqual([]);
  } finally {
    await anonymous.close();
  }
});

test("the technical admin signs in and switches company VDTC to VITE", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await signIn(page, bootstrap!);
  // The first page load checks the session and gets a 401 by design: count errors from here on.
  consoleErrors.length = 0;
  await page.getByRole("button", { name: /Company:/ }).click();
  await page.getByRole("menuitem", { name: /VITE/ }).click();
  await expect(page.getByRole("button", { name: /Company:/ })).toContainText("VITE");
  await expect(page).toHaveURL(/\/c\/vite\//);
});

test("the Users screen opens", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await openScreen(page, "/admin/users");
});

test("the company settings screen opens", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await openScreen(page, "/c/vite/settings/company");
});

test("the masters screen opens", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await openScreen(page, "/c/vite/settings/masters/departments");
});

test("the system health screen opens", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await openScreen(page, "/admin/system-health");
});

test("an AppLayout page has no serious or critical accessibility violations", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  await openScreen(page, "/admin/users");
  const results = await new AxeBuilder({ page }).analyze();
  expect(blockingViolations(results)).toEqual([]);
});

test("the screens produced no console errors after sign-in", async () => {
  test.skip(!stackUp || !bootstrap, signInSkipReason);
  expect(consoleErrors).toEqual([]);
});

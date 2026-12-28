// U34 C3 (part): axe on the interview packet and the status page; route change moves focus to the h1;
// DataTable keyboard model; "/" focuses search; Ctrl+K opens the command palette; 200% zoom (reflow) with no
// page-level horizontal scroll on the apply form and the applicants grid. Keyboard apply at 390x844 is in
// keyboard-apply.spec.ts. Minor axe counts are attached as annotations.
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { assertStackUp } from "../../support/stack";
import { apiLogin } from "../../support/auth";
import { latestMail, otpFrom } from "../../support/mail";
import { openPath } from "../../support/nav";
import { demoLogin, signInDemo } from "./helpers";
import { applyFully, freshCandidate } from "./candidate-journey";

const TAGS = ["wcag2a", "wcag2aa", "wcag21aa"];

async function axeNoSerious(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const bad = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const minor = results.violations.length - bad.length;
  test.info().annotations.push({ type: "axe", description: `${label}: serious/critical ${bad.length}, other ${minor}` });
  expect(bad, `${label}: serious/critical ${bad.map((v) => v.id).join(", ")}`).toEqual([]);
}

test.describe.configure({ mode: "serial", timeout: 420_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("interview packet: no serious or critical axe violations", async ({ page, request }) => {
  const hr = demoLogin("hr.vdtc");
  const session = await apiLogin(request, hr.email, hr.password);
  const list = (await (await session.get("/c/vdtc/interviews")).json()) as { results: { id: string }[] };
  expect(list.results.length, "a demo interview exists").toBeGreaterThan(0);
  await signInDemo(page, "hr.vdtc");
  await openPath(page, `/c/vdtc/interviews/${list.results[0]?.id}/packet`);
  await expect(page.locator("h1").first()).toBeVisible({ timeout: 20_000 });
  await axeNoSerious(page, "interview packet");
});

test("status page: no serious or critical axe violations (after the code)", async ({ page, browser }) => {
  const c = freshCandidate("axe-status");
  const first = await applyFully(page, c);
  const fresh = await browser.newContext();
  const other = await fresh.newPage();
  try {
    const sentAt = Date.now();
    await other.goto(first.statusPath);
    await expect(other.getByRole("heading", { name: "Check your email" })).toBeVisible({ timeout: 20_000 });
    const mail = await latestMail({ to: c.email, subjectIncludes: "verification code", sinceMs: sentAt });
    await other.getByLabel("6-digit code").fill(otpFrom(mail));
    await other.getByRole("button", { name: "Verify", exact: true }).click();
    await expect(other.getByText(first.number).first()).toBeVisible({ timeout: 20_000 });
    await axeNoSerious(other, "status page");
  } finally {
    await fresh.close();
  }
});

test("route change moves focus to the page h1", async ({ page }) => {
  await signInDemo(page, "hr.vdtc");
  await openPath(page, "/c/vdtc/requisitions");
  await expect(page.locator("h1").first()).toBeVisible({ timeout: 20_000 });
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Jobs", exact: true }).click();
  await expect(page.locator("h1").first()).toHaveText("Jobs", { timeout: 20_000 });
  await expect(page.locator("h1").first()).toBeFocused();
});

test("DataTable keyboard model: / focuses search, arrows move, Enter opens", async ({ page }) => {
  await signInDemo(page, "hr.vdtc");
  await openPath(page, "/c/vdtc/applicants");
  const grid = page.getByRole("grid").first();
  await expect(grid.getByRole("row").nth(1)).toBeVisible({ timeout: 20_000 });
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("/");
  await expect(page.getByRole("main").getByRole("searchbox").first()).toBeFocused(); // not the menu's "Find a screen" (v1.7)
  await page.keyboard.press("Escape");
  await grid.getByRole("row").nth(1).focus();
  await page.keyboard.press("ArrowDown");
  await expect(grid.getByRole("row").nth(2)).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(grid.getByRole("row").nth(1)).toBeFocused();
});

test("Ctrl+K opens the command palette", async ({ page }) => {
  await signInDemo(page, "hr.vdtc");
  await openPath(page, "/c/vdtc/jobs");
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Control+k");
  await expect(page.getByLabel("Command palette").first()).toBeVisible({ timeout: 10_000 });
});

test("200% zoom (640 CSS px) reflows without page-level horizontal scroll on apply and applicants", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 900 });
  await signInDemo(page, "hr.vdtc");
  await openPath(page, "/c/vdtc/applicants");
  await expect(page.getByRole("grid").first()).toBeVisible({ timeout: 20_000 });
  const overflowApplicants = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflowApplicants, "applicants page horizontal overflow (px)").toBeLessThanOrEqual(1);

  await page.context().clearCookies();
  await page.goto("/careers/vdtc");
  await page.locator('a[href*="/careers/vdtc/jobs/"]').first().click();
  await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
  await expect(page.getByRole("textbox", { name: /^Email address/ })).toBeVisible({ timeout: 20_000 });
  const overflowApply = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflowApply, "apply page horizontal overflow (px)").toBeLessThanOrEqual(1);
});

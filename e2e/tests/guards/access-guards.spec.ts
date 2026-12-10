// U34 C1: access guards. Wrong-company links, the company switcher, role menus, landing page, idle logout.
// Uses the seeded demo users (seed_demo --size small). Message texts come from client/src (ForbiddenPage,
// CompanySwitcher, SessionGuard).
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { menuLabels, openPath, signInDemo } from "./helpers";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  await assertStackUp();
});

test("a VDTC-only recruiter opening a Vite URL sees the access-denied page, not a silent switch", async ({ page }) => {
  await signInDemo(page, "rec.vdtc");
  await openPath(page, "/c/vite/applicants");
  // shared/auth/guards.tsx: a company in the URL the user is not assigned to gets this screen, never a switch.
  await expect(page.getByRole("heading", { level: 1, name: "You don't have access to this company" })).toBeVisible();
  await expect(page.getByText("Your account is not assigned to")).toBeVisible();
  await expect(page).toHaveURL(/\/c\/vite\/applicants$/);
});

test("the switcher lists only assigned companies; a one-company user sees none", async ({ page }) => {
  await signInDemo(page, "rec.vdtc");
  await expect(page.getByRole("button", { name: /^Company:/ })).toHaveCount(0);

  await page.context().clearCookies();
  await signInDemo(page, "both.recruiter");
  await page.getByRole("button", { name: /^Company:/ }).click();
  const items = page.getByRole("menuitem");
  await expect(items).toHaveCount(2);
  await expect(items.filter({ hasText: "VDTC" })).toHaveCount(1);
  await expect(items.filter({ hasText: "VITE" })).toHaveCount(1);
});

test("a recruiter's menu has no company administration; a panel member sees only Interviews and Masters", async ({ page }) => {
  await signInDemo(page, "rec.vdtc");
  const recruiter = await menuLabels(page);
  expect(recruiter).toContain("Requisitions");
  for (const hidden of ["Users", "Mail server", "Senders", "Blacklist", "Event log"]) {
    expect(recruiter).not.toContain(hidden);
  }

  await page.context().clearCookies();
  await signInDemo(page, "panel1.vdtc");
  const panel = await menuLabels(page);
  expect(panel).toContain("Interviews");
  expect(panel).not.toContain("Jobs");
  expect(panel).not.toContain("Requisitions");
  expect(panel).not.toContain("Applicants");
});

test("a hiring manager never sees company mail settings", async ({ page }) => {
  await signInDemo(page, "hm1.vdtc");
  const labels = await menuLabels(page);
  expect(labels).not.toContain("Mail server");
  expect(labels).not.toContain("Users");
});

test("landing is the first permitted menu item (AS-26)", async ({ page }) => {
  await signInDemo(page, "panel1.vdtc");
  const link = page.getByRole("navigation", { name: "Primary" }).getByRole("link").first();
  const href = await link.getAttribute("href");
  expect(href).toBeTruthy();
  await expect(page).toHaveURL(new RegExp(`${href?.replace(/\//g, "\\/")}$`));
});

test("idle warning appears and then signs the user out (fake clock)", async ({ page }) => {
  await page.clock.install();
  await signInDemo(page, "rec.vdtc");
  // SESSION_IDLE_MINUTES=30 with a 120 s warning: the warning opens at 28 minutes of no activity.
  await page.clock.fastForward("28:30");
  await expect(page.getByRole("alertdialog")).toContainText("Are you still there?");
  await page.clock.fastForward("02:00");
  await expect(page).toHaveURL(/\/login/);
});

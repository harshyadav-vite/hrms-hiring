// U34 C3 (part): axe (WCAG 2.0/2.1 A and AA) on the key screens for both companies. Zero serious or
// critical violations per page. Uses @axe-core/playwright with the tags from the brief.
import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { assertStackUp } from "../../support/stack";
import { openPath, signInDemo } from "./helpers";

const TAGS = ["wcag2a", "wcag2aa", "wcag21aa"];

async function expectNoSeriousAxe(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const bad = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const summary = bad.map((v) => `${v.impact}:${v.id}(${v.nodes.length})`).join(", ");
  expect(bad, `${label}: serious/critical axe violations ${summary}`).toEqual([]);
  test.info().annotations.push({ type: "axe", description: `${label}: ${results.violations.length} total violations (${summary || "none serious/critical"})` });
}

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("login page", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByLabel(/^Email/)).toBeVisible();
  await expectNoSeriousAxe(page, "login");
});

for (const company of ["vdtc", "vite"] as const) {
  const hr = company === "vdtc" ? "hr.vdtc" : "hr.vite";

  test(`${company}: applicants grid with rows`, async ({ page }) => {
    await signInDemo(page, hr);
    await openPath(page, `/c/${company}/applicants`);
    await expect(page.getByRole("table").or(page.getByRole("grid")).first()).toBeVisible({ timeout: 20_000 });
    await expectNoSeriousAxe(page, `${company} applicants`);
  });

  test(`${company}: job builder tab 2`, async ({ page }) => {
    await signInDemo(page, hr);
    await openPath(page, `/c/${company}/jobs`);
    // Job rows are grid rows that open the job on click (not links); row 0 is the header.
    await page.getByRole("grid", { name: "Jobs list" }).getByRole("row").nth(1).click();
    // Live posts open the job page (v1.6); its "Edit job" link leads to the builder.
    const builderTab = page.getByRole("tab", { name: /^2 · / });
    const editJob = page.getByRole("link", { name: "Edit job" });
    await expect(builderTab.or(editJob)).toBeVisible({ timeout: 20_000 });
    if (await editJob.isVisible()) await editJob.click();
    await builderTab.click();
    await expectNoSeriousAxe(page, `${company} job builder tab 2`);
  });

  test(`${company}: careers list`, async ({ page }) => {
    await openPath(page, `/careers/${company}`);
    await expect(page.locator("h1").first()).toBeVisible();
    await expectNoSeriousAxe(page, `${company} careers`);
  });

  test(`${company}: apply form (first step)`, async ({ page }) => {
    await openPath(page, `/careers/${company}`);
    await page.locator(`a[href*="/careers/${company}/jobs/"]`).first().click();
    await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
    await expect(page.getByRole("textbox", { name: /^Email address/ })).toBeVisible();
    await expectNoSeriousAxe(page, `${company} apply form`);
  });
}

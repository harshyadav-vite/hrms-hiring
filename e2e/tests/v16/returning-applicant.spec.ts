// U59 flow 5: a returning applicant on the same device. The first visit verifies the e-mail, fills part of the
// form and leaves it unsent (the draft keeps only non-personal answers in this browser). The next visit asks
// after the code: "Continue where you left off" restores the answers. A visit after that, with "Start new",
// clears them. One test: the draft lives in this page's localStorage, and each Playwright test gets a fresh one.
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { expectNoIsoTimestamps } from "../../support/formatters";
import { freshCandidate, openApplyFor } from "../guards/candidate-journey";
import { expectPublicPageLoads } from "../../support/v16/helpers";
import { verifyEmail } from "../../support/v16/apply";

const RESUME_HEADING = "Welcome back";
const EXPERIENCE = /^Years of audit or accounts experience/;

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U59 flow 5: returning applicant chooses Continue or Start new", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("first visit leaves a draft; Continue restores it; Start new clears it", async ({ page }) => {
    const candidate = freshCandidate("v16-f5");
    await expectPublicPageLoads(page);

    // Visit 1: verify, fill one non-personal answer, leave without submitting.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await page.getByRole("textbox", { name: EXPERIENCE }).fill("4");
    // Autosave writes the draft to this browser; wait for the stored key instead of sleeping.
    await page.waitForFunction(() => Object.keys(window.localStorage).some((k) => k.startsWith("apply:")));

    // Visit 2: the choice comes after the code, never before. Continue restores the answer.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Continue where you left off", exact: true }).click();
    await expect(page.getByRole("textbox", { name: EXPERIENCE })).toHaveValue("4", { timeout: 20_000 });

    // Visit 3: Start new clears the draft and shows an empty form.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Start new", exact: true }).click();
    await expect(page.getByRole("textbox", { name: EXPERIENCE })).toHaveValue("", { timeout: 20_000 });
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toHaveCount(0);
    await expectNoIsoTimestamps(page);
  });
});

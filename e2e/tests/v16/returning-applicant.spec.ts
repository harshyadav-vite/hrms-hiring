// U59 flow 5: a returning applicant on the same device. The first visit verifies the e-mail, fills part of the
// form and leaves it unsent (the draft keeps only non-personal answers in this browser). The next visit asks
// after the code: "Continue where you left off" restores the answers. A visit after that, with "Start new",
// clears them. One test: the draft lives in this page's localStorage, and each Playwright test gets a fresh one.
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { otpFrom } from "../../support/mail";
import { expectNoIsoTimestamps } from "../../support/formatters";
import { freshCandidate, openApplyFor, sendCode } from "../guards/candidate-journey";
import { BUG_PUBLIC_CORS, expectPublicPageLoads } from "../../support/v16/helpers";

const RESUME_HEADING = "Welcome back";

/** Verifies the e-mail on the apply page (a trusted browser skips the code, as in C10). */
async function verifyEmail(page: Page, email: string): Promise<void> {
  const mail = await sendCode(page, email);
  if (mail) {
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
  }
}

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U59 flow 5: returning applicant chooses Continue or Start new", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("first visit leaves a draft; Continue restores it; Start new clears it", async ({ page }) => {
    test.fail(true, BUG_PUBLIC_CORS);
    await expectPublicPageLoads(page);
    const candidate = freshCandidate("v16-f5");

    // Visit 1: verify, fill two non-personal answers, leave without submitting.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await page.getByLabel(/Total work experience/).fill("4");
    await page.getByLabel(/Notice period/).fill("45");
    // Autosave writes the draft to this browser; wait for the stored key instead of sleeping.
    await page.waitForFunction(() => Object.keys(window.localStorage).some((k) => k.startsWith("apply:")));

    // Visit 2: the choice comes after the code, never before. Continue restores the answers.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Continue where you left off", exact: true }).click();
    await expect(page.getByLabel(/Total work experience/)).toHaveValue("4");
    await expect(page.getByLabel(/Notice period/)).toHaveValue("45");

    // Visit 3: Start new clears the draft and shows an empty form.
    await openApplyFor(page, candidate.email);
    await verifyEmail(page, candidate.email);
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Start new", exact: true }).click();
    await expect(page.getByLabel(/Total work experience/)).toHaveValue("");
    await expect(page.getByLabel(/Notice period/)).toHaveValue("");
    await expect(page.getByRole("heading", { name: RESUME_HEADING })).toHaveCount(0);
    await expectNoIsoTimestamps(page);
  });
});

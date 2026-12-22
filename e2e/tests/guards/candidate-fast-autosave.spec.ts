// U34 C2: G07 (a form submitted under 8 seconds is refused), the status page asks for a code on a fresh
// browser context, and G06 autosave (restored after a reload, cleared after submit). Plain Playwright test:
// the refusal answers are expected 4xx responses.
import { test, expect } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { otpFrom } from "../../support/mail";
import { applyFully, fillForm, freshCandidate, openApplyFor, reviewAndSubmit, sendCode, verifyAndFill } from "./candidate-journey";

test.describe.configure({ mode: "serial", timeout: 420_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("G07: a form submitted under 8 seconds is refused", async ({ page }) => {
  const c = freshCandidate("fast");
  await verifyAndFill(page, c, { fast: true });
  // The form was filled inside the 8 second window; the submit follows at once.
  const submit = page.waitForResponse((r) => /\/jobs\/[^/]+\/apply$/.test(r.url()) && r.request().method() === "POST");
  await reviewAndSubmit(page);
  expect((await submit).status()).toBe(400);
  await expect(page.getByText("That was very quick. Please check your answers, wait a few seconds and send again.").first()).toBeVisible({ timeout: 20_000 });
});

test("the status page on a fresh browser context asks for a code (C10)", async ({ page, browser }) => {
  const c = freshCandidate("status");
  const first = await applyFully(page, c);
  const fresh = await browser.newContext();
  try {
    const other = await fresh.newPage();
    await other.goto(first.statusPath);
    await expect(other.getByRole("heading", { name: "Check your email" })).toBeVisible({ timeout: 20_000 });
    await expect(other.getByLabel("6-digit code")).toBeVisible();
  } finally {
    await fresh.close();
  }
});

test("G06: autosave restores after a reload and is cleared after submit", async ({ page }) => {
  const c = freshCandidate("autosave");
  await openApplyFor(page, c.email);
  const mail = await sendCode(page, c.email);
  await page.getByLabel("6-digit code").fill(otpFrom(mail!));
  await page.getByRole("button", { name: "Verify", exact: true }).click();
  // Only non-personal answers are kept in the browser (autosave.ts: PII and system questions are never stored).
  await page.getByLabel(/Total work experience/).fill("7");
  await page.waitForTimeout(2_000); // the draft is saved on change (browser storage, not the server)
  await page.reload();

  // A reload returns to the e-mail step; verify again and the saved answers come back.
  await openApplyFor(page, c.email);
  const again = await sendCode(page, c.email);
  if (again) {
    await page.getByLabel("6-digit code").fill(otpFrom(again));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
  }
  // Since v1.6 (U50) the same device is asked first: "Welcome back" with Continue or Start new.
  await page.getByRole("button", { name: "Continue where you left off" }).click();
  await expect(page.getByLabel(/Total work experience/)).toHaveValue("7", { timeout: 20_000 });

  // Finish and submit: the draft must be gone afterwards.
  await fillForm(page, c);
  await page.waitForTimeout(9_000); // G07: let the 8 second minimum pass
  await reviewAndSubmit(page);
  await expect(page.getByText(/VDTC-[A-Z]+-\d{4}-\d{4}/).first()).toBeVisible({ timeout: 30_000 });
  await page.reload();
  await openApplyFor(page, c.email);
  const third = await sendCode(page, c.email);
  if (third) {
    await page.getByLabel("6-digit code").fill(otpFrom(third));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
  }
  await expect(page.getByLabel(/Total work experience/)).toHaveValue("", { timeout: 20_000 });
});

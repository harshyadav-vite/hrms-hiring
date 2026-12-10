// U34 C2: a second application to the same job is refused with a status link e-mail; withdrawing and then
// re-applying while the job is open works (G01). Plain Playwright test: the 409 answer is expected.
import { test, expect } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { latestMail, otpFrom } from "../../support/mail";
import { openPath } from "../../support/nav";
import { applyFully, freshCandidate, openApplyFor, reviewAndSubmit, sendCode, fillForm } from "./candidate-journey";

const ALREADY = "You have already applied for this job. We have emailed you the link to follow it.";

test.describe.configure({ mode: "serial", timeout: 420_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("second application: refused with the status-link e-mail; withdraw, then re-apply works", async ({ page }) => {
  const c = freshCandidate("reapply");
  const first = await applyFully(page, c);

  // Same job again, same e-mail: the code step passes, the submit is refused (ALREADY_APPLIED, 409).
  await openApplyFor(page, c.email);
  const mail = await sendCode(page, c.email);
  await page.getByLabel("6-digit code").fill(otpFrom(mail));
  await page.getByRole("button", { name: "Verify", exact: true }).click();
  await fillForm(page, c);
  await page.waitForTimeout(9_000); // G07: let the 8 second minimum pass
  const sentAt = Date.now();
  const conflict = page.waitForResponse((r) => /\/jobs\/[^/]+\/apply$/.test(r.url()) && r.request().method() === "POST");
  await reviewAndSubmit(page);
  expect((await conflict).status()).toBe(409);
  await expect(page.getByText(ALREADY).first()).toBeVisible({ timeout: 20_000 });
  await latestMail({ to: c.email, subjectIncludes: "", sinceMs: sentAt }, 30_000);

  // Withdraw from the status link (code first, on this browser).
  await openPath(page, first.statusPath);
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible({ timeout: 20_000 });
  const codeMail = await latestMail({ to: c.email, subjectIncludes: "verification code", sinceMs: Date.now() - 10 * 60_000 });
  await page.getByLabel("6-digit code").fill(otpFrom(codeMail));
  await page.getByRole("button", { name: "Verify", exact: true }).click();
  await page.getByRole("button", { name: "Withdraw application", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Withdraw application", exact: true }).click();
  await expect(page.getByText("Withdrawn").first()).toBeVisible({ timeout: 20_000 });

  // Re-apply while the job is open: a new application number.
  const second = await applyFully(page, c);
  expect(second.number).not.toBe(first.number);
});

// Known wording mismatch: the brief asks for "You've already applied - here is your status link". The server
// sends ALREADY ("You have already applied for this job. We have emailed you the link to follow it.").
test("BUG-U34-01 wording of the already-applied message", async ({ page }) => {
  test.fail(true, "BUG-U34-01: duplicate-apply message wording differs from the brief");
  const c = freshCandidate("dupwording");
  await applyFully(page, c);
  await openApplyFor(page, c.email);
  const mail = await sendCode(page, c.email);
  await page.getByLabel("6-digit code").fill(otpFrom(mail));
  await page.getByRole("button", { name: "Verify", exact: true }).click();
  await fillForm(page, c);
  await page.waitForTimeout(9_000); // G07: let the 8 second minimum pass
  await reviewAndSubmit(page);
  await expect(page.getByText("You've already applied — here is your status link").first()).toBeVisible({ timeout: 20_000 });
});

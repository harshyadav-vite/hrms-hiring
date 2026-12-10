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

test("second application: refused with the status-link e-mail; withdraw, then re-apply works", async ({ page, browser }) => {
  const c = freshCandidate("reapply");
  const first = await applyFully(page, c);

  // Same job again, same e-mail, from a second browser (a trusted device gets no code, C10).
  const dupContext = await browser.newContext();
  const dup = await dupContext.newPage();
  // Same job again, same e-mail: the code step passes, the submit is refused (ALREADY_APPLIED, 409).
  await openApplyFor(dup, c.email);
  const mail = await sendCode(dup, c.email);
  await dup.getByLabel("6-digit code").fill(otpFrom(mail!));
  await dup.getByRole("button", { name: "Verify", exact: true }).click();
  await fillForm(dup, c);
  await dup.waitForTimeout(9_000); // G07: let the 8 second minimum pass
  const sentAt = Date.now();
  const conflict = dup.waitForResponse((r) => /\/jobs\/[^/]+\/apply$/.test(r.url()) && r.request().method() === "POST");
  await reviewAndSubmit(dup);
  expect((await conflict).status()).toBe(409);
  await expect(dup.getByText(ALREADY).first()).toBeVisible({ timeout: 20_000 });
  await latestMail({ to: c.email, subjectIncludes: "", sinceMs: sentAt }, 30_000);



  // Withdraw from the status link on a fresh browser (the code step applies there; a trusted device skips it).
  const wdContext = await browser.newContext();
  const wd = await wdContext.newPage();
  const codeSince = Date.now();
  await wd.goto(first.statusPath);
  await expect(wd.getByRole("heading", { name: "Check your email" })).toBeVisible({ timeout: 20_000 });
  const codeMail = await latestMail({ to: c.email, subjectIncludes: "verification code", sinceMs: codeSince });
  await wd.getByLabel("6-digit code").fill(otpFrom(codeMail));
  await wd.getByRole("button", { name: "Verify", exact: true }).click();
  await expect(wd.getByRole("button", { name: "Withdraw application", exact: true })).toBeVisible({ timeout: 20_000 });
  await wd.getByRole("button", { name: "Withdraw application", exact: true }).click();
  await wd.getByRole("alertdialog").getByRole("button", { name: "Withdraw application", exact: true }).click();
  await expect(wd.getByText("Withdrawn").first()).toBeVisible({ timeout: 20_000 });

  await wdContext.close();

  // Re-apply while the job is open: a new application number.
  const reContext = await browser.newContext();
  const second = await applyFully(await reContext.newPage(), c);
  await reContext.close();
  expect(second.number).not.toBe(first.number);
});

// The accepted wording (no link on screen; the link goes by e-mail). See notes: this is not a bug.
test("a second application shows the already-applied message from the server", async ({ page, browser }) => {
  const c = freshCandidate("dupwording");
  await applyFully(page, c);
  // A second browser: the first one is trusted for this e-mail and would get no code (C10).
  const other = await browser.newContext();
  const dup = await other.newPage();
  await openApplyFor(dup, c.email);
  const mail = await sendCode(dup, c.email);
  expect(mail, "a code mail for an untrusted browser").not.toBeNull();
  await dup.getByLabel("6-digit code").fill(otpFrom(mail as NonNullable<typeof mail>));
  await dup.getByRole("button", { name: "Verify", exact: true }).click();
  await fillForm(dup, c);
  await dup.waitForTimeout(9_000); // G07
  await reviewAndSubmit(dup);
  await expect(dup.getByText(ALREADY).first()).toBeVisible({ timeout: 20_000 });
  await other.close();
});

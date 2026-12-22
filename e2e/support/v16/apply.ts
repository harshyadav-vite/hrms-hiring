// Public apply helpers for the v1.6 flows. The job built by the VDTC chain (vdtc-job.spec.ts) has its own
// application form: resume, name, e-mail, phone, an ICAI articled-trainee radio, years of experience and the
// declaration. The shared guard helper (tests/guards/candidate-journey.ts) fills the demo form instead, so
// these helpers fill the chain form. Codes are read from the file mail transport.
import { expect, type Page } from "../../support/test";
import { latestMail, otpFrom, statusPathFrom, type MailMessage } from "../../support/mail";
import { openPath } from "../../support/nav";
import { freshCandidate, openApplyFor, sendCode } from "../../tests/guards/candidate-journey";

export { freshCandidate, openApplyFor };

/** E-mail code step. A trusted browser skips the code (C10). */
export async function verifyEmail(page: Page, email: string): Promise<MailMessage | null> {
  const mail = await sendCode(page, email);
  if (mail) {
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
  }
  return mail;
}

/** Fills the chain form (after the e-mail code). Returns the time the form was handed out. */
export async function fillChainForm(page: Page, c: { name: string; phone: string }): Promise<number> {
  const handedOutAt = Date.now();
  await page.getByRole("textbox", { name: /^Full name/ }).fill(c.name);
  await page.getByRole("textbox", { name: /^Phone number/ }).fill(c.phone);
  await page.getByRole("group", { name: /^Are you a registered articled trainee/ }).getByRole("radio", { name: "Yes", exact: true }).check();
  await page.getByRole("textbox", { name: /^Years of audit or accounts experience/ }).fill("3");
  await page.getByRole("group", { name: /^Resume/ }).locator("input[type=file]").setInputFiles({
    name: "resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\n%%EOF\n"),
  });
  await page.getByRole("checkbox", { name: /I declare that the information/ }).check();
  await expect(page.getByText("Uploaded resume.pdf").first()).toBeVisible({ timeout: 30_000 });
  return handedOutAt;
}

/** Full application on the chain form. Returns the number and the status-link path from the confirmation mail. */
export async function applyChainForm(page: Page, c: { name: string; email: string; phone: string }): Promise<{ number: string; statusPath: string }> {
  await openApplyFor(page, c.email);
  await verifyEmail(page, c.email);
  const handedOutAt = await fillChainForm(page, c);
  // G07: a submit under 8 seconds after the form was handed out is refused.
  await page.waitForTimeout(Math.max(0, 9_000 - (Date.now() - handedOutAt)));
  await page.getByRole("button", { name: "Review your application", exact: true }).click();
  await expect(page.getByRole("button", { name: "Submit application", exact: true })).toBeVisible({ timeout: 20_000 });
  const submittedAt = Date.now();
  await page.getByRole("button", { name: "Submit application", exact: true }).click();
  const shown = page.getByText(/VDTC-[A-Z]+-\d{4}-\d{4}/).first();
  await expect(shown).toBeVisible({ timeout: 30_000 });
  const number = (await shown.innerText()).match(/VDTC-[A-Z]+-\d{4}-\d{4}/)?.[0] ?? "";
  const confirmation = await latestMail({ to: c.email, subjectIncludes: "", sinceMs: submittedAt }, 30_000);
  return { number, statusPath: statusPathFrom(confirmation) };
}


/**
 * Opens the candidate status page and enters the e-mail code when it asks for one. The shared helper
 * (support/candidate.ts) can return while the code screen is still showing, because that screen also shows the
 * application number; this one waits for the status heading and then clears the code step explicitly.
 */
export async function openStatusWithCode(page: Page, email: string, statusPath: string): Promise<void> {
  const sinceMs = Date.now();
  await openPath(page, statusPath);
  await expect(page.getByRole("heading", { name: /Your application status|Check your email/ }).first()).toBeVisible({ timeout: 20_000 });
  const codeStep = page.getByRole("heading", { name: "Check your email" });
  if ((await codeStep.count()) === 0) return;
  const mail = await latestMail({ to: email, subjectIncludes: "verification code", sinceMs }, 30_000);
  await page.getByLabel("6-digit code").fill(otpFrom(mail));
  await page.getByRole("button", { name: "Verify", exact: true }).click();
  await expect(codeStep).toHaveCount(0, { timeout: 20_000 });
}

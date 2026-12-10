// Candidate journey helpers for the U34 guard specs (shared by candidate-*.spec.ts). A candidate has no
// session: every step goes through the public pages on a fresh browser context. Codes are read from the
// file mail transport (support/mail.ts). Demo job: the published VDTC "Audit Associate" post.
import { expect, type Page } from "@playwright/test";
import { latestMail, otpFrom, statusPathFrom, type MailMessage } from "../../support/mail";
import { openPath } from "../../support/nav";

export const COMPANY = "vdtc";
export const JOB_TITLE = "Audit Associate";
export const REFUSAL = "We are unable to process your application.";

/** A fresh e-mail per test so the five-codes-per-hour budget is never shared. */
export function freshCandidate(tag: string): { name: string; email: string; phone: string } {
  const stamp = `${tag}.${Date.now().toString(36)}${Math.floor(Math.random() * 1e4)}`;
  const digits = `9${String(Math.floor(Math.random() * 1e9)).padStart(9, "0")}`;
  return { name: "Priya Sharma", email: `u34.${stamp}@example.com`, phone: `+91 ${digits.slice(0, 5)} ${digits.slice(5)}` };
}

/** Opens the published job's apply page and enters the e-mail (the first step). */
export async function openApplyFor(page: Page, email: string): Promise<void> {
  await openPath(page, `/careers/${COMPANY}`);
  await page.locator(`a[href*="/careers/${COMPANY}/jobs/"]`).filter({ hasText: JOB_TITLE }).first().click();
  await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
  await page.getByRole("textbox", { name: /^Email address/ }).fill(email);
}

/**
 * Sends the code and returns the mail that carries it (waits out a 60 s resend cooldown once). Returns null
 * when the browser is already trusted for this e-mail (C10): the server answers {trusted: true}, sends no mail,
 * and the form opens at once.
 */
export async function sendCode(page: Page, email: string): Promise<MailMessage | null> {
  for (let attempt = 1; attempt <= 2; attempt++) {
    const clickedAt = Date.now();
    const response = page.waitForResponse((r) => r.url().includes("/public/otp/send") && r.request().method() === "POST");
    await page.getByRole("button", { name: /^(Send me a code|Resend code)$/ }).click();
    const reply = await response;
    if (reply.status() !== 429) {
      const body = (await reply.json().catch(() => ({}))) as { trusted?: boolean };
      if (body.trusted) return null;
      return latestMail({ to: email, subjectIncludes: "verification code", sinceMs: clickedAt });
    }
    await page.waitForTimeout(61_000);
  }
  throw new Error("Verification code still in cooldown");
}

/** E-mail code, then the demo form (name, phone, experience, qualification, resume, declaration). */
export async function verifyAndFill(
  page: Page,
  c: { name: string; email: string; phone: string },
  opts: { fast?: boolean } = {},
): Promise<void> {
  await openApplyFor(page, c.email);
  const mail = await sendCode(page, c.email);
  if (mail) {
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
  }
  const handedOutAt = Date.now();
  await fillForm(page, c);
  // G07: a submit under 8 seconds after the form was handed out is refused. A normal candidate takes longer.
  if (!opts.fast) await page.waitForTimeout(Math.max(0, 9_000 - (Date.now() - handedOutAt)));
}

export async function fillForm(page: Page, c: { name: string; phone: string }): Promise<void> {
  await page.getByLabel(/^Full name/).fill(c.name);
  await page.getByLabel(/^Phone/).fill(c.phone);
  await page.getByLabel(/Total work experience/).fill("3");
  await page.getByLabel(/Notice period/).fill("30");
  await page.getByLabel(/Highest qualification/).selectOption({ label: "Chartered Accountant" });
  await page.getByRole("group", { name: /^Resume/ }).locator("input[type=file]").setInputFiles({
    name: "resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4\n%%EOF\n"),
  });
  await page.getByRole("checkbox", { name: /I declare that the information/ }).check();
  await expect(page.getByText("Uploaded resume.pdf").first()).toBeVisible({ timeout: 30_000 });
}

/** Review, then submit. Returns the submit time. */
export async function reviewAndSubmit(page: Page): Promise<number> {
  await page.getByRole("button", { name: "Review your application", exact: true }).click();
  await expect(page.getByRole("button", { name: "Submit application", exact: true })).toBeVisible({ timeout: 20_000 });
  const at = Date.now();
  await page.getByRole("button", { name: "Submit application", exact: true }).click();
  return at;
}

/** Full application; returns the application number and the status-link path from the confirmation mail. */
export async function applyFully(page: Page, c: { name: string; email: string; phone: string }): Promise<{ number: string; statusPath: string }> {
  await verifyAndFill(page, c);
  const submittedAt = await reviewAndSubmit(page);
  const shown = page.getByText(/VDTC-[A-Z]+-\d{4}-\d{4}/).first();
  await expect(shown).toBeVisible({ timeout: 30_000 });
  const number = (await shown.innerText()).match(/VDTC-[A-Z]+-\d{4}-\d{4}/)?.[0];
  expect(number, "application number on the confirmation screen").toBeTruthy();
  const confirmation = await latestMail({ to: c.email, subjectIncludes: "", sinceMs: submittedAt }, 30_000);
  return { number: number ?? "", statusPath: statusPathFrom(confirmation) };
}

// C2 (part 3): a candidate applies to the published VDTC job on a phone viewport (new browser context,
// no session). The e-mail code is read from the file transport; the application number must be
// VDTC-AUD-<yyyy>-0001 (D06). The status page is opened from the confirmation mail's link and must not
// show scores, panel names or notes (text assertions).
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { openPath } from "../../support/nav";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { rememberCandidateDevice } from "../../support/candidate";
import { latestMail, otpFrom, statusPathFrom, type MailMessage } from "../../support/mail";
import { readState, requireState, saveState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

/**
 * Clicks "Send me a code" and returns the mail with the new code. A send inside the resend cooldown (60 s,
 * 429 OTP_RESEND_TOO_SOON) is refused: wait the cooldown out and send again, so the code read is always the
 * newest one (an older code expires after 10 minutes and a new send replaces it).
 */
async function sendCode(page: Page): Promise<MailMessage> {
  for (let attempt = 1; attempt <= 3; attempt++) {
    const clickedAt = Date.now();
    const response = page.waitForResponse((r) => r.url().includes("/public/otp/send") && r.request().method() === "POST");
    // The button reads "Resend code" once a code has been asked for in this visit.
    await page.getByRole("button", { name: /^(Send me a code|Resend code)$/ }).click();
    if ((await response).status() !== 429) {
      return latestMail({ to: CANDIDATE.email, subjectIncludes: "", sinceMs: clickedAt });
    }
    await page.waitForTimeout(61_000);
  }
  throw new Error("The verification code was still in its resend cooldown after three tries");
}

async function openApplyPage(page: Page): Promise<void> {
  await openPath(page, requireState("jobSlugPath"));
  await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
  await expect(page.getByRole("textbox", { name: /^Email address/ })).toBeVisible();
}

/** E-mail code, then the form (details, knockout, years, resume, declaration). Stops before Review. */
async function verifyAndFill(page: Page): Promise<void> {
  await page.getByRole("textbox", { name: /^Email address/ }).fill(CANDIDATE.email);
  const mail = await sendCode(page);
  await page.getByLabel("6-digit code").fill(otpFrom(mail));
  await page.getByRole("button", { name: "Verify", exact: true }).click();

  await page.getByLabel(/^Full name/).fill(CANDIDATE.name);
  await page.getByLabel(/^Phone/).fill(CANDIDATE.phone);
  // The knockout is a Yes/No radio group; its name is the question text.
  await page.getByRole("group", { name: /registered articled trainee/ }).getByRole("radio", { name: "Yes", exact: true }).check();
  await page.getByLabel(/Years of audit or accounts experience/).fill("1");
  await page.getByRole("group", { name: /^Resume/ }).locator("input[type=file]").setInputFiles({
    name: "resume.pdf",
    mimeType: "application/pdf",
    // A real one-page PDF: the interview-day Resumes PDF skips files it cannot merge.
    buffer: readFileSync(RESUME_PDF),
  });
  await page.getByRole("checkbox", { name: /I declare that the information/ }).check();
  // The resume uploads in the background: wait for its confirmation before the review step checks the form.
  await expect(page.getByText("Uploaded resume.pdf").first()).toBeVisible({ timeout: 30_000 });
}

const COMPANY = "vdtc";
const JOB_TITLE = "Audit Associate (Articleship)";
const RESUME_PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));
// One address per run: the server allows 5 codes per e-mail per hour, and repeated runs would use that up.
const CANDIDATE = {
  name: "Priya Sharma",
  email: `priya.sharma.${Date.now().toString(36)}@example.com`,
  phone: "9820012345",
};

test.use({ viewport: { width: 390, height: 844 } });
test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("VDTC candidate applies on a phone", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("candidate opens the published job from the careers page and reaches the apply form", async ({ page }) => {
    await openPath(page, `/careers/${COMPANY}`);
    await page.getByRole("link", { name: JOB_TITLE, exact: true }).first().click();
    await expect(page).toHaveURL(/\/careers\/vdtc\/jobs\/[^/]+$/);
    saveState({ jobSlugPath: new URL(page.url()).pathname });
    await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
    await expect(page).toHaveURL(/\/apply$/);
    await expect(page.getByRole("textbox", { name: /^Email address/ })).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("candidate verifies the e-mail with the code and fills the form", async ({ page }) => {
    await openApplyPage(page);
    await verifyAndFill(page);
    await page.getByRole("button", { name: "Review your application", exact: true }).click();
    await expect(page.getByText("Please read your answers once more").first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(CANDIDATE.name).first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("candidate submits and gets the VDTC application number", async ({ page }) => {
    // A new browser context: the candidate verifies again and fills the form again (nothing is kept between visits).
    await openApplyPage(page);
    await verifyAndFill(page);
    await page.getByRole("button", { name: "Review your application", exact: true }).click();
    await expect(page.getByRole("button", { name: "Submit application", exact: true })).toBeVisible({ timeout: 20_000 });
    const submittedAt = Date.now();
    await page.getByRole("button", { name: "Submit application", exact: true }).click();

    const year = new Date().getFullYear();
    await expect(page.getByText(new RegExp(`VDTC-AUD-${year}-0001`)).first()).toBeVisible({ timeout: 30_000 });
    saveState({ applicationNumber: `VDTC-AUD-${year}-0001`, candidateEmail: CANDIDATE.email });

    const confirmation = await latestMail({ to: CANDIDATE.email, subjectIncludes: "", sinceMs: submittedAt }, 30_000);
    saveState({ candidateStatusPath: statusPathFrom(confirmation) });
    await expectNoIsoTimestamps(page);
  });

  test("candidate opens the status link and sees no scores, panel or notes", async ({ page }) => {
    // The page sends its own code when it opens: read the mail that send wrote (or the newest code inside the cooldown).
    const sentAt = Date.now();
    const sent = page.waitForResponse((r) => r.url().includes("/public/otp/send") && r.request().method() === "POST");
    await openPath(page, requireState("candidateStatusPath"));
    await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    const status = (await sent).status();
    const mail = await latestMail({
      to: requireState("candidateEmail"),
      subjectIncludes: "verification code",
      sinceMs: status === 429 ? Date.now() - 10 * 60_000 : sentAt,
    });
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
    await expect(page.getByText(requireState("applicationNumber")).first()).toBeVisible({ timeout: 20_000 });
    await rememberCandidateDevice(page);
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "notes", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    expect(readState().applicationNumber).toBeTruthy();
    await expectNoIsoTimestamps(page);
  });
});

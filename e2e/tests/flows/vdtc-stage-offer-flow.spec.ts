// C2 (part 6): documents, the interview-day Resumes print check, and the offer for the VDTC applicant.
// Named after vdtc-stage-interviews so Playwright (alphabetical, one worker) runs it after the interview stage.
// The candidate is Qualified (8 out of 10), so the hiring manager may ask for documents (checklist of the job).
import { fileURLToPath } from "node:url";
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { latestMail, otpFrom } from "../../support/mail";
import { requireState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const CANDIDATE_NAME = "Priya Sharma";
const PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));
const DUE_DATE = "31-01-2027";
const ITEMS = ["Aadhaar card", "Last salary slip or offer letter"];

test.describe.configure({ mode: "serial", timeout: 240_000 });

/** The candidate's status page after the e-mail code (a fresh browser context each time). */
async function openCandidateStatus(page: Page): Promise<void> {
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
}

/** Opens the applicant's side panel from the Applicants list (the list keeps ?open=<application id>). */
async function openApplicant(page: Page): Promise<void> {
  await openPath(page, `/c/vdtc/applicants`);
  await page.getByRole("gridcell", { name: CANDIDATE_NAME, exact: true }).first().click();
  await expect(page).toHaveURL(/\/c\/vdtc\/applicants\?open=[^&]+/, { timeout: 20_000 });
}

test.describe("VDTC documents, interview-day print and offer", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("hiring manager requests the job's documents from the qualified applicant", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("button", { name: "Request documents", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("heading", { name: "Request documents" })).toBeVisible();
    await dialog.getByLabel(/^Last day to upload/).fill(DUE_DATE);
    await dialog.getByRole("button", { name: "Send request", exact: true }).click();
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("Waiting for the candidate").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("the interview day sheet prints the merged Resumes PDF through its viewer", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Decisions/ }).click();
    await page.getByRole("link", { name: "Open the interview packet" }).click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    await page.getByRole("link", { name: "Interview day" }).click();
    await expect(page).toHaveURL(/\/interviews\/day\/[^/]+$/);
    await page.getByRole("button", { name: "Resumes PDF", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Resumes for the day" });
    await expect(dialog).toBeVisible();
    // The merged PDF renders in the sandboxed viewer; a failure shows an error instead of the frame.
    const viewer = dialog.locator("iframe").first();
    await expect(viewer).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByText(/could not be (loaded|shown)|Could not load/i)).toHaveCount(0);
    await expect(dialog.getByRole("button", { name: /^Print$/ })).toBeEnabled({ timeout: 60_000 });
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expectNoIsoTimestamps(page);
  });

  test("candidate uploads both documents and submits them on the status page", async ({ page }) => {
    await openCandidateStatus(page);
    await expect(page.getByRole("heading", { name: "Your documents" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/Please upload by 31-01-2027/)).toBeVisible();
    const inputs = page.locator('input[type="file"]');
    await expect(inputs).toHaveCount(ITEMS.length, { timeout: 20_000 });
    for (let i = 0; i < ITEMS.length; i += 1) {
      await inputs.nth(i).setInputFiles(PDF);
      // After one file the control offers "Add another file" for that item (FileControl labels).
      await expect(page.getByRole("button", { name: `Add another file for ${ITEMS[i]}`, exact: true })).toBeVisible({
        timeout: 30_000,
      });
    }
    await page.getByRole("button", { name: "Submit documents", exact: true }).click();
    await expect(page.getByText(/Submitted|submitted|Thank you/).first()).toBeVisible({ timeout: 30_000 });

    // The candidate sees neither scores nor panel names on this page.
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager verifies each uploaded document", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Documents/ }).click();
    await expect(page.getByText("Submitted, to check").first()).toBeVisible({ timeout: 20_000 });
    for (const item of ITEMS) {
      await page.getByRole("button", { name: `Verify ${item}`, exact: true }).click();
    }
    await expect(page.getByText("All verified").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager previews and releases the offer letter", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /^Offer/ }).click();
    await page.getByRole("button", { name: "Release offer letter", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Release offer letter" });
    await dialog.getByLabel(/^Designation/).fill("Articled Assistant");
    await dialog.getByLabel(/^Joining date/).fill("01-02-2027");
    await dialog.getByLabel(/^Accept by/).fill("31-12-2026");
    await dialog.getByRole("button", { name: "Preview", exact: true }).click();
    await expect(dialog.getByLabel("Letter preview")).toBeVisible({ timeout: 60_000 });
    await dialog.getByRole("button", { name: "Release letter", exact: true }).click();

    // The confirmation names the candidate before the letter goes out.
    const confirm = page.getByRole("dialog", { name: "Release the offer letter" });
    await expect(confirm.getByText(CANDIDATE_NAME)).toBeVisible();
    await confirm.getByRole("button", { name: "Release letter", exact: true }).click();
    await expect(dialog).toHaveCount(0, { timeout: 60_000 });
    await expect(page.getByText("Released, awaiting answer").first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/VDTC\/HR\/OL\/[^\s]+\/0001/).first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("candidate accepts the offer with the typed name and sees Accepted", async ({ page }) => {
    await openCandidateStatus(page);
    await expect(page.getByRole("heading", { name: "Your offer letter" })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("checkbox", { name: "I accept this offer" }).check();
    await page.getByLabel("Type your full name").fill(CANDIDATE_NAME);
    await page.getByRole("button", { name: "Accept offer", exact: true }).click();
    await expect(page.getByText(/You have accepted|Accepted/).first()).toBeVisible({ timeout: 20_000 });
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    await expectNoIsoTimestamps(page);
  });

  test("applicant shows Hired and the hiring record opens", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openApplicant(page);
    await expect(page.getByText("Hired").first()).toBeVisible({ timeout: 30_000 });
    await page.getByRole("tab", { name: /^Offer/ }).click();
    await page.getByRole("button", { name: "Hiring record", exact: true }).click();
    await expect(page.getByTitle(`Hiring record of ${CANDIDATE_NAME}`).or(page.getByText(`Hiring record of ${CANDIDATE_NAME}`)).first()).toBeVisible({
      timeout: 60_000,
    });
    await expectNoIsoTimestamps(page);
  });
});

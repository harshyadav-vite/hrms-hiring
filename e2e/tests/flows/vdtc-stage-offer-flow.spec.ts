// C2 (part 6): documents, the interview-day Resumes print check, and the offer for the VDTC applicant.
// Named after vdtc-stage-interviews so Playwright (alphabetical, one worker) runs it after the interview stage.
// The candidate is Qualified (8 out of 10), so the hiring manager may ask for documents (checklist of the job).
import { fileURLToPath } from "node:url";
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { openCandidateStatus } from "../../support/candidate";
import { requireState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const CANDIDATE_NAME = "Priya Sharma";
const PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));
const DUE_DATE = "31-01-2027";
const ITEMS = ["Aadhaar card", "Last salary slip or offer letter"];

test.describe.configure({ mode: "serial", timeout: 240_000 });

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
    // A rerun on the same database finds the request already sent (the applicant is past the Interview stage and the button is disabled).
    const request = page.getByRole("button", { name: "Request documents", exact: true });
    if (!(await request.isEnabled({ timeout: 10_000 }).catch(() => false))) {
      await page.getByRole("tab", { name: /Documents/ }).click();
      await expect(page.getByText(/Waiting for the candidate|Submitted|Verified/).first()).toBeVisible({ timeout: 20_000 });
      return;
    }
    await request.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("heading", { name: "Request documents" })).toBeVisible();
    await dialog.getByLabel(/^Last day to upload/).fill(DUE_DATE);
    await dialog.getByRole("button", { name: "Send request", exact: true }).click();
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await page.getByRole("tab", { name: /Documents/ }).click();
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
    // The print actions (Print batch, Resumes PDF) sit on the day's Test scores screen.
    await page.getByRole("link", { name: "Test scores", exact: true }).click();
    await expect(page).toHaveURL(/\/interviews\/day\/[^/]+\/scores$/);
    await page.getByRole("button", { name: "Resumes PDF", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Resumes for the day" });
    await expect(dialog).toBeVisible();
    // The merged PDF renders as page images in the viewer; a failure shows an alert instead.
    await expect(dialog.getByRole("img", { name: /^Page 1 of \d+$/ })).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByText(/could not be opened|could not be (loaded|shown)|Could not load/i)).toHaveCount(0);
    const print = dialog.getByRole("button", { name: /^Print$/ });
    await expect(print).toBeEnabled({ timeout: 60_000 });
    // Print sends the bytes already loaded to a hidden frame (BUG-U33-05 fixed: no cross-origin error from print()).
    await print.click();
    await expect(page.locator('iframe[aria-hidden="true"]')).toHaveCount(1, { timeout: 20_000 });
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
      // After one file the control offers "Replace file" (one file allowed) or "Add another file" (FileControl labels).
      await expect(page.getByRole("button", { name: new RegExp(`^(Replace file|Add another file) for ${ITEMS[i]}$`) })).toBeVisible({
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
    await expect(page.getByText(/Submitted, to check|Documents verified/).first()).toBeVisible({ timeout: 20_000 });
    for (const item of ITEMS) {
      // A rerun on the same database finds the item verified already (no Verify button).
      const verify = page.getByRole("button", { name: `Verify ${item}`, exact: true });
      if (await verify.isVisible()) await verify.click();
    }
    await expect(page.getByRole("list", { name: "Requested documents" }).getByText("Verified", { exact: true })).toHaveCount(ITEMS.length, {
      timeout: 20_000,
    });
    // Every required item is verified: the request itself is Verified and locked for the candidate.
    await expect(page.getByText(/Documents verified\. The set is locked/)).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager previews and releases the offer letter", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /^Offer/ }).click();
    // A rerun on the same database finds the letter released already (the release button is then gone).
    const release = page.getByRole("button", { name: "Release offer letter", exact: true });
    const canRelease = await release.waitFor({ state: "visible", timeout: 8_000 }).then(() => true, () => false);
    if (!canRelease) {
      await expect(page.getByText("Released, awaiting answer").first()).toBeVisible({ timeout: 10_000 });
      return;
    }
    await release.click();
    const dialog = page.getByRole("dialog", { name: "Release offer letter" });
    await dialog.getByLabel(/^Designation/).fill("Articled Assistant");
    await dialog.getByLabel(/^Joining date/).fill("01-02-2027");
    await dialog.getByLabel(/^Accept by/).fill("31-12-2026");
    await dialog.getByRole("button", { name: "Preview", exact: true }).click();
    // The first preview converts the letter to PDF (LibreOffice cold start: about 70 s on this machine).
    await expect(dialog.getByLabel("Letter preview", { exact: true })).toBeVisible({ timeout: 150_000 });
    await dialog.getByRole("button", { name: "Release letter", exact: true }).click();

    // The confirmation names the candidate before the letter goes out.
    const confirm = page.getByRole("alertdialog", { name: "Release the offer letter" });
    await expect(confirm.getByText(CANDIDATE_NAME)).toBeVisible();
    await confirm.getByRole("button", { name: "Release letter", exact: true }).click();
    // Releasing converts the letter to PDF again (up to about a minute on this machine).
    await expect(dialog).toHaveCount(0, { timeout: 150_000 });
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
    // The hiring record is made in the background (a PDF conversion): "The hiring record is being made." shows until
    // it is ready, so reload the panel until its button appears.
    const recordButton = page.getByRole("button", { name: "Hiring record", exact: true });
    await expect(async () => {
      if (!(await recordButton.isVisible())) {
        await page.reload();
        await page.getByRole("tab", { name: /^Offer/ }).click();
      }
      await expect(recordButton).toBeVisible({ timeout: 10_000 });
    }).toPass({ timeout: 200_000, intervals: [5_000] });
    await recordButton.click();
    await expect(page.getByTitle(`Hiring record of ${CANDIDATE_NAME}`).or(page.getByText(`Hiring record of ${CANDIDATE_NAME}`)).first()).toBeVisible({
      timeout: 60_000,
    });
    await expectNoIsoTimestamps(page);
  });
});

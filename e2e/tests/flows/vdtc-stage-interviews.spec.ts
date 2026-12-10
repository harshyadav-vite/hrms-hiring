// C2 (part 5): the interview stage for the VDTC applicant. The candidate confirms the slot on the status page
// (after the e-mail code), the hiring manager marks attendance on the interview day and enters the test score,
// and a panel member records a Qualified decision (8 out of 10) with the panel present (H12).
// Runs after the screening spec (names sort after "vdtc-screening").
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { latestMail, otpFrom } from "../../support/mail";
import { requireState, saveState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const CANDIDATE_NAME = "Priya Sharma";

test.describe.configure({ mode: "serial", timeout: 240_000 });

/** The applicant's page, opened from the Applicants list by the candidate's name. */
async function openApplicant(page: Page): Promise<void> {
  await openPath(page, `/c/vdtc/applicants`);
  // Rows open on click (the name is a cell, not a link).
  await page.getByRole("gridcell", { name: CANDIDATE_NAME, exact: true }).first().click();
  // The applicant opens in a side panel: the list keeps its path and adds ?open=<application id>.
  await expect(page).toHaveURL(/\/c\/vdtc\/applicants\?open=[^&]+/, { timeout: 20_000 });
}

/** The applicant panel's path and query, so later tests reopen the same applicant. */
function applicantLocation(page: Page): string {
  const url = new URL(page.url());
  return `${url.pathname}${url.search}`;
}

test.describe("VDTC interview stage", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("candidate confirms the interview on the status page", async ({ page }) => {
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

    await expect(page.getByRole("heading", { name: /Your interview/ })).toBeVisible({ timeout: 20_000 });
    // A rerun on the same database finds the slot already confirmed: accept that state.
    const confirm = page.getByRole("button", { name: "Confirm", exact: true });
    if (await confirm.count()) await confirm.click();
    await expect(page.getByText(/You have confirmed this interview|Confirmed/).first()).toBeVisible({ timeout: 20_000 });

    // The candidate never sees scores, panel names or notes (text assertions).
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager marks the candidate present on the interview day", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openApplicant(page);
    saveState({ applicantPath: applicantLocation(page) });
    await page.getByRole("tab", { name: /Decisions/ }).click();
    await page.getByRole("link", { name: "Open the interview packet" }).click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    // The packet's breadcrumb leads to the interview day, where attendance is marked.
    await page.getByRole("link", { name: "Interview day" }).click();
    await expect(page).toHaveURL(/\/interviews\/day\/[^/]+$/);
    const attendance = page.getByRole("group", { name: `Attendance of ${CANDIDATE_NAME}` });
    await attendance.getByRole("button", { name: "Present", exact: true }).click();
    await expect(attendance.getByRole("button", { name: "Present", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager enters the test score 7.5", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Test score/ }).click();
    await page.getByRole("button", { name: /^(Enter score|Correct score)$/ }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(/^Marks \(out of/).fill("7.5");
    const set = dialog.getByLabel("Test set used");
    if (await set.count()) await set.selectOption({ index: 1 });
    await dialog.getByRole("button", { name: /^Save score$/ }).click();
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("7.5").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("a panel member records Qualified 8 out of 10 with the panel present", async ({ page }) => {
    await signInAs(page, "vdtc.panel1");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Decisions/ }).click();
    await page.getByRole("link", { name: "Open the interview packet" }).click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    await page.getByRole("radio", { name: "Qualified", exact: true }).check();
    await page.getByLabel(/^Score \(out of 10\)/).fill("8");
    await page.getByRole("button", { name: "Save decision", exact: true }).click();
    await expect(page.getByText("Qualified").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });
});

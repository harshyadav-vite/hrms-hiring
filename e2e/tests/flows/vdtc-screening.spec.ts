// C2 (part 4): the recruiter screens the applicant on the job board (Applied, Screening, Shortlisted) and
// schedules one interview in bulk from the Applicants list. Runs after the candidate applied (vdtc-recruit-apply).
// Moves go through each card's Actions menu (the keyboard and screen-reader route to the same dialog as the drag).
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { requireState, saveState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const COMPANY = "vdtc";
const INTERVIEW_DATE = "15-01-2027";

/** A board column: the section whose heading (level 2) starts with the stage label. */
function boardColumn(page: Page, label: string) {
  return page.locator("section").filter({ has: page.getByRole("heading", { level: 2, name: new RegExp(`^${label}`) }) });
}

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("VDTC screening and bulk scheduling", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("recruiter moves the applicant to Screening and then Shortlisted on the board", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    const number = requireState("applicationNumber");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/board`);
    // Wait for the board to load (count() does not wait): the card is on it in some column.
    await expect(page.getByRole("button", { name: `Actions for ${number}` })).toBeVisible({ timeout: 20_000 });

    for (const target of ["Screening", "Shortlisted"]) {
      // A rerun on the same database finds the card in the target column already: nothing to move.
      const inTarget = boardColumn(page, target).getByText(number);
      if ((await inTarget.count()) > 0) continue;
      await page.getByRole("button", { name: `Actions for ${number}` }).click();
      // The menu item moves the card at once (no dialog): wait for it in the target column.
      await page.getByRole("menuitem", { name: `Move to ${target}` }).click();
      await expect(inTarget.first()).toBeVisible({ timeout: 20_000 });
    }
    await expectNoIsoTimestamps(page);
  });

  test("recruiter schedules one interview for the shortlisted applicant in bulk", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    const number = requireState("applicationNumber");
    await openPath(page, `/c/${COMPANY}/applicants`);
    await page.getByRole("checkbox", { name: `Select application ${number}` }).check();
    await page.getByRole("button", { name: "Schedule interview", exact: true }).click();

    const dialog = page.getByRole("dialog", { name: /Schedule interviews for 1 applicant/ });
    await expect(dialog).toBeVisible();
    // The round list comes from the job's Panel tab ("Interview" by default); the first option is a placeholder.
    await dialog.getByLabel(/^Round/).selectOption({ label: "Interview" });
    await dialog.getByLabel(/^Date/).fill(INTERVIEW_DATE);
    await dialog.getByLabel(/^Venue/).fill("VDTC office, conference room 2");
    await dialog.getByLabel(/^First slot/).fill("10:00 AM");
    await dialog.getByLabel(/^Gap between slots \(minutes\)/).fill("30");
    await dialog.getByRole("button", { name: /^Send 1 invitation/ }).click();

    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText(/invitation/i).first()).toBeVisible({ timeout: 20_000 });
    saveState({ interviewDate: INTERVIEW_DATE });
    await expectNoIsoTimestamps(page);
  });
});

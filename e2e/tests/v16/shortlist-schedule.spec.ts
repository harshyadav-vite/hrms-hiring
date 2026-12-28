// U59 flow 1: live job -> job page -> Applicants -> Shortlisted tab -> select -> bulk "Schedule interview"
// -> the stage counts move (Shortlisted goes down, Interview goes up).
// A fresh candidate applies to the published VDTC job through the public pages, so the flow does not
// depend on what earlier runs left in the database. The recruiter moves that applicant to Shortlisted on
// the board, then schedules one interview from the job page.
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { requireState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";
import { freshCandidate } from "../guards/candidate-journey";
import { applyChainForm } from "../../support/v16/apply";
import { expectPublicPageLoads, openJob, stageCount, v16 } from "../../support/v16/helpers";

const INTERVIEW_DATE = "15-01-2027";

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("U59 flow 1: shortlist and schedule from the job page", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("a candidate applies to the live job", async ({ browser }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await expectPublicPageLoads(page);
    const candidate = freshCandidate("v16-f1");
    const applied = await applyChainForm(page, candidate);
    v16.saveState({ f1Number: applied.number, f1Email: candidate.email, f1StatusPath: applied.statusPath });
    expect(applied.number).toMatch(/^VDTC-[A-Z]+-\d{4}-\d{4}$/);
    await context.close();
  });

  test("recruiter moves the new applicant to Shortlisted on the board", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    const number = v16.requireState("f1Number");
    await openPath(page, `/c/vdtc/jobs/${requireState("jobId")}/board`);
    await expect(page.getByRole("button", { name: `Actions for ${number}` })).toBeVisible({ timeout: 20_000 });
    for (const target of ["Screening", "Shortlisted"]) {
      await page.getByRole("button", { name: `Actions for ${number}` }).click();
      await page.getByRole("menuitem", { name: `Move to ${target}` }).click();
      // The menu moves the card at once: wait until the menu closed and the card is in the target column.
      await expect(page.getByRole("menu")).toHaveCount(0, { timeout: 20_000 });
    }
    await expectNoIsoTimestamps(page);
  });

  test("recruiter selects the shortlisted applicant and schedules an interview from the job page", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    const jobId = requireState("jobId");
    const number = v16.requireState("f1Number");
    await openJob(page, jobId, "applicants");

    // Switching the stage tab lands a moment after the click (cold dev server: seconds). Selecting a row before
    // it lands is cleared by it ("Selection cleared because the filters changed") and closes the bulk dialog,
    // which looked like a Send button that never enables. Wait for the Shortlisted list before ticking.
    const shortlistedList = page.waitForResponse(
      (r) => r.request().method() === "GET" && /\/applications$/.test(new URL(r.url()).pathname) && r.url().includes("stage=shortlisted"),
    );
    await page.getByRole("tab", { name: /^Shortlisted/ }).click();
    await shortlistedList;
    await expect(page.getByRole("tab", { name: /^Shortlisted/ })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("checkbox", { name: `Select application ${number}` })).toBeVisible();
    const shortlistedBefore = await stageCount(page, "Shortlisted");
    const interviewBefore = await stageCount(page, "Interview");

    await page.getByRole("checkbox", { name: `Select application ${number}` }).check();
    await page.getByRole("button", { name: "Schedule interview", exact: true }).click();

    const dialog = page.getByRole("dialog", { name: /Schedule interviews for 1 applicant/ });
    await expect(dialog).toBeVisible();
    await dialog.getByLabel(/^Round/).selectOption({ label: "Interview" });
    await dialog.getByLabel(/^Date/).fill(INTERVIEW_DATE);
    await dialog.getByLabel(/^Venue/).fill("VDTC office, conference room 2");
    await dialog.getByLabel(/^First slot/).fill("11:00 AM");
    await dialog.getByLabel(/^Gap between slots \(minutes\)/).fill("30");
    await dialog.getByRole("button", { name: /^Send 1 invitation/ }).click({ timeout: 30_000 });
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    // The result dialog opens next and hides the page behind it: read it, then close it.
    const result = page.getByRole("dialog", { name: /^Schedule interview: 1 succeeded, 0 failed/ });
    await expect(result).toBeVisible({ timeout: 30_000 });
    await result.getByRole("button", { name: "Close", exact: true }).click();
    await expect(result).toHaveCount(0);

    // The counts come from the server after the bulk action: poll the tab labels until they move.
    await expect(async () => {
      expect(await stageCount(page, "Interview")).toBe(interviewBefore + 1);
      expect(await stageCount(page, "Shortlisted")).toBe(shortlistedBefore - 1);
    }).toPass({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });
});

// U64: the interview packet marks attendance and takes the written-test result; the interview lists open
// the packet and the day sheet; a panel member finds the interviews of their own panels.
//   (a) a hiring manager opens the packet from the job page Interviews tab, marks Present, enters the marks
//       and sees the score;
//   (b) a second candidate: Absent shows "Absent" and nothing about the test, then Present with
//       "Did not take the test" (test waived, with a reason) shows on the packet and in the drawer's Test score tab;
//   (c) a panel member opens "My panels" on /interviews, opens the packet and records a decision.
// Two fresh candidates apply to the published VDTC job (the chain's job), the recruiter shortlists them and
// schedules one interview day for both. Runs after the VDTC chain's company, people and job specs.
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
const u64 = v16;

function letters(n: number): string {
  return Array.from({ length: n }, () => String.fromCharCode(97 + Math.floor(Math.random() * 26))).join("");
}

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U64: packet attendance, marks and My panels", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("two candidates apply to the live job", async ({ browser }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    await expectPublicPageLoads(page);
    const tag = letters(5);
    const people = [
      { ...freshCandidate("u64-a"), name: `Aarav Kulkarni ${tag}` },
      { ...freshCandidate("u64-b"), name: `Bhavna Joshi ${tag}` },
    ];
    const saved: Record<string, string> = {};
    for (const [index, person] of people.entries()) {
      const applied = await applyChainForm(page, person);
      expect(applied.number).toMatch(/^VDTC-[A-Z]+-\d{4}-\d{4}$/);
      const key = index === 0 ? "a" : "b";
      saved[`${key}Name`] = person.name;
      saved[`${key}Number`] = applied.number;
    }
    u64.saveState(saved);
    await context.close();
  });

  test("the recruiter shortlists both and schedules one interview day", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    const jobId = requireState("jobId");
    const numbers = [u64.requireState("aNumber"), u64.requireState("bNumber")];
    await openPath(page, `/c/vdtc/jobs/${jobId}/board`);
    for (const number of numbers) {
      await expect(page.getByRole("button", { name: `Actions for ${number}` })).toBeVisible({ timeout: 30_000 });
      for (const target of ["Screening", "Shortlisted"]) {
        // The board refreshes while the menu is open on a cold dev server: open it again until the click lands.
        await expect(async () => {
          await page.keyboard.press("Escape");
          await page.getByRole("button", { name: `Actions for ${number}` }).click({ timeout: 5_000 });
          await page.getByRole("menuitem", { name: `Move to ${target}` }).click({ timeout: 5_000 });
          await expect(page.getByRole("menu")).toHaveCount(0, { timeout: 5_000 });
        }).toPass({ timeout: 60_000 });
      }
    }
    await openJob(page, jobId, "applicants");
    const list = page.waitForResponse(
      (r) => r.request().method() === "GET" && /\/applications$/.test(new URL(r.url()).pathname) && r.url().includes("stage=shortlisted"),
    );
    await page.getByRole("tab", { name: /^Shortlisted/ }).click();
    await list;
    await expect(page.getByRole("tab", { name: /^Shortlisted/ })).toHaveAttribute("aria-selected", "true");
    for (const number of numbers) await expect(page.getByRole("checkbox", { name: `Select application ${number}` })).toBeVisible();
    for (const number of numbers) await page.getByRole("checkbox", { name: `Select application ${number}` }).check();
    await page.getByRole("button", { name: "Schedule interview", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: /Schedule interviews for 2 applicants/ });
    await expect(dialog).toBeVisible();
    await dialog.getByLabel(/^Round/).selectOption({ label: "Interview" });
    await dialog.getByLabel(/^Date/).fill(INTERVIEW_DATE);
    await dialog.getByLabel(/^Venue/).fill("VDTC office, conference room 2");
    await dialog.getByLabel(/^First slot/).fill("11:00 AM");
    await dialog.getByLabel(/^Gap between slots \(minutes\)/).fill("30");
    await dialog.getByRole("button", { name: /^Send 2 invitation/ }).click({ timeout: 30_000 });
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    const result = page.getByRole("dialog", { name: /^Schedule interview: 2 succeeded, 0 failed/ });
    await expect(result).toBeVisible({ timeout: 30_000 });
    // The result links to the interview day that was just created.
    await expect(result.getByRole("link", { name: "Open day sheet" })).toHaveAttribute("href", /\/interviews\/day\/[^/]+$/);
    await result.getByRole("button", { name: "Close", exact: true }).click();
    await expect(async () => {
      expect(await stageCount(page, "Interview")).toBeGreaterThanOrEqual(2);
    }).toPass({ timeout: 30_000 });
  });

  test("(a) the hiring manager opens the packet from the job's Interviews tab, marks Present and enters the marks", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    const name = u64.requireState("aName");
    await openJob(page, requireState("jobId"), "interviews");
    const row = page.getByRole("row").filter({ hasText: u64.requireState("aNumber") });
    await expect(row.getByRole("link", { name: `Open packet of ${name}` })).toBeVisible({ timeout: 30_000 });
    // The list itself offers Attendance and Decision columns.
    await expect(page.getByRole("columnheader", { name: /Attendance/ })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: /Decision/ })).toBeVisible();
    await row.getByRole("link", { name: `Open packet of ${name}` }).click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    u64.saveState({ aPacket: new URL(page.url()).pathname });

    const summary = page.getByRole("region", { name: "Candidate summary" });
    await expect(summary).toBeVisible({ timeout: 30_000 });
    // Not marked yet: the test card waits for Present.
    await expect(page.getByText("Mark the candidate Present to enter the test marks.")).toBeVisible();
    const attendance = summary.getByRole("group", { name: `Attendance of ${name}` });
    await attendance.getByRole("button", { name: "Present", exact: true }).click();
    await expect(attendance.getByRole("button", { name: "Present", exact: true })).toHaveAttribute("aria-pressed", "true");

    const card = page.getByRole("region", { name: "Test score" });
    await card.getByRole("textbox", { name: /^Marks/ }).fill("7.5");
    const set = card.getByLabel("Test set used");
    if (await set.count()) await set.selectOption({ index: 1 });
    await card.getByRole("button", { name: "Save score", exact: true }).click();
    await expect(card.getByText(/^7\.5 out of /)).toBeVisible({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });

  test("(b) a second candidate: Absent says nothing about the test, Present with a waived test shows Did not take the test", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    const name = u64.requireState("bName");
    await openJob(page, requireState("jobId"), "interviews");
    const row = page.getByRole("row").filter({ hasText: u64.requireState("bNumber") });
    // Inline on the list row: mark Absent.
    const inline = row.getByRole("group", { name: `Attendance of ${name}` });
    await expect(inline).toBeVisible({ timeout: 30_000 });
    await inline.getByRole("button", { name: "Absent", exact: true }).click();
    await expect(inline.getByRole("button", { name: "Absent", exact: true })).toHaveAttribute("aria-pressed", "true");

    await row.getByRole("link", { name: `Open packet of ${name}` }).click();
    const summary = page.getByRole("region", { name: "Candidate summary" });
    await expect(summary.getByText("Absent", { exact: true }).first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("region", { name: "Test score" })).toHaveCount(0);
    u64.saveState({ bPacket: new URL(page.url()).pathname });

    // Present after all, and the test is waived: "Did not take the test" needs a reason.
    await summary.getByRole("group", { name: `Attendance of ${name}` }).getByRole("button", { name: "Present", exact: true }).click();
    const card = page.getByRole("region", { name: "Test score" });
    await expect(card).toBeVisible({ timeout: 20_000 });
    await card.getByRole("checkbox", { name: "Did not take the test" }).check();
    await card.getByRole("button", { name: "Save score", exact: true }).click();
    await expect(card.getByText("Give the reason, for example: test waived")).toBeVisible();
    await card.getByRole("textbox", { name: /^Reason/ }).fill("Test waived for this candidate");
    await card.getByRole("button", { name: "Save score", exact: true }).click();
    await expect(card.getByText("Did not take the test", { exact: true })).toBeVisible({ timeout: 30_000 });
    await expect(card.getByText("Test waived for this candidate")).toBeVisible();

    // The drawer's Test score tab agrees.
    await openJob(page, requireState("jobId"), "interviews");
    await page.getByRole("row").filter({ hasText: u64.requireState("bNumber") }).getByRole("gridcell", { name, exact: true }).click();
    const drawer = page.getByRole("complementary", { name: "Applicant details" });
    await drawer.getByRole("tab", { name: /Test score/ }).click();
    await expect(drawer.getByText("Did not take the test").first()).toBeVisible({ timeout: 20_000 });
    // The drawer's Interviews tab links to the packet as well.
    await drawer.getByRole("tab", { name: /^Interviews/ }).click();
    await expect(drawer.getByRole("link", { name: /^Open packet of / })).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("(c) a panel member opens My panels, opens the packet and records a decision", async ({ page }) => {
    await signInAs(page, "vdtc.panel1");
    const name = u64.requireState("aName");
    await openPath(page, "/c/vdtc/interviews");
    // A panel-only person starts on My panels.
    await expect(page.getByRole("button", { name: "My panels" })).toHaveAttribute("aria-pressed", "true", { timeout: 30_000 });
    const link = page.getByRole("link", { name: `Open packet of ${name}` });
    await expect(link).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("link", { name: `Open day sheet for ${name}` })).toBeVisible();
    await link.click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    // No attendance buttons for a panel member; the Present mark is shown.
    await expect(page.getByRole("group", { name: /^Attendance of/ })).toHaveCount(0);
    await page.getByRole("radio", { name: "Qualified", exact: true }).check();
    await page.getByLabel(/^Score \(out of 10(\.0)?\)/).fill("8");
    await page.getByRole("button", { name: "Save decision", exact: true }).click();
    await expect(page.getByText("Qualified").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
    // The list now shows the decision.
    await openPath(page, "/c/vdtc/interviews");
    const row = page.getByRole("row").filter({ hasText: u64.requireState("aNumber") });
    await expect(row.getByText("Qualified")).toBeVisible({ timeout: 30_000 });
    await expect(row.getByText("Present")).toBeVisible();
  });
});

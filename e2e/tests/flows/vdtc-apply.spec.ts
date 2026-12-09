// C2 (part 3): a candidate applies to the published VDTC job on a phone viewport (new browser context,
// no session). The e-mail code is read from the file transport; the application number must be
// VDTC-AUD-<yyyy>-0001 (D06). The status page is opened from the confirmation mail's link and must not
// show scores, panel names or notes (text assertions).
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { openPath } from "../../support/nav";
import { latestMail, otpFrom, statusPathFrom } from "../../support/mail";
import { readState, requireState, saveState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const COMPANY = "vdtc";
const JOB_TITLE = "Audit Associate (Articleship)";
const CANDIDATE = { name: "Priya Sharma", email: "priya.sharma@example.com", phone: "9820012345" };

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
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("candidate verifies the e-mail with the code and fills the form", async ({ page }) => {
    await openPath(page, requireState("jobSlugPath"));
    await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
    const sentAt = Date.now();
    await page.getByLabel("Email address").fill(CANDIDATE.email);
    await page.getByRole("button", { name: "Send me a code" }).click();
    const mail = await latestMail({ to: CANDIDATE.email, subjectIncludes: "", sinceMs: sentAt });
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();

    await page.getByLabel(/^Full name/).fill(CANDIDATE.name);
    await page.getByLabel(/^Phone/).fill(CANDIDATE.phone);
    const knockout = page.getByRole("radiogroup", { name: /registered articled trainee/ });
    if (await knockout.count()) await knockout.getByRole("radio", { name: "Yes", exact: true }).check();
    else await page.getByLabel(/registered articled trainee/).selectOption({ label: "Yes" });
    await page.getByLabel(/Years of audit or accounts experience/).fill("1");
    await page.getByLabel(/^Resume/).setInputFiles({ name: "resume.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n") });
    await page.getByRole("button", { name: "Review your application", exact: true }).click();
    await expect(page.getByText(CANDIDATE.name).first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("candidate submits and gets the VDTC application number", async ({ page }) => {
    await openPath(page, requireState("jobSlugPath"));
    await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
    const sentAt = Date.now();
    await page.getByLabel("Email address").fill(CANDIDATE.email);
    await page.getByRole("button", { name: "Send me a code" }).click();
    await page.getByLabel("6-digit code").fill(otpFrom(await latestMail({ to: CANDIDATE.email, subjectIncludes: "", sinceMs: sentAt })));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
    await page.getByRole("button", { name: "Review your application", exact: true }).click();
    await page.getByRole("button", { name: "Submit application", exact: true }).click();

    const year = new Date().getFullYear();
    await expect(page.getByText(new RegExp(`VDTC-AUD-${year}-0001`)).first()).toBeVisible({ timeout: 30_000 });
    saveState({ applicationNumber: `VDTC-AUD-${year}-0001`, candidateEmail: CANDIDATE.email });

    const confirmation = await latestMail({ to: CANDIDATE.email, subjectIncludes: "", sinceMs: sentAt }, 30_000);
    saveState({ candidateStatusPath: statusPathFrom(confirmation) });
    await expectNoIsoTimestamps(page);
  });

  test("candidate opens the status link and sees no scores, panel or notes", async ({ page }) => {
    await openPath(page, requireState("candidateStatusPath"));
    await expect(page.getByText(requireState("applicationNumber")).first()).toBeVisible();
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "notes", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    expect(readState().applicationNumber).toBeTruthy();
    await expectNoIsoTimestamps(page);
  });
});

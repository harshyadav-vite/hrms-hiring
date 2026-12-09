// C2 (part 2): the requisition, the job post and its publication for V. D. Tiwari & Co.
// Runs after vdtc-hiring.spec.ts (company set-up and people). Each step is a UI journey:
// the hiring manager raises the requisition, the HR admin approves it, the hiring manager builds the
// post (details, application form with a knockout, test set PDF, panel, documents, offer template),
// submits it for review, the HR admin approves and publishes it, and the QR code of the public link is shown.
// Ids the later specs need are kept in support/state.ts (vdtc-state.json, git-ignored).
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { switchTo } from "../../support/session";
import { openPath } from "../../support/nav";
import { readState, requireState, saveState } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const COMPANY = "vdtc";
const ROLE = "Audit Associate";
const JOB_TITLE = "Audit Associate (Articleship)";
const PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("VDTC job post from requisition to publication", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("hiring manager raises a requisition and submits it for approval", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/requisitions`);
    if (!readState().requisitionId) {
      await page.getByRole("button", { name: "New requisition" }).click();
      const dialog = page.getByRole("dialog", { name: "New requisition" });
      await dialog.getByLabel(/^Role title/).fill(ROLE);
      await dialog.getByLabel(/^Department/).selectOption({ label: "Audit (AUD)" });
      await dialog.getByLabel(/^Reason/).selectOption({ label: "New role" });
      await dialog.getByLabel(/^Openings/).fill("1");
      await dialog.getByLabel(/^Justification/).fill("Articled assistant for the statutory audit team.");
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await expect(page.getByText("Requisition saved as a draft").first()).toBeVisible({ timeout: 20_000 });
      await expect(page.getByRole("dialog", { name: "New requisition" })).toHaveCount(0);
    }
    await page.getByRole("gridcell", { name: ROLE, exact: true }).first().click();
    await expect(page).toHaveURL(/\/requisitions\/[^/]+$/);
    saveState({ requisitionId: new URL(page.url()).pathname.split("/").pop() ?? "" });

    // Submit needs a budget and a target joining date (the server's VALIDATION_ERROR otherwise).
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    const edit = page.getByRole("dialog", { name: "Edit requisition" });
    await edit.getByLabel(/^Budget from/).fill("600000");
    await edit.getByLabel(/^Budget to/).fill("900000");
    await edit.getByLabel(/^Target joining/).fill("15-01-2027");
    await edit.getByRole("button", { name: "Save", exact: true }).click();
    await expect(edit).toHaveCount(0, { timeout: 20_000 });

    await page.getByRole("button", { name: "Submit for approval", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: "Submit for approval?" });
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: "Submit", exact: true }).click();
    await expect(page.getByText(/submitted|Submitted/).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("HR admin approves the requisition", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openPath(page, `/c/${COMPANY}/requisitions/${requireState("requisitionId")}`);
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: /^Approve / });
    await expect(confirm).toContainText(ROLE);
    await confirm.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(page.getByText("Approved").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager creates the job post from the approved requisition", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs`);
    if (!readState().jobId) {
      await page.getByRole("button", { name: "New job post" }).click();
      const dialog = page.getByRole("dialog", { name: "New job post" });
      const option = dialog.locator("option", { hasText: ROLE }).first();
      await dialog.getByLabel(/^Requisition/).selectOption(String(await option.getAttribute("value")));
      await dialog.getByLabel(/^Job title/).fill(JOB_TITLE);
      await dialog.getByLabel(/^Openings/).fill("1");
      await dialog.getByRole("button", { name: "Create draft", exact: true }).click();
      await expect(page).toHaveURL(/\/jobs\/[^/]+\/build/, { timeout: 30_000 });
      saveState({ jobId: new URL(page.url()).pathname.split("/")[4] ?? "" });
    }
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    const details = page.getByRole("region", { name: "Job details" });
    await expect(details.getByLabel(/^Job title/)).toHaveValue(JOB_TITLE);
    await details.getByLabel(/^Description/).fill("Articled assistant for the statutory audit of mid-size clients.");
    await details.getByLabel(/^Requirements/).fill("B.Com graduate; CA Inter cleared or appearing.");
    await details.getByLabel(/^Hiring manager/).selectOption({ label: /Kavita Menon/ });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager builds the application form with two questions and a knockout", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("tab", { name: "Application form" }).click();
    // Question 1: a Yes/No question that is a knockout flag when the answer is No.
    await page.locator("[data-add-question]").first().click();
    await page.getByLabel("Question", { exact: true }).fill("Are you a registered articled trainee with ICAI?");
    await page.getByLabel("Type", { exact: true }).selectOption({ label: "Yes / No" });
    await page.getByLabel("Required").check();
    await page.getByLabel("Flag the application if the answer").check();
    await page.getByLabel("Flag when the answer").selectOption({ label: "is" });
    await page.getByLabel("Knockout value").selectOption({ label: "No" });
    await page.getByLabel("Flag label").fill("Not registered with ICAI");
    await page.getByRole("button", { name: "Done", exact: true }).click();
    // Question 2: a number question.
    await page.locator("[data-add-question]").first().click();
    await page.getByLabel("Question", { exact: true }).fill("Years of audit or accounts experience");
    await page.getByLabel("Type", { exact: true }).selectOption({ label: "Number" });
    await page.getByRole("button", { name: "Done", exact: true }).click();
    await expect(page.getByText("Knockout flag").first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager uploads the test set paper and sets the marks", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("tab", { name: "Test set" }).click();
    await page.getByLabel("Paper label").fill("Set A");
    await page.getByLabel("Paper (PDF)").setInputFiles(PDF);
    await page.getByRole("button", { name: "Add paper", exact: true }).click();
    await expect(page.getByRole("list", { name: "Papers" }).getByText("Set A")).toBeVisible({ timeout: 30_000 });
    await page.getByLabel("Maximum marks").fill("50");
    await page.getByLabel("Pass mark").fill("20");
    await page.getByRole("button", { name: "Save test set", exact: true }).click();
    await expect(page.getByText(/saved|Saved/).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager sets the panel, score scale 10, the documents checklist and the offer template", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);

    await page.getByRole("tab", { name: /^Panel/ }).click();
    const panel = page.getByRole("form", { name: "Panel and scoring" });
    for (const name of ["Arjun Kapoor", "Nisha Varma"]) {
      await panel.getByLabel("Panel members").fill(name);
      await page.getByRole("option", { name: new RegExp(name) }).click();
    }
    await panel.getByLabel(/^Score scale/).fill("10");
    await expectNoIsoTimestamps(page);

    await page.getByRole("tab", { name: "Documents" }).click();
    for (const item of ["Aadhaar card", "Last salary slip or offer letter"]) {
      await page.getByRole("button", { name: "Add item" }).first().click();
      await page.getByLabel("Item", { exact: true }).fill(item);
      await page.getByRole("button", { name: "Done", exact: true }).click();
    }
    await expect(page.getByText("Aadhaar card").first()).toBeVisible();

    await page.getByRole("tab", { name: "Offer letter template" }).click();
    await page.getByLabel(/^Offer letter template/).selectOption({ index: 1 });
    await expect(page.getByText(/draft placeholder/).first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager submits the post for review; HR admin approves, publishes and the QR shows", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("button", { name: "Submit for review", exact: true }).click();
    const submitted = page.getByRole("alertdialog", { name: /Submit .* for review|Submit for review/ });
    if (await submitted.count()) await submitted.getByRole("button", { name: /^Submit/ }).click();
    await expect(page.getByText(/In review|Waiting for approval|Submitted for review/).first()).toBeVisible({ timeout: 30_000 });

    await switchToHrAdmin(page);
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Approve", exact: true }).click();
    await page.getByRole("button", { name: "Publish", exact: true }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Publish", exact: true }).click();
    await expect(page.getByText(/Published|Open/).first()).toBeVisible({ timeout: 30_000 });

    await page.getByRole("button", { name: /QR code/ }).click();
    await expect(page.getByRole("menuitem", { name: /PNG|SVG/ }).first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expectNoIsoTimestamps(page);
  });
});

async function switchToHrAdmin(page: Page): Promise<void> {
  await switchTo(page, "vdtc.hrAdmin");
}

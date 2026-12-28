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
      await page.getByRole("button", { name: "New requisition" }).first().click(); // the empty list offers a second one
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
    // Saving a new requisition opens its page; otherwise open the row from the list.
    if (!/\/requisitions\/[^/]+$/.test(page.url())) {
      await page.getByRole("gridcell", { name: ROLE, exact: true }).first().click();
    }
    await expect(page).toHaveURL(/\/requisitions\/[^/]+$/);
    saveState({ requisitionId: new URL(page.url()).pathname.split("/").pop() ?? "" });

    // Wait for the detail page to render its actions (count() does not wait, so it cannot be trusted alone).
    await expect(
      page.getByRole("button", { name: "Edit", exact: true }).or(page.getByText(/Locked: it can no longer be edited|Waiting for approval/)).first(),
    ).toBeVisible({ timeout: 20_000 });
    // A rerun on the same database finds the requisition already decided: nothing left to submit.
    if ((await page.getByRole("button", { name: "Edit", exact: true }).count()) === 0) return;

    // Submit needs a budget and a target joining date (the server's VALIDATION_ERROR otherwise).
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    const edit = page.getByRole("dialog", { name: "Edit requisition" });
    // The dialog moves focus to its first field when it finishes opening; a fill that races with that lands in the
    // Role title. Fill again until the role is intact and the budget took.
    await expect(async () => {
      await edit.getByLabel(/^Role title/).fill(ROLE);
      await edit.getByLabel(/^Budget from/).fill("600000");
      await expect(edit.getByLabel(/^Role title/)).toHaveValue(ROLE);
      await expect(edit.getByLabel(/^Budget from/)).toHaveValue(/^6,?00,?000$/);
    }).toPass({ timeout: 20_000 });
    await edit.getByLabel(/^Budget to/).fill("900000");
    await edit.getByLabel(/^Target joining/).fill("15-01-2027");
    await edit.getByRole("button", { name: "Save", exact: true }).click();
    await expect(edit).toHaveCount(0, { timeout: 20_000 });

    await page.getByRole("button", { name: "Send for approval", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: "Send for approval?" });
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: "Send for approval", exact: true }).click();
    await expect(page.getByText(/Waiting for approval|Sent for approval/).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("HR admin approves the requisition", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openPath(page, `/c/${COMPANY}/requisitions/${requireState("requisitionId")}`);
    await expect(
      page.getByRole("button", { name: "Approve", exact: true }).or(page.getByText("Locked: it can no longer be edited")).first(),
    ).toBeVisible({ timeout: 20_000 });
    // A rerun finds the requisition approved already.
    if ((await page.getByRole("button", { name: "Approve", exact: true }).count()) === 0) {
      await expect(page.getByText("Locked: it can no longer be edited").first()).toBeVisible();
      return;
    }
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
      await page.getByRole("button", { name: "New job", exact: true }).click();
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
    const manager = details.getByLabel(/^Hiring manager/);
    const managerOption = manager.locator("option", { hasText: "Kavita Menon" }).first();
    await expect(managerOption).toBeAttached({ timeout: 20_000 });
    // Drafts autosave 800 ms after the last change: wait for the save so the text is kept for the next steps.
    // A rerun finds the manager chosen already: selecting the same value changes nothing and saves nothing.
    const managerValue = String(await managerOption.getAttribute("value"));
    if ((await manager.inputValue()) !== managerValue) {
      const saved = page.waitForResponse(
        (r) => r.request().method() === "PATCH" && /\/jobs\/[^/]+$/.test(new URL(r.url()).pathname) && r.ok(),
      );
      await manager.selectOption(managerValue);
      await saved;
    }
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager builds the application form with two questions and a knockout", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("tab", { name: /Application form/ }).click();
    // The builder starts empty: add a section first (a rerun keeps the section it made).
    if ((await page.locator("[data-add-question]").count()) === 0) {
      await page.locator("[data-add-section]").click();
    }
    // A section needs a title before the form can be published (the builder flags it otherwise).
    const sectionTitle = page.getByLabel(/^Section title/).first();
    if ((await sectionTitle.inputValue()) === "") await sectionTitle.fill("About you");
    // Question 1: a Yes/No question that is a knockout flag when the answer is No.
    await page.locator("[data-add-question]").first().click();
    await page.getByLabel(/^Question/).fill("Are you a registered articled trainee with ICAI?");
    await page.getByLabel(/^Type/).selectOption({ label: "Yes / No" });
    await page.getByLabel(/^Required/).check();
    await page.getByLabel(/^Flag the application if the answer/).check();
    await page.getByLabel(/^Flag when the answer/).selectOption({ label: "is" });
    await page.getByLabel(/^Knockout value/).selectOption({ label: "No" });
    await page.getByLabel(/^Flag label/).fill("Not registered with ICAI");
    await page.getByRole("button", { name: "Done", exact: true }).click();
    // Question 2: a number question.
    await page.locator("[data-add-question]").first().click();
    await page.getByLabel(/^Question/).fill("Years of audit or accounts experience");
    await page.getByLabel(/^Type/).selectOption({ label: "Number" });
    await page.getByRole("button", { name: "Done", exact: true }).click();
    await expect(page.getByText("Knockout flag").first()).toBeVisible();
    // Publish the form (version 1) before the post goes live: candidates apply to a published form version.
    // (A form published after the post is live sends the post back to review.)
    await page.getByRole("button", { name: /^Publish version/ }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Publish", exact: true }).click();
    await expect(page.getByText(/Form version 1 published/).first()).toBeVisible({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager uploads the test set paper and sets the marks", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("tab", { name: /Test set/ }).click();
    // The paper uploader opens only after the maximum marks are saved (the UI says so).
    await page.getByLabel("Maximum marks").fill("50");
    await page.getByLabel("Pass mark").fill("20");
    // A rerun finds the marks saved already: the save button is then disabled (nothing changed).
    const save = page.getByRole("button", { name: /^Save test set$|^Save changes$/ });
    if (await save.isEnabled()) {
      await save.click();
      await expect(page.getByText(/saved|Saved/).first()).toBeVisible({ timeout: 20_000 });
    }
    if ((await page.getByRole("list", { name: "Papers" }).getByText("Set A").count()) === 0) {
      await page.getByLabel(/^Paper label/).fill("Set A");
      await page.getByLabel("Paper (PDF)").setInputFiles(PDF);
      await page.getByRole("button", { name: "Add paper", exact: true }).click();
    }
    await expect(page.getByRole("list", { name: "Papers" }).getByText("Set A")).toBeVisible({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager sets the panel, score scale 10, the documents checklist and the offer template", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);

    // Tab names carry a number and an audience line ("4 · Panel and scoring Team only"): match by part.
    await page.getByRole("tab", { name: /Panel and scoring/ }).click();
    const panel = page.getByRole("form", { name: "Panel and scoring" });
    for (const name of ["Arjun Kapoor", "Nisha Varma"]) {
      await panel.getByLabel("Panel members").fill(name);
      await page.getByRole("option", { name: new RegExp(name) }).click();
    }
    await panel.getByLabel(/^Score scale/).fill("10");
    await expectNoIsoTimestamps(page);

    await page.getByRole("tab", { name: /Documents/ }).click();
    // The checklist starts empty: add an upload section first, then its items (a rerun keeps what exists).
    // Sections are counted by their headings (one per section). Earlier runs may have left untitled, empty
    // sections behind: select each one and delete it (the server rejects a section without a title).
    const headings = page.getByRole("heading", { name: /^Upload section \d+$/ });
    if ((await headings.count()) === 0) await page.locator("[data-add-section]").click();
    for (let i = (await headings.count()) - 1; i >= 1; i--) {
      const title = page.getByLabel(/^Upload section title/).nth(i);
      if ((await title.inputValue()) !== "") continue;
      await title.click();
      await page.getByRole("button", { name: `Delete section ${i + 1}`, exact: true }).click();
    }
    const uploadTitle = page.getByLabel(/^Upload section title/).first();
    if ((await uploadTitle.inputValue()) === "") await uploadTitle.fill("Identity and income documents");
    // A request is verified (and the offer can be released) only when every REQUIRED item is verified; a checklist
    // of optional items alone never completes (BUG-U33-06), so the flow marks its items Required.
    const REQUIRED_ITEMS = ["Aadhaar card", "Last salary slip or offer letter"];
    for (const item of ["Aadhaar card", "Last salary slip or offer letter"]) {
      if ((await page.getByText(item, { exact: true }).count()) > 0) continue;
      await page.locator("[data-add-question]").first().click();
      await page.getByLabel(/^(Question|Item)/).fill(item);
      if (REQUIRED_ITEMS.includes(item)) await page.getByLabel(/^Required/).check();
      await page.getByRole("button", { name: "Done", exact: true }).click();
    }
    await expect(page.getByText("Aadhaar card").first()).toBeVisible();

    await page.getByRole("tab", { name: /Offer and settings/ }).click();
    // The company's own template (uploaded in set-up): a job on the DRAFT placeholder cannot release letters.
    const template = page.locator("select#job-offer-template");
    const own = template.locator("option", { hasText: "VDTC offer letter" }).first();
    await expect(own).toBeAttached({ timeout: 20_000 });
    await template.selectOption(String(await own.getAttribute("value")));
    await expect(page.getByText(/This is the DRAFT placeholder/)).toHaveCount(0);
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager submits the post for review; HR admin approves, publishes and the QR shows", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("button", { name: "Submit for review", exact: true }).click();
    // The confirm names the post (title in quotes) and ends with "for review?".
    const submitted = page.getByRole("alertdialog", { name: /for review\?$/ });
    await expect(submitted).toBeVisible({ timeout: 20_000 });
    await expect(submitted).toContainText("Audit Associate (Articleship)");
    await submitted.getByRole("button", { name: "Submit for review", exact: true }).click();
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

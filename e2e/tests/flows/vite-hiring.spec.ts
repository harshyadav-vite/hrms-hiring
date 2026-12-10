// C3: the full hiring loop for Vite Knowledge Pvt. Ltd. (slug vite) with different people from the VDTC flow.
// Generated from the VDTC specs (same steps, Vite data) and then extended with the C3 variations:
//   - one user is hiring manager in Vite and panel member in VDTC (E07); the company is switched in the top bar;
//   - a virtual interview with a meeting link (H03);
//   - one document sent back once and uploaded again;
//   - a revised offer letter before the candidate answers.
// Vite application numbers read VITE-ENG-<year>-0001 (AS-28). State lives in support/.cache/vite-state.json.
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { test, expect, type Page } from "../../support/test";
import type { Locator } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { ensurePerson, signInAs, signInBootstrapAdmin, type PersonSpec } from "../../support/users";
import { switchTo } from "../../support/session";
import { openPath } from "../../support/nav";
import { openCandidateStatus, rememberCandidateDevice } from "../../support/candidate";
import { latestMail, otpFrom, statusPathFrom, type MailMessage } from "../../support/mail";
import { stateFor } from "../../support/state";
import { expectNoIsoTimestamps } from "../../support/formatters";

const flow = stateFor("vite");
const { readState, requireState, saveState } = flow;
const MEETING_URL = "https://meet.example.com/vite-backend-interview";

test.describe.configure({ mode: "serial", timeout: 240_000 });

// ---- part: vdtc-hiring ----
{
const COMPANY = "vite";
  const OFFER_TEMPLATE = "Vite offer letter";
  const OFFER_DOCX = fileURLToPath(new URL("./fixtures/offer-letter.docx", import.meta.url));

/** A saved secret shows "Replace" instead of the input (SecretInput); open the input first. */
async function replaceSecret(group: Locator): Promise<void> {
  const replace = group.getByRole("button", { name: "Replace", exact: true });
  if ((await replace.count()) > 0) await replace.click();
}
const LEGAL_NAME = "Vite Knowledge Pvt. Ltd.";
const DOMAIN = "vite.co.in";
const SENDER_EMAIL = "careers@vite.co.in";
const DEPARTMENT = { name: "Engineering", code: "ENG" };

const PEOPLE: Record<string, PersonSpec> = {
  "vite.hrAdmin": {
    key: "vite.hrAdmin",
    fullName: "Sunita Rao",
    email: "sunita.rao@example.com",
    employeeId: "VITE-HR-001",
    access: [{ slug: COMPANY, code: "VITE", name: LEGAL_NAME, roles: ["hr_admin"], isDefault: true }],
  },
  "vite.recruiter": {
    key: "vite.recruiter",
    fullName: "Vikram Shah",
    email: "vikram.shah@example.com",
    employeeId: "VITE-RC-001",
    access: [{ slug: COMPANY, code: "VITE", name: LEGAL_NAME, roles: ["recruiter"], isDefault: true }],
  },
  "vite.hiringManager": {
    key: "vite.hiringManager",
    fullName: "Anil Joshi",
    email: "anil.joshi@example.com",
    employeeId: "VITE-HM-001",
    access: [
      {
        slug: COMPANY,
        code: "VITE",
        name: LEGAL_NAME,
        roles: ["hiring_manager"],
        departments: [`${DEPARTMENT.name} (${DEPARTMENT.code})`],
        isDefault: true,
      },
      // E07: the same person is a panel member in the other company.
      { slug: "vdtc", code: "VDTC", name: "V. D. Tiwari & Co.", roles: ["panel_member"] },
    ],
  },
  "vite.panel1": {
    key: "vite.panel1",
    fullName: "Divya Nair",
    email: "divya.nair@example.com",
    employeeId: "VITE-PN-001",
    access: [{ slug: COMPANY, code: "VITE", name: LEGAL_NAME, roles: ["panel_member"], isDefault: true }],
  },
  "vite.panel2": {
    key: "vite.panel2",
    fullName: "Farhan Ali",
    email: "farhan.ali@example.com",
    employeeId: "VITE-PN-002",
    access: [{ slug: COMPANY, code: "VITE", name: LEGAL_NAME, roles: ["panel_member"], isDefault: true }],
  },
};

// A full set-up or hiring step runs for tens of seconds on this machine: allow 4 minutes per test.

test.describe("Vite hiring loop", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("technical admin sets the company name and allowed domains (E01)", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);

    // Company profile: the legal name (E01).
    await openPath(page, `/c/${COMPANY}/settings/company`);
    await page.getByLabel(/^Legal name/).fill(LEGAL_NAME);
    await page.getByRole("button", { name: "Save details" }).click();
    await expect(page.getByText(/saved|Saved/).first()).toBeVisible();

    // Allowed email domains (one per line), saved from its own card.
    const domains = page.getByRole("region", { name: "Allowed email domains" });
    const domainBox = domains.getByLabel("Domains (one per line)");
    if (!(await domainBox.inputValue()).includes(DOMAIN)) {
      await domainBox.fill(DOMAIN);
      await domains.getByRole("button", { name: "Save", exact: true }).click();
    }
    await expect(domainBox).toHaveValue(new RegExp(DOMAIN));

  });

  // BUG-U33-03 (fixed on main, d3fb5f2): in file or console mode the SMTP "Test connection" writes to the
  // outbox and reports that no mail server was contacted, instead of resolving the dummy host.
  test("SMTP Test connection exercises the file transport for a dummy host (BUG-U33-03 fixed)", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    // Mail server: dummy host values. File transport (dev) writes the .eml; the Test exercises it.
    await openPath(page, `/c/${COMPANY}/settings/smtp`);
    const smtp = page.getByRole("group", { name: /Sending \(SMTP\)/ });
    await smtp.getByLabel(/^Server/).fill("smtp.example.com");
    await smtp.getByLabel(/^Port/).selectOption("587");
    await smtp.getByLabel(/^Security/).selectOption("starttls");
    await smtp.getByLabel(/^Login name/).fill("mailer@vite.co.in");
    await replaceSecret(smtp).then(() => smtp.getByLabel(/^Password/).fill("not-a-real-password-U33"));
    const imap = page.getByRole("group", { name: /Sent copy \(IMAP\)/ });
    await imap.getByLabel(/^Server/).fill("imap.example.com");
    await imap.getByLabel(/^Port/).selectOption("993");
    await imap.getByLabel(/^Security/).selectOption("ssl");
    await imap.getByLabel(/^Login name/).fill("mailer@vite.co.in");
    await replaceSecret(imap).then(() => imap.getByLabel(/^Password/).fill("not-a-real-password-U33"));
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await page.getByRole("button", { name: "Test connection" }).click();
    await expect(page.getByText(/No mail server was contacted|Test passed/).first()).toBeVisible({ timeout: 30_000 });
  });

  test("technical admin adds and tests the sender (E01 set-up)", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    // Sender: one address on the allowed domain, tested, then made the default. The list shows each
    // sender as a row; the Test button is named "Test <address>".
    await openPath(page, `/c/${COMPANY}/settings/senders`);
    const row = page.getByRole("row").filter({ hasText: SENDER_EMAIL });
    const listed = await row.first().waitFor({ state: "visible", timeout: 15_000 }).then(() => true, () => false);
    if (!listed) {
      await page.getByRole("button", { name: "Add sender" }).click();
      const sender = page.getByRole("dialog");
      await sender.getByLabel(/^Display name/).fill("Vite Careers");
      await sender.getByLabel(/^Sender email/).fill(SENDER_EMAIL);
      await sender.getByRole("button", { name: "Save", exact: true }).click();
      await expect(sender).toHaveCount(0, { timeout: 20_000 });
    }
    await expect(row).toBeVisible();
    await page.getByRole("button", { name: `Test ${SENDER_EMAIL}` }).click();
    await expect(page.getByText(/Test message sent|Test passed/).first()).toBeVisible({ timeout: 30_000 });
    const isDefault = await row.getByText("Default", { exact: true }).first().waitFor({ state: "visible", timeout: 3_000 }).then(() => true, () => false);
    if (!isDefault) {
      await page.getByRole("button", { name: `Make ${SENDER_EMAIL} the default` }).click();
    }
    await expect(page.getByRole("row").filter({ hasText: SENDER_EMAIL }).getByText("Default", { exact: true })).toBeVisible();
  });

  test("masters: department ENG for the hiring manager", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    await openPath(page, `/c/${COMPANY}/settings/masters/departments`);
    const listed = await page.getByRole("gridcell", { name: DEPARTMENT.code, exact: true }).first().waitFor({ state: "visible", timeout: 15_000 }).then(() => true, () => false);
    if (!listed) {
      await page.getByRole("button", { name: "New department" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel(/^Name/).fill(DEPARTMENT.name);
      await dialog.getByLabel(/^Code/).fill(DEPARTMENT.code);
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
    }
    await expect(page.getByRole("gridcell", { name: DEPARTMENT.code, exact: true })).toBeVisible();
  });

  test("technical admin uploads the company's own offer letter template (replaces the DRAFT placeholder)", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    await openPath(page, `/c/${COMPANY}/settings/offer-templates`);
    const listed = await page.getByRole("gridcell", { name: OFFER_TEMPLATE, exact: true }).first().waitFor({ state: "visible", timeout: 15_000 }).then(() => true, () => false);
    if (!listed) {
      await page.getByRole("button", { name: "Upload template" }).click();
      const dialog = page.getByRole("dialog", { name: "Upload offer letter template" });
      await dialog.getByLabel("Template name").fill(OFFER_TEMPLATE);
      await dialog.getByLabel("Word file").setInputFiles(OFFER_DOCX);
      await dialog.getByRole("button", { name: "Upload", exact: true }).click();
      await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    }
    await expect(page.getByRole("gridcell", { name: OFFER_TEMPLATE, exact: true }).first()).toBeVisible();
  });

  test("technical admin creates the five Vite people through Users", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    for (const key of Object.keys(PEOPLE)) {
      await ensurePerson(page, PEOPLE[key] as PersonSpec, request);
    }
    await switchTo(page, "vite.hrAdmin");
    await expect(page).not.toHaveURL(/login/);
  });
});
}

// ---- part: vdtc-job ----
{
const COMPANY = "vite";
const ROLE = "Software Engineer";
const JOB_TITLE = "Software Engineer (Backend)";
const PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));


test.describe("Vite job post from requisition to publication", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("hiring manager raises a requisition and submits it for approval", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, `/c/${COMPANY}/requisitions`);
    if (!readState().requisitionId) {
      await page.getByRole("button", { name: "New requisition" }).click();
      const dialog = page.getByRole("dialog", { name: "New requisition" });
      await dialog.getByLabel(/^Role title/).fill(ROLE);
      await dialog.getByLabel(/^Department/).selectOption({ label: "Engineering (ENG)" });
      await dialog.getByLabel(/^Reason/).selectOption({ label: "New role" });
      await dialog.getByLabel(/^Openings/).fill("1");
      await dialog.getByLabel(/^Justification/).fill("Backend engineer for the hiring platform team.");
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
      page.getByRole("button", { name: "Edit", exact: true }).or(page.getByText(/Approved — locked|Submitted/)).first(),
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

    await page.getByRole("button", { name: "Submit for approval", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: "Submit for approval?" });
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: "Submit", exact: true }).click();
    await expect(page.getByText(/submitted|Submitted/).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("HR admin approves the requisition", async ({ page }) => {
    await signInAs(page, "vite.hrAdmin");
    await openPath(page, `/c/${COMPANY}/requisitions/${requireState("requisitionId")}`);
    await expect(
      page.getByRole("button", { name: "Approve", exact: true }).or(page.getByText("Approved — locked")).first(),
    ).toBeVisible({ timeout: 20_000 });
    // A rerun finds the requisition approved already.
    if ((await page.getByRole("button", { name: "Approve", exact: true }).count()) === 0) {
      await expect(page.getByText("Approved — locked").first()).toBeVisible();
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
    await signInAs(page, "vite.hiringManager");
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
    await details.getByLabel(/^Description/).fill("Backend engineer for the hiring platform: Python, Django and PostgreSQL.");
    await details.getByLabel(/^Requirements/).fill("B.E. or B.Tech in computer science; one year of backend work.");
    const manager = details.getByLabel(/^Hiring manager/);
    const managerOption = manager.locator("option", { hasText: "Anil Joshi" }).first();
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
    await signInAs(page, "vite.hiringManager");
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
    await page.getByLabel(/^Question/).fill("Are you eligible to work in India?");
    await page.getByLabel(/^Type/).selectOption({ label: "Yes / No" });
    await page.getByLabel(/^Required/).check();
    await page.getByLabel(/^Flag the application if the answer/).check();
    await page.getByLabel(/^Flag when the answer/).selectOption({ label: "is" });
    await page.getByLabel(/^Knockout value/).selectOption({ label: "No" });
    await page.getByLabel(/^Flag label/).fill("Not eligible to work in India");
    await page.getByRole("button", { name: "Done", exact: true }).click();
    // Question 2: a number question.
    await page.locator("[data-add-question]").first().click();
    await page.getByLabel(/^Question/).fill("Years of backend experience");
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
    await signInAs(page, "vite.hiringManager");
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
    await signInAs(page, "vite.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);

    // Tab names carry a number and an audience line ("4 · Panel and scoring Team only"): match by part.
    await page.getByRole("tab", { name: /Panel and scoring/ }).click();
    const panel = page.getByRole("form", { name: "Panel and scoring" });
    for (const name of ["Divya Nair", "Farhan Ali"]) {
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
    const REQUIRED_ITEMS = ["Aadhaar card"]; // the salary slip stays optional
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
    const own = template.locator("option", { hasText: "Vite offer letter" }).first();
    await expect(own).toBeAttached({ timeout: 20_000 });
    await template.selectOption(String(await own.getAttribute("value")));
    await expect(page.getByText(/This is the DRAFT placeholder/)).toHaveCount(0);
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager submits the post for review; HR admin approves, publishes and the QR shows", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, `/c/${COMPANY}/jobs/${requireState("jobId")}/build`);
    await page.getByRole("button", { name: "Submit for review", exact: true }).click();
    // The confirm names the post (title in quotes) and ends with "for review?".
    const submitted = page.getByRole("alertdialog", { name: /for review\?$/ });
    await expect(submitted).toBeVisible({ timeout: 20_000 });
    await expect(submitted).toContainText("Software Engineer (Backend)");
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
  await switchTo(page, "vite.hrAdmin");
}
}

// ---- part: vdtc-recruit-apply ----
{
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
  await page.getByRole("group", { name: /eligible to work in India/ }).getByRole("radio", { name: "Yes", exact: true }).check();
  await page.getByLabel(/Years of backend experience/).fill("1");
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

const COMPANY = "vite";
const JOB_TITLE = "Software Engineer (Backend)";
const RESUME_PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));
// One address per run: the server allows 5 codes per e-mail per hour, and repeated runs would use that up.
const CANDIDATE = {
  name: "Rahul Verma",
  email: `rahul.verma.${Date.now().toString(36)}@example.com`,
  phone: "9820054321",
};


test.describe("Vite candidate applies on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("candidate opens the published job from the careers page and reaches the apply form", async ({ page }) => {
    await openPath(page, `/careers/${COMPANY}`);
    await page.getByRole("link", { name: JOB_TITLE, exact: true }).first().click();
    await expect(page).toHaveURL(/\/careers\/vite\/jobs\/[^/]+$/);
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

  test("candidate submits and gets the Vite application number", async ({ page }) => {
    // A new browser context: the candidate verifies again and fills the form again (nothing is kept between visits).
    await openApplyPage(page);
    await verifyAndFill(page);
    await page.getByRole("button", { name: "Review your application", exact: true }).click();
    await expect(page.getByRole("button", { name: "Submit application", exact: true })).toBeVisible({ timeout: 20_000 });
    const submittedAt = Date.now();
    await page.getByRole("button", { name: "Submit application", exact: true }).click();

    const year = new Date().getFullYear();
    await expect(page.getByText(new RegExp(`VITE-ENG-${year}-0001`)).first()).toBeVisible({ timeout: 30_000 });
    saveState({ applicationNumber: `VITE-ENG-${year}-0001`, candidateEmail: CANDIDATE.email });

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
    await rememberCandidateDevice(page, flow);
    const body = (await page.locator("body").innerText()).toLowerCase();
    for (const forbidden of ["score", "panel", "notes", "scorecard"]) {
      expect(body, `status page must not show "${forbidden}"`).not.toContain(forbidden);
    }
    expect(readState().applicationNumber).toBeTruthy();
    await expectNoIsoTimestamps(page);
  });
});
}

// ---- part: vdtc-screening ----
{
const COMPANY = "vite";
const INTERVIEW_DATE = "15-01-2027";

/** A board column: the section whose heading (level 2) starts with the stage label. */
function boardColumn(page: Page, label: string) {
  return page.locator("section").filter({ has: page.getByRole("heading", { level: 2, name: new RegExp(`^${label}`) }) });
}


test.describe("Vite screening and bulk scheduling", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("recruiter moves the applicant to Screening and then Shortlisted on the board", async ({ page }) => {
    await signInAs(page, "vite.recruiter");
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
    await signInAs(page, "vite.recruiter");
    const number = requireState("applicationNumber");
    await openPath(page, `/c/${COMPANY}/applicants`);
    await page.getByRole("checkbox", { name: `Select application ${number}` }).check();
    await page.getByRole("button", { name: "Schedule interview", exact: true }).click();

    const dialog = page.getByRole("dialog", { name: /Schedule interviews for 1 applicant/ });
    await expect(dialog).toBeVisible();
    // The round list comes from the job's Panel tab ("Interview" by default); the first option is a placeholder.
    await dialog.getByLabel(/^Round/).selectOption({ label: "Interview" });
    await dialog.getByLabel(/^Date/).fill(INTERVIEW_DATE);
    // H03: this interview is virtual, with a meeting link instead of a venue.
    await dialog.getByRole("radio", { name: "Virtual" }).check();
    await dialog.getByLabel(/^Meeting link/).fill(MEETING_URL);
    await dialog.getByLabel(/^First slot/).fill("10:00 AM");
    await dialog.getByLabel(/^Gap \(minutes\)/).fill("30");
    await dialog.getByRole("button", { name: /^Send 1 invitation/ }).click();

    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText(/invitation/i).first()).toBeVisible({ timeout: 20_000 });
    saveState({ interviewDate: INTERVIEW_DATE });
    await expectNoIsoTimestamps(page);
  });
});
}

// ---- part: vdtc-stage-interviews ----
{
const CANDIDATE_NAME = "Rahul Verma";


/** The applicant's page, opened from the Applicants list by the candidate's name. */
async function openApplicant(page: Page): Promise<void> {
  await openPath(page, `/c/vite/applicants`);
  // Rows open on click (the name is a cell, not a link).
  await page.getByRole("gridcell", { name: CANDIDATE_NAME, exact: true }).first().click();
  // The applicant opens in a side panel: the list keeps its path and adds ?open=<application id>.
  await expect(page).toHaveURL(/\/c\/vite\/applicants\?open=[^&]+/, { timeout: 20_000 });
}

/** The applicant panel's path and query, so later tests reopen the same applicant. */
function applicantLocation(page: Page): string {
  const url = new URL(page.url());
  return `${url.pathname}${url.search}`;
}

test.describe("Vite interview stage", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("candidate confirms the interview on the status page", async ({ page }) => {
    await openCandidateStatus(page, flow);

    await expect(page.getByRole("heading", { name: /Your interview/ })).toBeVisible({ timeout: 20_000 });
    // The virtual interview shows its meeting link, not a venue (H03).
    await expect(page.getByText("Meeting link", { exact: true })).toBeVisible();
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
    await signInAs(page, "vite.hiringManager");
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
    await signInAs(page, "vite.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Test score/ }).click();
    // A rerun on the same database finds the score already entered (the button then reads "Correct score").
    const alreadyEntered = await page.getByRole("button", { name: "Correct score", exact: true }).waitFor({ state: "visible", timeout: 3_000 }).then(() => true, () => false);
    if (alreadyEntered) {
      await expect(page.getByText("7.5").first()).toBeVisible();
      return;
    }
    await page.getByRole("button", { name: "Enter score", exact: true }).click();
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
    await signInAs(page, "vite.panel1");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Decisions/ }).click();
    await page.getByRole("link", { name: "Open the interview packet" }).click();
    await expect(page).toHaveURL(/\/interviews\/[^/]+\/packet$/);
    await page.getByRole("radio", { name: "Qualified", exact: true }).check();
    await page.getByLabel(/^Score \(out of 10(\.0)?\)/).fill("8");
    // The signed-in panel member is ticked and locked; tick the second panel member as present too.
    await page.getByRole("checkbox", { name: "Farhan Ali" }).check();
    await page.getByRole("button", { name: "Save decision", exact: true }).click();
    await expect(page.getByText("Qualified").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });
});
}

// ---- part: vdtc-stage-offer-flow ----
{
const CANDIDATE_NAME = "Rahul Verma";
const PDF = fileURLToPath(new URL("./fixtures/sample-test-set.pdf", import.meta.url));
const DUE_DATE = "31-01-2027";
const SEND_BACK_REASON = "The salary slip is cut off at the bottom; please upload the full page.";
  const ITEMS = ["Aadhaar card", "Last salary slip or offer letter"];


/** Opens the applicant's side panel from the Applicants list (the list keeps ?open=<application id>). */
async function openApplicant(page: Page): Promise<void> {
  await openPath(page, `/c/vite/applicants`);
  await page.getByRole("gridcell", { name: CANDIDATE_NAME, exact: true }).first().click();
  await expect(page).toHaveURL(/\/c\/vite\/applicants\?open=[^&]+/, { timeout: 20_000 });
}

test.describe("Vite documents, interview-day print and offer", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("hiring manager requests the job's documents from the qualified applicant", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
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

  test("candidate uploads both documents and submits them on the status page", async ({ page }) => {
    await openCandidateStatus(page, flow);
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

  test("hiring manager sends the salary slip back once with a reason", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Documents/ }).click();
    await expect(page.getByText("Submitted, to check").first()).toBeVisible({ timeout: 20_000 });
    // Review is open only while the request is Submitted, so the item to fix is flagged before the other is verified.
    await page.getByRole("button", { name: `Needs re-upload for ${ITEMS[1]}`, exact: true }).click();
    const ask = page.getByRole("alertdialog").or(page.getByRole("dialog")).last();
    await ask.getByLabel("What should the candidate fix?").fill(SEND_BACK_REASON);
    await ask.getByRole("button", { name: "Needs re-upload", exact: true }).click();
    await expect(page.getByText(`Reason given: ${SEND_BACK_REASON}`)).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Send back", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Send back to the candidate" });
    await expect(dialog.getByRole("list", { name: "Items to fix" })).toContainText(ITEMS[1]);
    await dialog.getByRole("button", { name: "Send back", exact: true }).click();
    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("Sent back", { exact: true }).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("candidate sees the reason, replaces the file and submits again", async ({ page }) => {
    await openCandidateStatus(page, flow);
    await expect(page.getByRole("heading", { name: "Your documents" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(SEND_BACK_REASON).first()).toBeVisible();
    // Only the item sent back needs a new file.
    const slip = page.getByRole("group", { name: ITEMS[1] });
    await slip.locator('input[type="file"]').setInputFiles(PDF);
    await expect(slip.getByText(/Uploaded sample-test-set\.pdf/)).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: "Submit documents", exact: true }).click();
    await expect(page.getByText(/Submitted|submitted|Thank you/).first()).toBeVisible({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager verifies each uploaded document", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /Documents/ }).click();
    await expect(page.getByText(/Submitted, to check|Documents verified/).first()).toBeVisible({ timeout: 20_000 });
    // The optional salary slip first, then the required Aadhaar card: that one completes the request.
    for (const item of [...ITEMS].reverse()) {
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
    await signInAs(page, "vite.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /^Offer/ }).click();
    // A rerun on the same database finds the letter released already (the release button is then disabled).
    const release = page.getByRole("button", { name: "Release offer letter", exact: true });
    await expect(release).toBeVisible({ timeout: 20_000 });
    if (!(await release.isEnabled())) {
      await expect(page.getByText(/Released, awaiting answer|Accepted/).first()).toBeVisible({ timeout: 10_000 });
      return;
    }
    await release.click();
    const dialog = page.getByRole("dialog", { name: "Release offer letter" });
    await dialog.getByLabel(/^Designation/).fill("Software Engineer");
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
    await expect(page.getByText(/VITE\/HR\/OL\/[^\s]+\/0001/).first()).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("hiring manager revises the offer letter before the candidate answers", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, requireState("applicantPath"));
    await page.getByRole("tab", { name: /^Offer/ }).click();
    await page.getByRole("button", { name: "Revise", exact: true }).first().click();
    const dialog = page.getByRole("dialog", { name: "Revise offer letter" });
    await dialog.getByLabel(/^Joining date/).fill("15-02-2027");
    await dialog.getByLabel("Why is the letter revised?").fill("The joining date moved by two weeks.");
    await dialog.getByRole("button", { name: "Preview", exact: true }).click();
    // The first preview converts the letter to PDF (LibreOffice cold start: about 70 s on this machine).
    await expect(dialog.getByLabel("Letter preview", { exact: true })).toBeVisible({ timeout: 150_000 });
    await dialog.getByRole("button", { name: "Release revised letter", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: "Release the revised letter" });
    await expect(confirm.getByText(CANDIDATE_NAME)).toBeVisible();
    await confirm.getByRole("button", { name: "Release letter", exact: true }).click();
    // Releasing converts the letter to PDF again (up to about a minute on this machine).
    await expect(dialog).toHaveCount(0, { timeout: 150_000 });
    await expect(page.getByText("The joining date moved by two weeks.").first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("candidate accepts the offer with the typed name and sees Accepted", async ({ page }) => {
    await openCandidateStatus(page, flow);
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
    await signInAs(page, "vite.hrAdmin");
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
}


// E07: one user, hiring manager in Vite and panel member in VDTC, switches company in the top bar.
test.describe("Vite and VDTC: one person in two companies", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("the hiring manager switches to VDTC in the top bar and has only the panel member's screens there", async ({ page }) => {
    await signInAs(page, "vite.hiringManager");
    await openPath(page, "/c/vite/interviews");
    const primary = page.getByRole("navigation", { name: "Primary" });
    await expect(primary.getByRole("link", { name: "Requisitions" })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: /^Company:/ }).click();
    await page.getByRole("menuitem", { name: /^VDTC/ }).click();
    await expect(page).toHaveURL(/\/c\/vdtc\/interviews/, { timeout: 20_000 });
    await expect(page.getByRole("button", { name: /^Company:\s*VDTC/ })).toBeVisible();
    await expect(primary.getByRole("link", { name: "Interviews" })).toBeVisible();
    await expect(primary.getByRole("link", { name: "Requisitions" })).toHaveCount(0);
    // Back to Vite: the hiring manager's screens return.
    await page.getByRole("button", { name: /^Company:/ }).click();
    await page.getByRole("menuitem", { name: /^VITE/ }).click();
    await expect(primary.getByRole("link", { name: "Requisitions" })).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });
});

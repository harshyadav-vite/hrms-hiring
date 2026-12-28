// C2: the full hiring loop for V. D. Tiwari & Co. (slug vdtc), one serial spec.
// Steps follow the flowchart in the plan. Each step names the screen it drives; a failed step stops the
// rest (serial mode), so the first red step is the first place to look.
//
// Data: the technical admin builds set-up; people are created through /admin/users (see support/users.ts).
// The requisition, job, applicant and offer are created through the UI and carried between steps in `state`.
import { fileURLToPath } from "node:url";
import { test, expect } from "../../support/test";
import type { Locator } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { ensurePerson, signInAs, signInBootstrapAdmin, type PersonSpec } from "../../support/users";
import { switchTo } from "../../support/session";
import { openPath } from "../../support/nav";

const COMPANY = "vdtc";
const OFFER_TEMPLATE = "VDTC offer letter";
const OFFER_DOCX = fileURLToPath(new URL("./fixtures/offer-letter.docx", import.meta.url));

/** A saved secret shows "Replace" instead of the input (SecretInput); open the input first. */
async function replaceSecret(group: Locator): Promise<void> {
  const replace = group.getByRole("button", { name: "Replace", exact: true });
  if ((await replace.count()) > 0) await replace.click();
}
const LEGAL_NAME = "V. D. Tiwari & Co.";
const DOMAIN = "vdtc.co.in";
const SENDER_EMAIL = "recruitment@vdtc.co.in";
const DEPARTMENT = { name: "Audit", code: "AUD" };

const PEOPLE: Record<string, PersonSpec> = {
  "vdtc.hrAdmin": {
    key: "vdtc.hrAdmin",
    fullName: "Meera Iyer",
    email: "meera.iyer@example.com",
    employeeId: "VDTC-HR-001",
    access: [{ slug: COMPANY, code: "VDTC", name: LEGAL_NAME, roles: ["hr_admin"], isDefault: true }],
  },
  "vdtc.recruiter": {
    key: "vdtc.recruiter",
    fullName: "Rohan Desai",
    email: "rohan.desai@example.com",
    employeeId: "VDTC-RC-001",
    access: [{ slug: COMPANY, code: "VDTC", name: LEGAL_NAME, roles: ["recruiter"], isDefault: true }],
  },
  "vdtc.hiringManager": {
    key: "vdtc.hiringManager",
    fullName: "Kavita Menon",
    email: "kavita.menon@example.com",
    employeeId: "VDTC-HM-001",
    access: [
      {
        slug: COMPANY,
        code: "VDTC",
        name: LEGAL_NAME,
        roles: ["hiring_manager"],
        departments: [`${DEPARTMENT.name} (${DEPARTMENT.code})`],
        isDefault: true,
      },
    ],
  },
  "vdtc.panel1": {
    key: "vdtc.panel1",
    fullName: "Arjun Kapoor",
    email: "arjun.kapoor@example.com",
    employeeId: "VDTC-PN-001",
    access: [{ slug: COMPANY, code: "VDTC", name: LEGAL_NAME, roles: ["panel_member"], isDefault: true }],
  },
  "vdtc.panel2": {
    key: "vdtc.panel2",
    fullName: "Nisha Varma",
    email: "nisha.varma@example.com",
    employeeId: "VDTC-PN-002",
    access: [{ slug: COMPANY, code: "VDTC", name: LEGAL_NAME, roles: ["panel_member"], isDefault: true }],
  },
};

// A full set-up or hiring step runs for tens of seconds on this machine: allow 4 minutes per test.
test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("VDTC hiring loop", () => {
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
    await smtp.getByLabel(/^Login name/).fill("mailer@vdtc.co.in");
    await replaceSecret(smtp).then(() => smtp.getByLabel(/^Password/).fill("not-a-real-password-U33"));
    const imap = page.getByRole("group", { name: /Sent copy \(IMAP\)/ });
    await imap.getByLabel(/^Server/).fill("imap.example.com");
    await imap.getByLabel(/^Port/).selectOption("993");
    await imap.getByLabel(/^Security/).selectOption("ssl");
    await imap.getByLabel(/^Login name/).fill("mailer@vdtc.co.in");
    await replaceSecret(imap).then(() => imap.getByLabel(/^Password/).fill("not-a-real-password-U33"));
    await page.getByRole("button", { name: "Save mail server" }).click();
    await page.getByRole("button", { name: "Test connection" }).click();
    await expect(page.getByText(/No mail server was contacted|Test passed/).first()).toBeVisible({ timeout: 30_000 });
  });

  test("technical admin adds and tests the sender (E01 set-up)", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    // Sender: one address on the allowed domain, tested, then made the default. The list shows each
    // sender as a row; the test button is named "Send a test from <address>".
    await openPath(page, `/c/${COMPANY}/settings/senders`);
    const row = page.getByRole("row").filter({ hasText: SENDER_EMAIL });
    const listed = await row.first().waitFor({ state: "visible", timeout: 15_000 }).then(() => true, () => false);
    if (!listed) {
      await page.getByRole("button", { name: "Add sender" }).click();
      const sender = page.getByRole("dialog");
      await sender.getByLabel(/^Display name/).fill("VDTC Recruitment");
      await sender.getByLabel(/^Sender email/).fill(SENDER_EMAIL);
      await sender.getByRole("button", { name: "Save", exact: true }).click();
      await expect(sender).toHaveCount(0, { timeout: 20_000 });
    }
    await expect(row).toBeVisible();
    await page.getByRole("button", { name: `Send a test from ${SENDER_EMAIL}` }).click();
    await expect(page.getByText(/Test message sent|Test passed/).first()).toBeVisible({ timeout: 30_000 });
    const isDefault = await row.getByText("Default", { exact: true }).first().waitFor({ state: "visible", timeout: 3_000 }).then(() => true, () => false);
    if (!isDefault) {
      await page.getByRole("button", { name: `Make ${SENDER_EMAIL} the default` }).click();
    }
    await expect(page.getByRole("row").filter({ hasText: SENDER_EMAIL }).getByText("Default", { exact: true })).toBeVisible();
  });

  test("masters: department AUD for the hiring manager", async ({ page, request }) => {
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

  test("technical admin creates the five VDTC people through Users", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    for (const key of Object.keys(PEOPLE)) {
      await ensurePerson(page, PEOPLE[key] as PersonSpec, request);
    }
    await switchTo(page, "vdtc.hrAdmin");
    await expect(page).not.toHaveURL(/login/);
  });
});

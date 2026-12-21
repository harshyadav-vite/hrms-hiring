// U43 E2E (ADD-COMPANY-PLAN section 8): the technical admin opens "New company..." in the company
// selector, completes the wizard (details, email and branding, masters copied from VDTC, first people)
// and lands on the new company's set-up checklist. Needs the dev stack of this worktree
// (scripts\dev-up.ps1 on hrms_u43, MAIL_TRANSPORT=file). Run with: npx playwright test tests/v16/add-company-wizard.spec.ts
import { expect, test } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInBootstrapAdmin } from "../../support/users";

const stamp = Date.now().toString(36);
const DISPLAY_NAME = `Demo Co ${stamp}`;
const SHORT_CODE = `DC${stamp}`.toUpperCase().slice(0, 16);
const DOMAIN = `demo${stamp}.example.com`;

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("technical admin creates a company from the selector and lands on its set-up", async ({
  page,
  request,
}) => {
  // BUG-U43-13 (owner U42): the wizard people picker asks GET /api/v1/users with pageSize=20, which the
  // server refuses (400; pageSize must be one of 25, 50, 100, 250). The console error fails the page guard.
  test.fail(
    true,
    "BUG-U43-13: wizard people picker GET /api/v1/users?pageSize=20 gets 400 VALIDATION_ERROR",
  );
  await signInBootstrapAdmin(page, request);

  // The selector carries the entry for a technical admin, even with the company they are in.
  await page.getByRole("button", { name: /^Company:/ }).click();
  await page.getByRole("menuitem", { name: /New company/ }).click();

  const wizard = page.getByRole("dialog");
  await expect(
    wizard.getByRole("heading", { name: /Step 1 of 4/ }),
  ).toBeVisible();
  await wizard.getByLabel(/Display name/).fill(DISPLAY_NAME);
  await wizard.getByLabel(/Short code/).fill(SHORT_CODE);
  // The web address is suggested from the name; it becomes the slug and the careers link.
  const slug = await wizard.getByLabel(/Web address/).inputValue();
  expect(slug).toMatch(/^[a-z][a-z0-9-]{1,48}$/);
  await wizard.getByRole("button", { name: "Next" }).click();

  await expect(
    wizard.getByRole("heading", { name: /Step 2 of 4/ }),
  ).toBeVisible();
  await wizard.getByLabel(/Allowed email domains/).fill(DOMAIN);
  await wizard.getByRole("button", { name: "Next" }).click();

  await expect(
    wizard.getByRole("heading", { name: /Step 3 of 4/ }),
  ).toBeVisible();
  // Copy every master kind from VDTC (the v1.6 kinds included) with the one bulk choice.
  await wizard.getByLabel(/Copy everything from/).selectOption("vdtc");
  await wizard
    .getByRole("button", { name: "Apply to every row below" })
    .click();
  await wizard.getByRole("button", { name: "Next" }).click();

  await expect(
    wizard.getByRole("heading", { name: /Step 4 of 4/ }),
  ).toBeVisible();
  // No person is required here (the wizard only warns when there is no HR admin).
  await wizard.getByRole("button", { name: "Create company" }).click();

  // Created: the admin lands on the new company's set-up checklist (mail server first).
  await expect(page).toHaveURL(new RegExp(`/c/${slug}/settings/smtp`), {
    timeout: 30_000,
  });
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  // The company now shows in the selector for its technical admin.
  await page.getByRole("button", { name: /^Company:/ }).click();
  await expect(
    page.getByRole("menuitem", { name: new RegExp(DISPLAY_NAME) }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
});

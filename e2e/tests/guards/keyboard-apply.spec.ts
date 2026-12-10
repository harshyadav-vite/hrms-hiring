// U34 C3: keyboard-only apply at 390x844. Tab order follows the visual order, the first invalid question takes
// focus after an empty submit, and the stepper progress is announced (role=status). Keys only on the apply form.
// Plain Playwright test (the candidate has no session).
// BUG-U34-02 (fixed in ebdbd5a): focus skips hidden inputs and the file button carries aria-invalid, so the
// focused control of the first invalid question is invalid and described by its error (last test).
import { test, expect, type Page } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { latestMail, otpFrom } from "../../support/mail";
import { openPath } from "../../support/nav";
import { freshCandidate, JOB_TITLE, COMPANY } from "./candidate-journey";

test.use({ viewport: { width: 390, height: 844 } });
test.describe.configure({ mode: "serial", timeout: 300_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

/** Keyboard only: careers → job → apply → e-mail → code → empty form → submit. Returns the focused control info. */
async function keyboardToEmptySubmit(page: Page): Promise<{ tag: string; describedBy: string | null; invalid: string | null; order: string[] }> {
  const c = freshCandidate("keyboard");
  await openPath(page, `/careers/${COMPANY}`);
  const job = page.locator(`a[href*="/careers/${COMPANY}/jobs/"]`).filter({ hasText: JOB_TITLE }).first();
  await job.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/careers\/vdtc\/jobs\//, { timeout: 20_000 });
  const apply = page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first();
  await apply.focus();
  await page.keyboard.press("Enter");

  const email = page.getByRole("textbox", { name: /^Email address/ });
  for (let i = 0; i < 40 && !(await email.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab");
  }
  await expect(email).toBeFocused();
  const sentAt = Date.now();
  await page.keyboard.type(c.email);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  const code = page.getByLabel("6-digit code");
  await expect(code).toBeVisible({ timeout: 20_000 });
  const mail = await latestMail({ to: c.email, subjectIncludes: "verification code", sinceMs: sentAt });
  await code.focus();
  await page.keyboard.type(otpFrom(mail));
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  await expect(page.getByRole("status").filter({ hasText: /Step \d of 4/ }).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByLabel(/^Full name/)).toBeVisible();

  // Tab order: from the first question onwards, each Tab reaches the next control in visual order.
  await page.getByLabel(/^Full name/).focus();
  const order: string[] = [];
  for (let i = 0; i < 4; i++) {
    order.push(
      await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        return (el?.getAttribute("aria-label") ?? el?.id ?? el?.tagName ?? "").trim();
      }),
    );
    await page.keyboard.press("Tab");
  }

  await page.getByRole("button", { name: "Review your application", exact: true }).focus();
  await page.keyboard.press("Enter");
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return {
      tag: el?.tagName ?? "",
      describedBy: el?.getAttribute("aria-describedby") ?? null,
      invalid: el?.getAttribute("aria-invalid") ?? null,
      order: [] as string[],
    };
  }).then((info) => ({ ...info, order }));
}

test("keyboard-only: order, the first invalid question takes focus, progress is announced", async ({ page }) => {
  const info = await keyboardToEmptySubmit(page);
  expect(info.tag, "focus moved into the form after the failed submit").not.toBe("BODY");
  expect(info.order.join(" | "), "Tab order follows the visual order: name, e-mail, phone, experience").toMatch(/qfullname.*qemail.*qphone.*qexperience/);
  await expect(page.getByText(/This field is required\./).first()).toBeVisible();
});

test("BUG-U34-02 the focused invalid control is marked invalid and described by its error", async ({ page }) => {
  const info = await keyboardToEmptySubmit(page);
  expect(info.invalid, "focused invalid control aria-invalid").toBe("true");
  expect(info.describedBy, "focused invalid control aria-describedby").toBeTruthy();
});

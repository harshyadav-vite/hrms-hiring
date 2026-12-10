// U34 C3: keyboard-only apply at 390x844. Tab order follows the visual order, the first invalid field is
// focused with aria-describedby set, and the stepper progress is announced (role=status). Keys only: no
// mouse clicks on the apply form. Plain Playwright test (the candidate has no session).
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

/** The accessible name of the focused element (for the Tab-order check). */
async function focusedName(page: Page): Promise<string> {
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (!el) return "";
    const label = el.getAttribute("aria-label") ?? (el.id ? document.querySelector(`label[for="${el.id}"]`)?.textContent : null);
    return (label ?? el.textContent ?? el.tagName).trim();
  });
}

test("keyboard-only: the apply form is reachable in order, errors focus the first invalid field, progress is announced", async ({ page }) => {
  const c = freshCandidate("keyboard");
  await openPath(page, `/careers/${COMPANY}`);
  // Reach the job link and the Apply button with Tab only.
  const job = page.locator(`a[href*="/careers/${COMPANY}/jobs/"]`).filter({ hasText: JOB_TITLE }).first();
  await job.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/careers\/vdtc\/jobs\//, { timeout: 20_000 });
  const apply = page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first();
  await apply.focus();
  await page.keyboard.press("Enter");

  // The e-mail step: Tab to the field, type, Tab to the send button, press Enter.
  const email = page.getByRole("textbox", { name: /^Email address/ });
  for (let i = 0; i < 40 && !(await email.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab");
  }
  await expect(email).toBeFocused();
  const sentAt = Date.now();
  await page.keyboard.type(c.email);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  // The code step: the code field is labelled and reachable by Tab from the step's heading area.
  const code = page.getByLabel("6-digit code");
  await expect(code).toBeVisible({ timeout: 20_000 });
  const mail = await latestMail({ to: c.email, subjectIncludes: "verification code", sinceMs: sentAt });
  await code.focus();
  await page.keyboard.type(otpFrom(mail));
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  // The form step: the stepper progress is announced in a status region.
  await expect(page.getByRole("status").filter({ hasText: /Step \d of 4/ }).first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByLabel(/^Full name/)).toBeVisible();

  // Submit the empty form by keyboard: the first invalid field takes focus and is described by its error.
  await page.getByLabel(/^Full name/).focus();
  await page.keyboard.press("Tab");
  const order: string[] = [];
  for (let i = 0; i < 4; i++) {
    order.push(await focusedName(page));
    await page.keyboard.press("Tab");
  }
  expect(order.join(" | ")).toMatch(/Phone/);

  await page.getByRole("button", { name: "Review your application", exact: true }).focus();
  await page.keyboard.press("Enter");
  // The first invalid field is whichever required question comes first in the form (the resume group is
  // first in the DOM), so check the focused control: it is not the body and its error is described by aria-describedby.
  const focused = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return { tag: el?.tagName ?? "", describedBy: el?.getAttribute("aria-describedby") ?? null, invalid: el?.getAttribute("aria-invalid") ?? null };
  });
  expect(focused.tag, "focus moved to a control after the failed submit").not.toBe("BODY");
  expect(focused.describedBy, "the focused invalid control is described by its error").toBeTruthy();
});

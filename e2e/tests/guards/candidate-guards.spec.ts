// U34 C2 (part): candidate guards. A blacklisted e-mail gets the neutral refusal at the OTP step and no
// mail is written (K03). The blacklist entry is made through the API as a VDTC HR admin (API shortcut).
// Plain Playwright test: the support fixture fails on any console 403, and this refusal answers 403 on purpose.
import { test, expect } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { apiLogin } from "../../support/auth";
import { listMail } from "../../support/mail";
import { demoLogin, openPath } from "./helpers";

const REFUSAL = "We are unable to process your application.";

test.describe.configure({ mode: "serial", timeout: 180_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("a blacklisted e-mail gets the neutral refusal at the code step and no mail is written (K03)", async ({ page, request }) => {
  const blocked = `guard.blocked.${Date.now().toString(36)}@example.com`;
  const hr = demoLogin("hr.vdtc");
  const session = await apiLogin(request, hr.email, hr.password);
  const added = await session.post("/c/vdtc/blacklist", {
    email: blocked,
    reason: "misconduct",
    note: "U34 guard test entry",
  });
  expect(added.status(), "blacklist entry created").toBeLessThan(300);

  const before = listMail().filter((m) => m.to.includes(blocked)).length;

  // A fresh context: no session, as a candidate on a phone would arrive.
  await openPath(page, "/careers/vdtc");
  await page.locator("a[href*='/careers/vdtc/jobs/']").first().click();
  await page.getByRole("link", { name: /^Apply/ }).or(page.getByRole("button", { name: /^Apply/ })).first().click();
  await page.getByRole("textbox", { name: /^Email address/ }).fill(blocked);

  const refused = page.waitForResponse((r) => r.url().includes("/public/otp/send") && r.request().method() === "POST");
  await page.getByRole("button", { name: /^(Send me a code|Resend code)$/ }).click();
  expect((await refused).status()).toBe(403);
  await expect(page.getByText(REFUSAL).first()).toBeVisible({ timeout: 20_000 });
  // The reason is never shown (K01-K03): no wording about the list.
  const body = (await page.locator("body").innerText()).toLowerCase();
  expect(body).not.toContain("blacklist");
  expect(body).not.toContain("blocked");

  const after = listMail().filter((m) => m.to.includes(blocked)).length;
  expect(after, "no verification mail is written for a blacklisted address").toBe(before);
});

// U34 C2: a blacklisted PHONE is refused at submit with the neutral message (K03). The e-mail is new, so
// only the phone matches. The entry is made through the API as a VDTC HR admin (API shortcut).
import { test, expect } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { apiLogin } from "../../support/auth";
import { demoLogin } from "./helpers";
import { REFUSAL, freshCandidate, verifyAndFill, reviewAndSubmit } from "./candidate-journey";

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("a blacklisted phone is refused at submit with the neutral message (K03)", async ({ page, request }) => {
  const c = freshCandidate("phone");
  const hr = demoLogin("hr.vdtc");
  const session = await apiLogin(request, hr.email, hr.password);
  const added = await session.post("/c/vdtc/blacklist", {
    phone: c.phone,
    reason: "no_show_twice",
    note: "U34 guard test: phone refused at submit",
  });
  expect(added.status(), "blacklist phone entry created").toBeLessThan(300);

  await verifyAndFill(page, c);
  await reviewAndSubmit(page);
  await expect(page.getByText(REFUSAL).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/VDTC-[A-Z]+-\d{4}-\d{4}/)).toHaveCount(0);
});

// BUG-U33-04 (owner U04, accounts), intermittent: a signed-in user who reloads or opens a page in a full
// load can be signed out. The refresh after the reload is refused (REFRESH_INVALID / TOKEN_REUSED) in the
// API log. Not reproduced in every run, so this plain check runs on every pass; the flows navigate in-app
// (support/nav.ts) to keep the defect out of their way.
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";

test.describe("VDTC session survives a page reload", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("a signed-in user reloads the page and stays signed in", async ({ page }) => {
    test.fail(true, "BUG-U33-04: a full page reload signs the user out (refresh race, owner U04)");
    await signInAs(page, "vdtc.hiringManager");
    await page.reload();
    await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible({ timeout: 20_000 });
    await expect(page).not.toHaveURL(/\/login/);
  });
});

// U59 guards for v1.6 screens:
//  - a panel-only user (a panel seat on the job, no jobs.view) sees only the Interviews and Details tabs on
//    the job page, with no Edit job action;
//  - a recruiter cannot open the Rehire defaults or the Applicant tags admin pages (permission screen).
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { requireState } from "../../support/state";
import { expectPermissionDenied, openJob } from "../../support/v16/helpers";

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("U59 guards: panel-only job page and admin-only settings", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("a panel-only user sees only Interviews and Details on the job page", async ({ page }) => {
    await signInAs(page, "vdtc.panel1");
    await openJob(page, requireState("jobId"));

    const sections = page.getByRole("tablist", { name: "Job sections" });
    await expect(sections).toBeVisible({ timeout: 20_000 });
    const names = await sections.getByRole("tab").allTextContents();
    expect(names.map((n) => n.trim())).toEqual(["Interviews", "Details"]);
    await expect(page.getByRole("button", { name: "Edit job", exact: true })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: /^Applicants/ })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: /^Overview/ })).toHaveCount(0);
  });

  test("a recruiter cannot open the Rehire defaults page", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    await openPath(page, "/c/vdtc/settings/rehire-defaults");
    await expectPermissionDenied(page);
    await expect(page.getByRole("combobox", { name: /^Stage template/ })).toHaveCount(0);
  });

  test("a recruiter cannot open the applicant tags admin page", async ({ page }) => {
    await signInAs(page, "vdtc.recruiter");
    await openPath(page, "/c/vdtc/settings/tags");
    await expectPermissionDenied(page);
  });
});

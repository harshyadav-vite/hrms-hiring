// U59 flow 4: rehire requisition -> job with the rehire defaults applied.
// The hiring manager raises a Rehire requisition (former employee name and ID), the HR admin approves it,
// the HR admin sets the rehire defaults (link only, the standard short form), and the hiring manager creates
// the job from the requisition: the new-job dialog notes the defaults, and the builder shows the Rehire chip
// with the default visibility on the "Offer and settings" tab.
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";

import { v16 } from "../../support/v16/helpers";
import { expectNoIsoTimestamps } from "../../support/formatters";

const ROLE = "Audit Associate (Rehire)";
const FORMER_NAME = "Ritu Bansal";
const FORMER_ID = "EMP-0457";
const JOB_TITLE = "Audit Associate (Rehire)";

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U59 flow 4: rehire requisition to job with defaults", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("the hiring manager raises a rehire requisition with the former employee and submits it", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, "/c/vdtc/requisitions");
    if (!v16.readState().rehireReqId) {
      await page.getByRole("button", { name: "New requisition" }).first().click(); // the empty list offers a second one
      const dialog = page.getByRole("dialog", { name: "New requisition" });
      await dialog.getByLabel(/^Role title/).fill(ROLE);
      await dialog.getByLabel(/^Department/).selectOption({ label: "Audit (AUD)" });
      await dialog.getByLabel(/^Reason/).selectOption({ label: "Rehire" });
      await dialog.getByLabel(/^Former employee name/).fill(FORMER_NAME);
      await dialog.getByLabel(/^Former employee ID/).fill(FORMER_ID);
      await dialog.getByLabel(/^Openings/).fill("1");
      await dialog.getByLabel(/^Justification/).fill("Former articled assistant returning for the audit season.");
      await dialog.getByRole("button", { name: "Save", exact: true }).click();
      await expect(page.getByText("Requisition saved as a draft").first()).toBeVisible({ timeout: 20_000 });
      await expect(page.getByRole("dialog", { name: "New requisition" })).toHaveCount(0);
    }
    if (!/\/requisitions\/[^/]+$/.test(page.url())) {
      await page.getByRole("gridcell", { name: ROLE, exact: true }).first().click();
    }
    await expect(page).toHaveURL(/\/requisitions\/[^/]+$/);
    const id = new URL(page.url()).pathname.split("/").pop() ?? "";
    v16.saveState({ rehireReqId: id });

    await expect(
      page.getByRole("button", { name: "Edit", exact: true }).or(page.getByText(/Locked: it can no longer be edited|Waiting for approval/)).first(),
    ).toBeVisible({ timeout: 20_000 });
    if ((await page.getByRole("button", { name: "Edit", exact: true }).count()) === 0) return;

    await page.getByRole("button", { name: "Edit", exact: true }).click();
    const edit = page.getByRole("dialog", { name: "Edit requisition" });
    await edit.getByLabel(/^Budget from/).fill("400000");
    await edit.getByLabel(/^Budget to/).fill("600000");
    await edit.getByLabel(/^Target joining/).fill("15-02-2027");
    await edit.getByRole("button", { name: "Save", exact: true }).click();
    await expect(edit).toHaveCount(0, { timeout: 20_000 });

    await page.getByRole("button", { name: "Send for approval", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: "Send for approval?" });
    await confirm.getByRole("button", { name: "Send for approval", exact: true }).click();
    await expect(page.getByText(/Waiting for approval|Sent for approval/).first()).toBeVisible({ timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });

  test("the HR admin approves the rehire requisition", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openPath(page, `/c/vdtc/requisitions/${v16.requireState("rehireReqId")}`);
    // A rerun on the same database finds the requisition approved already: the approve button is gone.
    const approve = page.getByRole("button", { name: "Approve", exact: true });
    const approved = page.getByText(/^Approved/).first();
    await expect(approve.or(approved)).toBeVisible({ timeout: 20_000 });
    if ((await approve.count()) > 0) {
      await approve.click();
      await page.getByRole("alertdialog", { name: /^Approve / }).getByRole("button", { name: "Approve", exact: true }).click();
    }
    await expect(approved).toBeVisible({ timeout: 20_000 });
  });

  test("the HR admin sets the rehire defaults: link only and the standard short form", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openPath(page, "/c/vdtc/settings/rehire-defaults");
    await expect(page.getByRole("radio", { name: /^Link only/ })).toBeVisible({ timeout: 20_000 });

    await page.getByRole("button", { name: "Create a standard short form", exact: true }).click();
    await expect(page.getByRole("combobox", { name: /^Application form/ })).not.toHaveValue("", { timeout: 20_000 });
    await page.getByRole("radio", { name: /^Link only/ }).check();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText(/saved/i).first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("radio", { name: /^Link only/ })).toBeChecked();
  });

  test("the hiring manager creates the job from the requisition and sees the defaults", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    // A rerun on the same database: the requisition already has its job, so open that job instead of creating one.
    const existing = v16.readState().rehireJobId;
    if (existing) {
      await openPath(page, `/c/vdtc/jobs/${existing}/build`);
    } else {
      await openPath(page, "/c/vdtc/jobs");
      await page.getByRole("button", { name: "New job", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "New job post" });
      const option = dialog.locator("option", { hasText: ROLE }).first();
      await option.waitFor({ state: "attached", timeout: 20_000 });
      await dialog.getByLabel(/^Requisition/).selectOption(String(await option.getAttribute("value")));
      await expect(dialog.getByText(/Rehire defaults will be applied/)).toBeVisible({ timeout: 20_000 });
      await dialog.getByLabel(/^Job title/).fill(JOB_TITLE);
      await dialog.getByLabel(/^Openings/).fill("1");
      await dialog.getByRole("button", { name: "Create draft", exact: true }).click();
      await expect(page).toHaveURL(/\/jobs\/[^/]+\/build/, { timeout: 30_000 });
      v16.saveState({ rehireJobId: new URL(page.url()).pathname.split("/")[4] ?? "" });
    }

    await expect(page.getByText("Rehire", { exact: true }).first()).toBeVisible({ timeout: 20_000 });
    await page.getByRole("tab", { name: /Offer and settings/ }).click();
    await expect(page.getByLabel(/^Visibility/)).toHaveValue("link_only", { timeout: 20_000 });
    await expectNoIsoTimestamps(page);
  });
});

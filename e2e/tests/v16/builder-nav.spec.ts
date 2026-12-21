// U59 flow 2: the job builder's Back / Next steps, and the unsaved-changes prompt on a published post.
// The VDTC job is published by the chain (vdtc-job.spec.ts). Editing its description is a gated change:
// it is kept only by "Save and send back to review", so leaving the tab must ask first.
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { requireState } from "../../support/state";
import { openPath } from "../../support/nav";
import { expectNoIsoTimestamps } from "../../support/formatters";
import { BUG_SKILLS_PAGESIZE } from "../../support/v16/helpers";

const builderPath = (jobId: string, tab?: string) =>
  `/c/vdtc/jobs/${jobId}/build${tab ? `?tab=${tab}` : ""}`;

function activeTab(page: Page) {
  return page.getByRole("tab", { selected: true });
}

test.describe.configure({ mode: "serial", timeout: 240_000 });

test.describe("U59 flow 2: builder Back / Next and the unsaved-changes prompt", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("Back and Next walk the six tabs in order and Done ends the last one", async ({ page }) => {
    test.fail(true, BUG_SKILLS_PAGESIZE);
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, builderPath(requireState("jobId")));

    await expect(activeTab(page)).toContainText("Job details", { timeout: 20_000 });
    // First tab: no Back. The next tab is named in the Next button.
    await expect(page.getByRole("button", { name: /^Back/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Next: Application form", exact: true }).click();
    await expect(activeTab(page)).toContainText("Application form");
    await expect(page.getByRole("button", { name: /^Back to Job details/ })).toBeVisible();

    await page.getByRole("button", { name: /^Back to Job details/ }).click();
    await expect(activeTab(page)).toContainText("Job details");

    // Walk forward to the last tab; there Next is replaced by Done.
    for (const next of ["Application form", "Test set", "Panel and scoring", "Documents", "Offer and settings"]) {
      await page.getByRole("button", { name: `Next: ${next}`, exact: true }).click();
      await expect(activeTab(page)).toContainText(next);
    }
    await expect(page.getByRole("button", { name: /^Next:/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Done", exact: true })).toBeVisible();
    await expectNoIsoTimestamps(page);
  });

  test("a gated edit on a published post asks before leaving the tab; Stay keeps it, Discard drops it", async ({ page }) => {
    test.fail(true, BUG_SKILLS_PAGESIZE);
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, builderPath(requireState("jobId"), "details"));
    await expect(activeTab(page)).toContainText("Job details");

    const marker = ` Edit ${Date.now().toString(36)} for the review.`;
    const description = page.getByRole("textbox", { name: /^Description/ });
    await expect(description).toBeVisible({ timeout: 20_000 });
    const before = (await description.innerText()).trim();
    await description.click();
    await page.keyboard.press("End");
    await page.keyboard.type(marker);
    await expect(description).toContainText(marker.trim());

    // Next is a tab change: the prompt must appear and the tab must not change yet.
    await page.getByRole("button", { name: "Next: Application form", exact: true }).click();
    const prompt = page.getByRole("alertdialog", { name: "You have unsaved changes on this tab" });
    await expect(prompt).toBeVisible();
    await expect(prompt.getByRole("button", { name: "Save and send back to review" })).toBeVisible();

    await prompt.getByRole("button", { name: "Stay on this tab", exact: true }).click();
    await expect(prompt).toHaveCount(0);
    await expect(activeTab(page)).toContainText("Job details");
    await expect(description).toContainText(marker.trim());

    // Leave again and discard: the tab changes and the typed edit is gone when the tab comes back.
    await page.getByRole("button", { name: "Next: Application form", exact: true }).click();
    await expect(prompt).toBeVisible();
    await prompt.getByRole("button", { name: "Discard changes", exact: true }).click();
    await expect(activeTab(page)).toContainText("Application form");

    await page.getByRole("button", { name: /^Back to Job details/ }).click();
    await expect(activeTab(page)).toContainText("Job details");
    await expect(page.getByRole("textbox", { name: /^Description/ })).not.toContainText(marker.trim());
    await expect(page.getByRole("textbox", { name: /^Description/ })).toContainText(before.slice(0, 20));
    await expectNoIsoTimestamps(page);
  });
});

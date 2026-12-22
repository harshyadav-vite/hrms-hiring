// U59 flow 6: the reason picker on candidate withdraw, on the status page. A fresh candidate applies,
// opens the status page (after the e-mail code), and withdraws with a reason from the list (the candidate
// withdraw list seeded for VDTC). A second candidate chooses "Other (type it)" and types the reason.
// The public page never shows the reasons list back as internal data; the application ends Withdrawn.
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { expectNoIsoTimestamps } from "../../support/formatters";
import { freshCandidate } from "../guards/candidate-journey";
import { applyChainForm, openStatusWithCode } from "../../support/v16/apply";
import { expectPublicPageLoads, v16 } from "../../support/v16/helpers";

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U59 flow 6: withdraw with a reason from the picker", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("a candidate withdraws and picks a reason from the list", async ({ page }) => {
    await expectPublicPageLoads(page);
    const candidate = freshCandidate("v16-f6a");
    const applied = await applyChainForm(page, candidate);
    v16.saveState({
      applicationNumber: applied.number,
      candidateEmail: candidate.email,
      candidateStatusPath: applied.statusPath,
    });

    await openStatusWithCode(page, v16.requireState("candidateEmail"), v16.requireState("candidateStatusPath"));
    await page.getByRole("button", { name: "Withdraw", exact: true }).click();
    const dialog = page.getByRole("alertdialog", { name: "Withdraw your application?" });
    await expect(dialog).toBeVisible();

    // The list is a select labelled "Reason (optional)" with "Other (type it)" at the end.
    const picker = dialog.getByLabel("Reason (optional)");
    await expect(picker).toBeVisible();
    await picker.selectOption({ label: "Found another job" });
    await dialog.getByRole("button", { name: "Withdraw application", exact: true }).click();

    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("Withdrawn").first()).toBeVisible({ timeout: 30_000 });
    await expectNoIsoTimestamps(page);
  });

  test("a candidate chooses Other and types the reason", async ({ page }) => {
    await expectPublicPageLoads(page);
    const candidate = freshCandidate("v16-f6b");
    const applied = await applyChainForm(page, candidate);
    v16.saveState({
      applicationNumber: applied.number,
      candidateEmail: candidate.email,
      candidateStatusPath: applied.statusPath,
    });

    await openStatusWithCode(page, v16.requireState("candidateEmail"), v16.requireState("candidateStatusPath"));
    await page.getByRole("button", { name: "Withdraw", exact: true }).click();
    const dialog = page.getByRole("alertdialog", { name: "Withdraw your application?" });
    await dialog.getByLabel("Reason (optional)").selectOption({ label: "Other (type it)" });
    const typed = dialog.getByRole("textbox", { name: /Reason/ });
    await typed.fill("Moved to another city");
    await dialog.getByRole("button", { name: "Withdraw application", exact: true }).click();

    await expect(dialog).toHaveCount(0, { timeout: 30_000 });
    await expect(page.getByText("Withdrawn").first()).toBeVisible({ timeout: 30_000 });
  });
});

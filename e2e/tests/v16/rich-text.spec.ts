// U59 flow 3: rich text from the builder to the careers page. The hiring manager formats the description
// (bold, a bulleted list) and pastes an XSS payload (script, img onerror). The gated edit goes back to
// review, the HR admin approves and publishes it, and the public careers page shows the formatting while
// the payload stays inert: no script runs, no img element is rendered.
import { test, expect, type Page } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { signInAs } from "../../support/users";
import { openPath } from "../../support/nav";
import { requireState } from "../../support/state";
import { expectPublicPageLoads, v16 } from "../../support/v16/helpers";
import { expectNoIsoTimestamps } from "../../support/formatters";

const JOB_TITLE = "Audit Associate (Articleship)";
const XSS_PAYLOAD =
  '<p>Safe text after the paste.</p><img src="x" onerror="window.__u59_xss = true"><script>window.__u59_xss = true</script>';

/** Pastes HTML into the focused rich text editor the way a browser paste does (ProseMirror reads clipboardData). */
async function pasteHtml(page: Page, editorName: RegExp, html: string): Promise<void> {
  await page.getByRole("textbox", { name: editorName }).evaluate((el, payload) => {
    const data = new DataTransfer();
    data.setData("text/html", payload);
    data.setData("text/plain", payload.replace(/<[^>]+>/g, " "));
    el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
  }, html);
}

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.describe("U59 flow 3: rich text from the builder to the careers page", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("the hiring manager formats the description and pastes a payload; the edit goes back to review", async ({ page }) => {
    await signInAs(page, "vdtc.hiringManager");
    await openPath(page, `/c/vdtc/jobs/${requireState("jobId")}/build?tab=details`);

    const description = page.getByRole("textbox", { name: /^Description/ });
    await expect(description).toBeVisible({ timeout: 20_000 });
    const marker = `Rich text ${Date.now().toString(36)}`;
    await description.click();
    await page.keyboard.press("Control+A");
    await page.keyboard.type(marker);
    await page.keyboard.press("Control+A");
    // Three rich text fields each have a toolbar: the first one is the description.
    await page.getByRole("button", { name: "Bold", exact: true }).first().click();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter");
    await page.getByRole("button", { name: "Bulleted list", exact: true }).first().click();
    await page.keyboard.type("First point");
    await page.keyboard.press("Enter");
    await page.keyboard.type("Second point");
    await pasteHtml(page, /^Description/, XSS_PAYLOAD);

    const saved = page.waitForResponse(
      (r) => r.request().method() === "PATCH" && /\/jobs\/[^/]+$/.test(new URL(r.url()).pathname),
      { timeout: 30_000 },
    );
    // Two steps by design: the banner button opens the confirmation (the post comes off the careers page),
    // and only that dialog's own button sends the PATCH.
    await page.getByRole("button", { name: "Save and send back to review", exact: true }).click();
    const confirm = page.getByRole("alertdialog", { name: /^Save changes to / });
    await expect(confirm).toBeVisible();
    await confirm.getByRole("button", { name: "Save and send back to review", exact: true }).click();
    expect((await saved).ok()).toBeTruthy();
    v16.saveState({ rtMarker: marker });
    await expectNoIsoTimestamps(page);
  });

  test("the HR admin approves and publishes the edited post", async ({ page }) => {
    await signInAs(page, "vdtc.hrAdmin");
    await openPath(page, `/c/vdtc/jobs/${requireState("jobId")}/build`);

    const approve = page.getByRole("button", { name: "Approve", exact: true });
    // The review bar renders after the job loads: wait for it before choosing a branch (count() does not wait).
    await expect(
      approve.or(page.getByRole("button", { name: "Publish", exact: true })).or(page.getByText(/^Published$/).first()),
    ).toBeVisible({ timeout: 30_000 });
    if ((await approve.count()) > 0) {
      await approve.click();
      await page.getByRole("alertdialog", { name: /^Approve / }).getByRole("button", { name: "Approve", exact: true }).click();
    }
    const publish = page.getByRole("button", { name: "Publish", exact: true });
    await expect(publish.or(page.getByText(/^Published$/).first())).toBeVisible({ timeout: 30_000 });
    if ((await publish.count()) > 0) {
      await publish.click();
      await page.getByRole("alertdialog", { name: /^Publish / }).getByRole("button", { name: "Publish", exact: true }).click();
    }
    await expect(page.getByText(/^Published$/).first()).toBeVisible({ timeout: 30_000 });
  });

  test("the careers page shows the formatting and the payload stays inert", async ({ page }) => {
    // Needs the marker saved by the edit step.
    await expectPublicPageLoads(page);
    await openPath(page, "/careers/vdtc");
    await page.locator('a[href*="/careers/vdtc/jobs/"]').filter({ hasText: JOB_TITLE }).first().click();
    await expect(page.getByRole("heading", { name: JOB_TITLE })).toBeVisible({ timeout: 20_000 });

    const marker = v16.requireState("rtMarker");
    await expect(page.locator("strong").filter({ hasText: marker })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("listitem").filter({ hasText: "First point" })).toBeVisible();
    await expect(page.getByRole("listitem").filter({ hasText: "Second point" })).toBeVisible();

    // The payload: its text may show, but no element from it is rendered and no script ran.
    await expect(page.getByText("Safe text after the paste.")).toBeVisible();
    await expect(page.locator('img[src="x"]')).toHaveCount(0);
    const ran = await page.evaluate(() => (window as unknown as { __u59_xss?: boolean }).__u59_xss === true);
    expect(ran, "the pasted payload must not run").toBe(false);
  });
});

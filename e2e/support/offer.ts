// Offer-letter dialog helper shared by the flows.
import { expect, type Locator } from "@playwright/test";

/**
 * Clicks Preview and waits for the PDF preview. The first conversion after the stack starts is a LibreOffice
 * cold start that can outlast the client's 60-second request timeout ("Check your connection and try again."
 * shows in the dialog while the server finishes the conversion). The converted letter is then cached, so
 * pressing Preview again returns quickly.
 */
export async function previewLetter(dialog: Locator): Promise<void> {
  const preview = dialog.getByLabel("Letter preview", { exact: true });
  const failed = dialog.getByRole("alert").filter({ hasText: "Check your connection" });
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await dialog.getByRole("button", { name: "Preview", exact: true }).click();
    await expect(preview.or(failed).first()).toBeVisible({ timeout: 150_000 });
    if ((await preview.count()) > 0) return;
  }
  await expect(preview).toBeVisible({ timeout: 60_000 });
}

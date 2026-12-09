// Sign-out and user switching for one browser page (the account menu, then the sign-in screen).
import { expect, type Page } from "@playwright/test";
import { signInAs } from "./users";

/** Signs the current user out through the account menu. */
export async function signOut(page: Page): Promise<void> {
  await page.getByRole("button", { name: /\(account menu\)/ }).click();
  await page.getByRole("menuitem", { name: /Sign out/ }).click();
  await expect(page).toHaveURL(/\/login/, { timeout: 20_000 });
}

/** Signs the current user out and signs a seeded person (cache key) in on the same page. */
export async function switchTo(page: Page, key: string): Promise<void> {
  await signOut(page);
  await signInAs(page, key);
}

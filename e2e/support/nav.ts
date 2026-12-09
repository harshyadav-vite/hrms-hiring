// In-app navigation. BUG-U33-01 (refresh without a JSON content type answered 415) is fixed on main
// (a07056a), so a full page load keeps the session and openPath is a plain navigation.
import type { Page } from "@playwright/test";

/** Opens `path` in the app (full page load). */
export async function openPath(page: Page, path: string): Promise<void> {
  await page.goto(path);
}

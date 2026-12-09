// In-app navigation. A full page load (page.goto) after sign-in drops the session while the refresh
// call answers 415 (BUG-U33-01: the client posts /auth/refresh without a JSON content type), so once a
// flow is signed in it moves between screens with the History API, the way a sidebar link does.
// Remove the workaround when BUG-U33-01 is fixed: openPath then only needs page.goto.
import type { Page } from "@playwright/test";

/** Moves the signed-in app to `path` without a reload (router listens to popstate). */
export async function openPath(page: Page, path: string): Promise<void> {
  const onApp = page.url().startsWith(new URL(path, page.url()).origin) && !/\/login/.test(page.url());
  if (!onApp) {
    await page.goto(path);
    return;
  }
  await page.evaluate((target) => {
    window.history.pushState({}, "", target);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
}

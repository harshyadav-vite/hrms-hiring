// In-app navigation. A full page load right after sign-in can lose the session on this stack (BUG-U33-04:
// the refresh that follows the reload is refused and the user is signed out). Once the app shell is
// showing, openPath moves within the single-page app (history push + popstate, which the router handles)
// so the flow keeps its session; a page not yet in the app is loaded normally. The reload itself is
// covered by tests/flows/vdtc-session.spec.ts.
import type { Page } from "@playwright/test";

/** Opens `path` in the app: in-app when the app shell is showing, otherwise a full page load. */
export async function openPath(page: Page, path: string): Promise<void> {
  // A toast stays while the pointer rests on it (sonner pauses on hover) and then covers the next button:
  // park the pointer in the corner so earlier toasts can leave.
  await page.mouse.move(1, 1);
  const inApp = (await page.getByRole("navigation", { name: "Primary" }).count()) > 0;
  if (!inApp) {
    await page.goto(path);
    return;
  }
  await page.evaluate((target) => {
    window.history.pushState(window.history.state, "", target);
    window.dispatchEvent(new PopStateEvent("popstate", { state: window.history.state }));
  }, path);
}

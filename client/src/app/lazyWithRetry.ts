import { lazy, type ComponentType, type LazyExoticComponent } from "react";

const RELOAD_KEY = "hrms-chunk-reload-at";

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Reload once if a chunk is gone (the app was redeployed while this tab was open). */
function reloadOnce(): boolean {
  try {
    const last = Number(window.sessionStorage.getItem(RELOAD_KEY) ?? "0");
    if (Date.now() - last < 30_000) return false;
    window.sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
    window.location.reload();
    return true;
  } catch {
    return false;
  }
}

/**
 * React.lazy that survives a stale chunk after a deploy: retry the import twice, then reload the page
 * once (a loop guard keeps it from reloading forever), then let the route error boundary explain.
 */
export function lazyWithRetry(
  load: () => Promise<{ default: ComponentType }>,
  retries = 2,
): LazyExoticComponent<ComponentType> {
  return lazy(async () => {
    let lastError: unknown;
    for (let attempt = 0; attempt <= retries; attempt++) {
      try {
        return await load();
      } catch (error) {
        lastError = error;
        if (attempt < retries) await wait(400 * (attempt + 1));
      }
    }
    if (reloadOnce()) return new Promise<never>(() => undefined); // page is reloading
    throw lastError;
  });
}

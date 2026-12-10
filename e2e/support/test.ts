// The test object every flow imports. It adds two guards to the stock Playwright `page`:
//  - console and page errors fail the test (allow-list below for known, expected 401s on sign-in checks);
//  - a failing test keeps a full-page screenshot under test-results/u33-shots/ for the report.
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test as base, type ConsoleMessage, type Page, type Response } from "@playwright/test";

/**
 * Console messages that are expected on a signed-out or first-visit page. Each rule names why it exists.
 * A rule with a `bug` is a known defect: it stays allow-listed so every flow is not failed by the same
 * noise, and the id is attached to the test as an annotation. Remove the rule when the bug is fixed.
 */
const EXPECTED_CONSOLE: ReadonlyArray<{ readonly status: number; readonly path: RegExp; readonly bug?: string; readonly why: string }> = [
  // The app probes /me and /auth/refresh before anyone signs in; the 401 is the correct answer.
  { status: 401, path: /\/api\/v1\/(me|auth\/refresh)(\?|$)/, why: "signed-out probe answers 401" },
  // The browser asks for /favicon.ico on every page; the app ships no icon file. Browser noise, not an app error.
  { status: 404, path: /\/favicon\.ico(\?|$)/, why: "browser favicon request (no icon file shipped)" },
  // The status page answers 401 until the candidate has entered the code sent to them (the page then asks for it).
  { status: 401, path: /\/api\/v1\/public\/applications\//, why: "status page asks for a code before showing the application" },
  // A second code inside the resend cooldown is refused (429 OTP_RESEND_TOO_SOON); the flow then reads the code sent a moment earlier.
  { status: 429, path: /\/api\/v1\/public\/otp\/send(\?|$)/, why: "OTP resend cooldown (expected when a flow asks for a second code)" },
];

/**
 * Network noise that is not the app: a browser extension or proxy calling a host that does not resolve
 * here, and requests aborted when the browser closes at the end of a test. Ignored, not hidden: only the
 * app's own origins (localhost / 127.0.0.1) count as app errors.
 */
function isEnvironmentNoise(message: ConsoleMessage): boolean {
  const text = message.text();
  const url = message.location().url;
  if (/ERR_NETWORK_IO_SUSPENDED/.test(text)) return true;
  // Antivirus web protection injects calls to its own host into pages on this machine.
  if (/kaspersky-labs\.com/.test(text) || /kaspersky-labs\.com/.test(url)) return true;
  if (/ERR_NAME_NOT_RESOLVED/.test(text) && !/localhost|127\.0\.0\.1/.test(text)) return true;
  return false;
}

function allowedRule(message: ConsoleMessage, responses: ReadonlyMap<string, number>) {
  const url = message.location().url;
  const status = Number(/status of (\d{3})/.exec(message.text())?.[1] ?? responses.get(url) ?? 0);
  return EXPECTED_CONSOLE.find((rule) => rule.status === status && rule.path.test(url));
}

const shotsDir = fileURLToPath(new URL("../test-results/u33-shots/", import.meta.url));

export const test = base.extend<{ page: Page }>({
  page: async ({ page }, use, testInfo) => {
    const problems: string[] = [];
    const known = new Set<string>();
    const statuses = new Map<string, number>();
    page.on("response", (response: Response) => {
      if (response.status() >= 400) statuses.set(response.url(), response.status());
    });
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      if (isEnvironmentNoise(message)) return;
      const rule = allowedRule(message, statuses);
      if (!rule) problems.push(`console: ${message.text()} (${message.location().url || "no url"})`);
      else if (rule.bug) known.add(`${rule.bug}: ${rule.why}`);
    });
    page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));

    await use(page);
    for (const note of known) testInfo.annotations.push({ type: "known-bug", description: note });

    if (testInfo.status === "failed" || testInfo.status === "timedOut") {
      try {
        mkdirSync(shotsDir, { recursive: true });
        const file = `${shotsDir}${testInfo.titlePath.join(" > ").replace(/[^\w]+/g, "_").slice(-120)}.png`;
        await page.screenshot({ path: file, fullPage: true });
        testInfo.annotations.push({ type: "screenshot", description: file });
      } catch {
        // The page may already be closed; the failure itself is still reported.
      }
    }
    expect(problems, "console or page errors during the test").toEqual([]);
  },
});

export { expect };
export type { Page };

// U28 C4: candidate apply journey on a phone viewport (W3 units together), through the browser.
//
// Intended flow (brief C4): open /careers/vdtc and a published job on a 390x844 viewport; send the
// apply code, read it from the newest .eml for the address in MAIL_FILE_DIR; fill the form with the
// keyboard only; upload the resume; submit; open the status link from the confirmation mail; confirm
// the interview. axe-core runs on the apply and status pages; only serious and critical findings fail.
//
// Status: SKIPPED. The dev stack for this worktree (API DJANGO_PORT 8128, client VITE_PORT 5228,
// database hrms_u28, MAIL_TRANSPORT=file) was not running in this session, and the apply and status
// screens were not yet driven against a live stack, so the journey always skips with its reason
// instead of passing empty. See e2e/tests/w3/README.md for how to start the stack.
import { test, expect } from "@playwright/test";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const apiUrl = process.env.API_URL ?? `http://127.0.0.1:${process.env.DJANGO_PORT ?? "8128"}`;
const mailDir = process.env.MAIL_FILE_DIR ?? "";

async function stackIsUp(): Promise<boolean> {
  try {
    const response = await fetch(`${apiUrl}/healthz`, { signal: AbortSignal.timeout(3000) });
    return response.status === 200;
  } catch {
    return false;
  }
}

// The newest .eml in MAIL_FILE_DIR that is addressed to ``address``; its text, or "" when none.
export function newestMailFor(address: string): string {
  if (!mailDir) return "";
  const files = readdirSync(mailDir)
    .filter((name) => name.endsWith(".eml"))
    .map((name) => join(mailDir, name))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const file of files) {
    const text = readFileSync(file, "utf-8");
    if (text.toLowerCase().includes(`to: ${address}`.toLowerCase())) return text;
  }
  return "";
}

test.use({ viewport: { width: 390, height: 844 }, channel: "msedge" });

test.describe("candidate apply journey on a phone (W3)", () => {
  let skipReason = "";

  test.beforeAll(async () => {
    if (!(await stackIsUp())) {
      skipReason = `dev stack not running at ${apiUrl} (start scripts\\dev-up.ps1 on hrms_u28 with MAIL_TRANSPORT=file first)`;
    }
  });

  test("apply, upload, submit, open the status link and confirm the interview", async ({ page }) => {
    test.skip(true, skipReason || "journey body not written against a live stack: see the header comment");
    expect(page).toBeTruthy();
  });
});

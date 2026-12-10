// The candidate's status page. The first verified code sets the trusted-device cookie (hrms_cd, 30 days);
// the flow keeps that cookie so later steps open the page without another code (the server allows 5 codes
// per e-mail per hour and one per 60 seconds). When the cookie is missing or refused, the page asks for a
// code and this helper reads it from the mail outbox, waiting out the 60-second resend rule once.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type Cookie, type Page } from "@playwright/test";
import { latestMail, otpFrom } from "./mail";
import { openPath } from "./nav";
import { requireState as vdtcRequireState, type FlowStateApi } from "./state";

const cacheDir = fileURLToPath(new URL("./.cache/", import.meta.url));

/** One device-cookie file per company flow (the VDTC flow keeps the original name). */
function cookieFileFor(flow?: FlowStateApi): string {
  return `${cacheDir}candidate-device${flow && flow.namespace !== "vdtc" ? `-${flow.namespace}` : ""}.json`;
}
const DEVICE_COOKIE = "hrms_cd";

function savedCookies(flow?: FlowStateApi): Cookie[] {
  const cookieFile = cookieFileFor(flow);
  if (!existsSync(cookieFile)) return [];
  return JSON.parse(readFileSync(cookieFile, "utf8")) as Cookie[];
}

/** Keeps the trusted-device cookie of this browser context for the later steps. */
export async function rememberCandidateDevice(page: Page, flow?: FlowStateApi): Promise<void> {
  const cookieFile = cookieFileFor(flow);
  const device = (await page.context().cookies()).filter((c) => c.name === DEVICE_COOKIE);
  if (device.length === 0) return;
  mkdirSync(dirname(cookieFile), { recursive: true });
  writeFileSync(cookieFile, JSON.stringify(device), { encoding: "utf8", mode: 0o600 });
}

/** Opens the candidate's status page and gets past the e-mail code step (trusted device or a fresh code). */
export async function openCandidateStatus(page: Page, flow?: FlowStateApi): Promise<void> {
  const requireState = flow ? flow.requireState : vdtcRequireState;
  const saved = savedCookies(flow);
  if (saved.length > 0) await page.context().addCookies(saved);
  const statusPath = requireState("candidateStatusPath");
  const codeStep = page.getByRole("heading", { name: "Check your email" });
  const content = page.getByText(requireState("applicationNumber")).first();
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const sentAt = Date.now();
    const sent = page.waitForResponse((r) => r.url().includes("/public/otp/send") && r.request().method() === "POST", { timeout: 15_000 }).then(
      (r) => r.status(),
      () => 0,
    );
    await openPath(page, statusPath);
    await expect(codeStep.or(content).first()).toBeVisible({ timeout: 20_000 });
    if ((await codeStep.count()) === 0) return;
    const status = await sent;
    if (status === 429) {
      // Inside the 60-second resend rule: wait it out and load the page again for a fresh code.
      await page.waitForTimeout(62_000);
      continue;
    }
    const mail = await latestMail({ to: requireState("candidateEmail"), subjectIncludes: "verification code", sinceMs: sentAt });
    await page.getByLabel("6-digit code").fill(otpFrom(mail));
    await page.getByRole("button", { name: "Verify", exact: true }).click();
    await expect(codeStep).toHaveCount(0, { timeout: 20_000 });
    await rememberCandidateDevice(page, flow);
    return;
  }
  throw new Error("The candidate status page still asks for a code after waiting out the resend rule.");
}

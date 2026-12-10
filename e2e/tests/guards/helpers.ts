// Helpers for the U34 guard specs. Demo users come from `manage.py seed_demo --size small`
// (one shared DEMO_PASSWORD in the git-ignored worktree .env). The password is read here and never printed.
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import { loginAs } from "../../support/auth";
import { openPath } from "../../support/nav";

export type DemoKey =
  | "rec.vdtc" | "rec.vite" | "both.recruiter"
  | "hr.vdtc" | "hr.vite" | "hm1.vdtc" | "hm1.vite" | "hm2.vdtc"
  | "panel1.vdtc" | "panel2.vdtc";

const EMAIL: Record<DemoKey, string> = {
  "rec.vdtc": "demo.rec@vdtc.co.in",
  "rec.vite": "demo.rec@vite.co.in",
  "both.recruiter": "demo.both@vdtc.co.in",
  "hr.vdtc": "demo.hr@vdtc.co.in",
  "hr.vite": "demo.hr@vite.co.in",
  "hm1.vdtc": "demo.hm1@vdtc.co.in",
  "hm1.vite": "demo.hm1@vite.co.in",
  "hm2.vdtc": "demo.hm2@vdtc.co.in",
  "panel1.vdtc": "demo.panel1@vdtc.co.in",
  "panel2.vdtc": "demo.panel2@vdtc.co.in",
};

export function demoPassword(): string {
  const file = fileURLToPath(new URL("../../../.env", import.meta.url));
  if (!existsSync(file)) throw new Error("Worktree .env is missing (run new-worktree.ps1).");
  const match = /^DEMO_PASSWORD=(.+)$/m.exec(readFileSync(file, "utf8"));
  if (!match?.[1]) throw new Error("DEMO_PASSWORD is not set in the worktree .env.");
  return match[1].trim();
}

/** Signs a seeded demo user in through the sign-in screen. */
export async function signInDemo(page: Page, key: DemoKey): Promise<void> {
  await loginAs(page, EMAIL[key], demoPassword());
}

/** Visible primary-menu labels, in order. */
export async function menuLabels(page: Page): Promise<string[]> {
  const items = page.getByRole("navigation", { name: "Primary" }).getByRole("link");
  return (await items.allInnerTexts()).map((t) => t.trim()).filter(Boolean);
}

export { openPath };

/** Email and password of a seeded demo user (for API shortcuts only). */
export function demoLogin(key: DemoKey): { email: string; password: string } {
  return { email: EMAIL[key], password: demoPassword() };
}

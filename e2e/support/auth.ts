// Sign-in helpers. loginAs drives the real sign-in screen; apiAs signs in through the API for
// API-shortcut set-up only (see support/README.md).
import { randomBytes, randomUUID } from "node:crypto";
import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { apiBase } from "./env";

/** A password that meets the server rules (12+ characters, not a common password) and is unique per call. */
export function newPassword(): string {
  return `U33-${randomBytes(9).toString("base64url")}-Aa1!`;
}

export interface LoginResult {
  /** The password that works after sign-in (differs from the input when the forced change ran). */
  readonly password: string;
  /** True when the forced first password change (C08) was completed during this sign-in. */
  readonly changedPassword: boolean;
}

/**
 * Sign in through /login. When the account must change its password first (bootstrap admin, C08),
 * set a new one and sign in with it. Resolves once the app shell (not /login or /change-password) is shown.
 */
export async function loginAs(page: Page, email: string, password: string): Promise<LoginResult> {
  await page.goto("/login");
  await page.getByLabel(/^Email/).fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).not.toHaveURL(/\/login/, { timeout: 20_000 });
  if (!/change-password/.test(page.url())) {
    await settleSignedIn(page);
    return { password, changedPassword: false };
  }

  const next = newPassword();
  await page.getByLabel(/^Current password/).fill(password);
  await page.getByLabel(/^New password/).fill(next);
  await page.getByLabel(/^Confirm new password/).fill(next);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page).not.toHaveURL(/change-password/, { timeout: 20_000 });
  await settleSignedIn(page);
  return { password: next, changedPassword: true };
}

/**
 * After sign-in the app redirects to the default company screen once /me has loaded. Wait for the
 * app shell and for that redirect, so a later openPath() is not overwritten by it. (No networkidle:
 * the shell polls notifications, so the network never goes idle.)
 */
async function settleSignedIn(page: Page): Promise<void> {
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible({ timeout: 20_000 });
  // The default-company redirect lands on /c/<slug>/... or /admin/...; wait for it.
  await expect(page).toHaveURL(/\/(c|admin)\//, { timeout: 20_000 });
}

export interface ApiSession {
  readonly request: APIRequestContext;
  readonly accessToken: string;
  /** Writes need an Idempotency-Key (server rule); this helper adds one per call. */
  post(path: string, data?: unknown): Promise<import("@playwright/test").APIResponse>;
  patch(path: string, data?: unknown): Promise<import("@playwright/test").APIResponse>;
  get(path: string): Promise<import("@playwright/test").APIResponse>;
}

/** Sign in through the API and return a session with a bearer token. API shortcut only. */
export async function apiLogin(
  request: APIRequestContext,
  email: string,
  password: string,
): Promise<ApiSession> {
  const response = await request.post(`${apiBase}/auth/login`, { data: { email, password } });
  if (!response.ok()) {
    throw new Error(`API sign-in failed for a seeded account (HTTP ${response.status()})`);
  }
  const body = (await response.json()) as { accessToken?: string; access_token?: string };
  const accessToken = body.accessToken ?? body.access_token;
  if (!accessToken) throw new Error("API sign-in returned no access token");
  const auth = { Authorization: `Bearer ${accessToken}` };

  const write = (method: "post" | "patch") => async (path: string, data?: unknown) =>
    request[method](`${apiBase}${path}`, {
      headers: { ...auth, "Idempotency-Key": randomUUID() },
      data: data ?? {},
    });

  return {
    request,
    accessToken,
    post: write("post"),
    patch: write("patch"),
    get: (path) => request.get(`${apiBase}${path}`, { headers: auth }),
  };
}


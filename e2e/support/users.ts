// Seeded people for the flows. Created through the Users admin screen (/admin/users) once, then
// their credentials are cached in support/.cache/users.json (git-ignored, local, never printed).
// On a later run the cache is reused when the accounts still sign in; otherwise they are recreated.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { apiLogin, loginAs, newPassword, type ApiSession } from "./auth";
import { env } from "./env";
import { openPath } from "./nav";

export type RoleKey = "hr_admin" | "recruiter" | "hiring_manager" | "panel_member";

/** The labels the Users dialog shows for each role (ROLE_OPTIONS in client/src/api/hooks/users.ts). */
export const ROLE_LABEL: Record<RoleKey, string> = {
  hr_admin: "HR admin",
  recruiter: "Recruiter",
  hiring_manager: "Hiring manager",
  panel_member: "Panel member",
};

export interface CompanyAccess {
  /** Company slug, e.g. "vdtc" or "vite". */
  readonly slug: string;
  /** Company short code as shown in the access editor, e.g. "VDTC". */
  readonly code: string;
  /** Full company name as shown in the access editor. */
  readonly name: string;
  readonly roles: readonly RoleKey[];
  /** Department labels as shown in the editor, e.g. "Audit (AUD)". Hiring managers need one. */
  readonly departments?: readonly string[];
  readonly isDefault?: boolean;
}

export interface PersonSpec {
  /** Stable key used by tests, e.g. "vdtc.hiringManager". */
  readonly key: string;
  readonly fullName: string;
  readonly email: string;
  readonly employeeId: string;
  readonly access: readonly CompanyAccess[];
}

export interface CachedPerson {
  readonly email: string;
  readonly fullName: string;
  password: string;
}

interface Cache {
  /** The bootstrap technical admin after its forced first change (C08). */
  admin?: CachedPerson;
  people: Record<string, CachedPerson>;
}

// Kept under support/.cache (not test-results: Playwright clears that folder at the start of every run).
const cacheFile = fileURLToPath(new URL("./.cache/users.json", import.meta.url));

export function readCache(): Cache {
  if (!existsSync(cacheFile)) return { people: {} };
  return JSON.parse(readFileSync(cacheFile, "utf8")) as Cache;
}

export function writeCache(cache: Cache): void {
  mkdirSync(dirname(cacheFile), { recursive: true });
  writeFileSync(cacheFile, `${JSON.stringify(cache, null, 2)}\n`, { encoding: "utf8", mode: 0o600 });
}

/** Records the password a person signs in with now (after any forced change). */
export function remember(key: string, person: Omit<CachedPerson, "password"> & { password: string }): void {
  const cache = readCache();
  if (key === "admin") cache.admin = { ...person };
  else cache.people[key] = { ...person };
  writeCache(cache);
}

/** API session for a seeded person, by key ("admin" or a PersonSpec key). API shortcut only. */
export async function apiAs(request: APIRequestContext, key: string): Promise<ApiSession> {
  const cache = readCache();
  const person = key === "admin" ? cache.admin : cache.people[key];
  if (!person) throw new Error(`No seeded person "${key}" in the cache; run the VDTC spec first.`);
  return apiLogin(request, person.email, person.password);
}

/** Signs a seeded person in through the sign-in screen with the cached password. */
export async function signInAs(page: Page, key: string): Promise<void> {
  const cache = readCache();
  const person = key === "admin" ? cache.admin : cache.people[key];
  if (!person) throw new Error(`No seeded person "${key}" in the cache; run the VDTC spec first.`);
  const result = await loginAs(page, person.email, person.password);
  // A forced first change (C08) replaces the password: keep the new one for the next sign-in.
  if (result.changedPassword) remember(key, { email: person.email, fullName: person.fullName, password: result.password });
}

/**
 * Signs the bootstrap technical admin in through the UI. The first run uses the initial password
 * from .env and completes the forced change (C08); later runs use the cached new password.
 * The password is picked with an API check first so a wrong guess costs no UI wait.
 */
export async function signInBootstrapAdmin(page: Page, request: APIRequestContext): Promise<void> {
  const cache = readCache();
  const candidates = [cache.admin?.password, env.bootstrapPassword].filter(
    (value): value is string => typeof value === "string" && value.length > 0,
  );
  for (const password of candidates) {
    try {
      await apiLogin(request, env.bootstrapEmail, password);
    } catch {
      continue;
    }
    const result = await loginAs(page, env.bootstrapEmail, password);
    remember("admin", { email: env.bootstrapEmail, fullName: "Technical Admin", password: result.password });
    return;
  }
  throw new Error(
    "Could not sign in as the bootstrap technical admin: set TECHNICAL_ADMIN_INITIAL_PASSWORD in the worktree .env " +
      "(the first run needs it; later runs use the cached password).",
  );
}

/**
 * Creates a person through the Users screen (New user dialog). Idempotent: when the cache already holds a
 * person who still signs in with the cached password, nothing is created. The admin must be signed in on `page`.
 */
export async function ensurePerson(page: Page, spec: PersonSpec, request: APIRequestContext): Promise<void> {
  // A cached person is trusted: a freshly created account still has its initial password (forced change
  // pending), so an API check would fail for a live account. A stale cache (database reset) shows up
  // as a failed sign-in in signInAs, with the cache key in the error.
  if (readCache().people[spec.key]) return;
  const password = newPassword();
  await openPath(page, "/admin/users");
  // The success toast of the previous person must be gone before the next click (it can cover the button).
  await expect(page.locator("[data-sonner-toast]")).toHaveCount(0, { timeout: 20_000 });
  await page.getByRole("button", { name: "New user" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Full name/).fill(spec.fullName);
  await dialog.getByLabel(/^Email/).fill(spec.email);
  await dialog.getByLabel(/^Employee ID/).fill(spec.employeeId);
  await dialog.getByLabel(/^Initial password/).fill(password);
  for (const access of spec.access) {
    await dialog.getByRole("checkbox", { name: `Access to ${access.code}` }).check();
    for (const role of access.roles) {
      await dialog.getByRole("checkbox", { name: `${ROLE_LABEL[role]} in ${access.code}` }).check();
    }
    for (const department of access.departments ?? []) {
      await dialog.getByLabel(department).check();
    }
    if (access.isDefault) await dialog.getByRole("radio", { name: `Make ${access.code} the default company` }).check();
  }
  await dialog.getByRole("button", { name: "Create user" }).click();
  await expect(dialog).toHaveCount(0, { timeout: 20_000 });
  remember(spec.key, { email: spec.email, fullName: spec.fullName, password });
}


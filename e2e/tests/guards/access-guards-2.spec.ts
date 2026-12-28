// U34 C1 (part 2): a user with no company, removing a company takes effect on the user's next click, the
// hiring manager sees only own-department jobs (E05, API check), and no Publish for the hiring manager (UI check).
// Admin set-up goes through the Users screen (ensurePerson) and the companies API; demo users come from seed_demo.
import { test, expect } from "@playwright/test";
import { assertStackUp } from "../../support/stack";
import { apiLogin } from "../../support/auth";
import { apiBase } from "../../support/env";
import { ensurePerson, signInBootstrapAdmin, signInAs, readCache, type PersonSpec } from "../../support/users";
import { demoLogin, openPath, signInDemo } from "./helpers";

const NO_COMPANY = "Your account has no company access yet. Contact the administrator.";
const NO_ACCESS = "You don't have access to this company";
const stamp = Date.now().toString(36);

const noCompany: PersonSpec = {
  key: `guard.nocompany.${stamp}`,
  fullName: "Guard No Company",
  email: `guard.nocompany.${stamp}@example.com`,
  employeeId: `G-NC-${stamp}`,
  access: [],
};
const leaver: PersonSpec = {
  key: `guard.leaver.${stamp}`,
  fullName: "Guard Leaver",
  email: `guard.leaver.${stamp}@example.com`,
  employeeId: `G-LV-${stamp}`,
  access: [{ slug: "vdtc", code: "VDTC", name: "V. D. Tiwari & Co.", roles: ["recruiter"] }],
};

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("a user with no company is refused at sign-in with the no-company message", async ({ page, request }) => {
  await signInBootstrapAdmin(page, request);
  await ensurePerson(page, noCompany, request);
  await page.context().clearCookies();
  // The refusal comes at sign-in (sessions.py: NO_COMPANY_ACCESS after the password was right), so the
  // user stays on /login with the alert. loginAs would wait for the app shell and cannot be used here.
  const cached = readCache().people[noCompany.key];
  if (!cached) throw new Error("No cached password for the no-company user");
  await page.goto("/login");
  await page.getByLabel(/^Email/).fill(noCompany.email);
  await page.getByLabel(/^Password/).fill(cached.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: NO_COMPANY })).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveURL(/\/login/);
});

test("removing a company takes effect on the user's next click", async ({ page, browser, request }) => {
  await signInBootstrapAdmin(page, request);
  await ensurePerson(page, leaver, request);
  // The leaver is signed in on a second browser and opens VDTC first.
  const leaverCtx = await browser.newContext();
  const leaverPage = await leaverCtx.newPage();
  await signInAs(leaverPage, leaver.key);
  await openPath(leaverPage, "/c/vdtc/requisitions");
  await expect(leaverPage.getByRole("heading", { level: 1, name: "Requisitions" })).toBeVisible({ timeout: 20_000 });

  // The admin removes VDTC through the companies API (the Users screen makes the same call).
  const admin = readCache().admin;
  if (!admin) throw new Error("No cached bootstrap admin");
  const adminApi = await apiLogin(request, admin.email, admin.password);
  const listed = await adminApi.get(`/users?search=${encodeURIComponent(leaver.email)}`);
  expect(listed.ok(), "user list for the admin").toBeTruthy();
  // Paginated list: the rows are under "results" (core/pagination.py).
  const body = (await listed.json()) as { results?: { id: string; email: string }[] };
  const row = (body.results ?? []).find((u) => u.email === leaver.email);
  expect(row, "leaver in the user list").toBeTruthy();
  const removed = await request.put(`${apiBase}/users/${row?.id}/companies`, {
    headers: { Authorization: `Bearer ${adminApi.accessToken}`, "Idempotency-Key": `u34-remove-${stamp}` },
    data: { companies: [] },
  });
  expect(removed.status(), "remove the company").toBeLessThan(300);

  // The open session still holds its old menu (the client refreshes the user only on session events), so the
  // change lands on the next request the leaver makes: the server refuses it with 403 (company not assigned).
  const denied = leaverPage.waitForResponse((r) => r.url().includes("/api/v1/c/vdtc/requisitions") && r.status() === 403, {
    timeout: 20_000,
  });
  await leaverPage.getByRole("main").getByRole("searchbox").first().fill("u34"); // the table search, not "Find a screen"
  expect((await denied).status()).toBe(403);
  // A fresh load sees the new access: the access refusal (or the no-company page).
  await leaverPage.goto("/c/vdtc/requisitions");
  await expect(leaverPage.getByText(new RegExp(`${NO_ACCESS}|no company access yet`)).first()).toBeVisible({ timeout: 20_000 });
  await leaverCtx.close();
});

// E05: the hiring manager's job list is a subset of the recruiter's (who sees all company jobs, E06) and
// strictly smaller when the company has jobs outside the manager's departments. The department of each job is
// not in the list payload, so the own-department rule itself is checked in the UI by the department names
// (see README: QUESTION-U34-01).
test("the hiring manager sees a subset of the company's jobs (E05 / E06)", async ({ request }) => {
  const hm = demoLogin("hm1.vdtc");
  const rec = demoLogin("rec.vdtc");
  const hmApi = await apiLogin(request, hm.email, hm.password);
  const recApi = await apiLogin(request, rec.email, rec.password);
  const hmJobs = (await (await hmApi.get("/c/vdtc/jobs")).json()) as { results: { id: string }[] };
  const recJobs = (await (await recApi.get("/c/vdtc/jobs")).json()) as { results: { id: string }[] };
  const all = new Set(recJobs.results.map((j) => j.id));
  expect(hmJobs.results.length, "hiring manager job list").toBeGreaterThan(0);
  for (const job of hmJobs.results) {
    expect(all.has(job.id), `job ${job.id} is a company job`).toBe(true);
  }
  expect(hmJobs.results.length).toBeLessThanOrEqual(recJobs.results.length);
});

test("the hiring manager has no Publish button on a job", async ({ page }) => {
  await signInDemo(page, "hm1.vdtc");
  await openPath(page, "/c/vdtc/jobs");
  const rows = page.getByRole("grid", { name: "Jobs list" }).getByRole("row");
  // Wait for the first data row (row 0 is the header): the list loads after the page opens.
  await expect(rows.nth(1)).toBeVisible({ timeout: 20_000 });
  const count = await rows.count();
  expect(count, "at least one job row").toBeGreaterThan(1);
  for (let i = 1; i < Math.min(count, 4); i++) {
    await rows.nth(i).click();
    // A draft opens the builder (tab "1 · ..."), a live post opens the job page (v1.6, tab "Overview").
    await expect(
      page.getByRole("tab", { name: /^1 · / }).or(page.getByRole("tab", { name: "Overview" })),
    ).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "Publish", exact: true })).toHaveCount(0);
    await openPath(page, "/c/vdtc/jobs");
  }
});

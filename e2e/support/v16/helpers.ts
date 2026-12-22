// Shared helpers for the v1.6 E2E flows (U59). Flows reuse the VDTC chain's seeded people and job
// (support/users.ts, support/state.ts) and the candidate helpers of the guard suite. Only stable
// selectors: roles, names and labels. No fixed sleeps: every wait is on a visible state or a response.
import { expect, type Page } from "../../support/test";
import { openPath } from "../../support/nav";
import { stateFor } from "../../support/state";

export const COMPANY = "vdtc";

/** Ids and facts this unit's flows create (support/.cache/v16-state.json, git-ignored). */
export const v16 = stateFor("v16");

/** The published VDTC job from the chain (vdtc-job.spec.ts keeps its id in vdtc-state.json). */
export const JOB_TITLE = "Audit Associate (Articleship)";

/**
 * Known defects that block flows. A test that cannot pass because of one is marked with test.fail(true, id)
 * (protocol: keep the test, mark it expected to fail). Remove the mark when the bug is fixed.
 */
export const BUG_SKILLS_PAGESIZE =
  "BUG-U59-01 (U53/U44 client masterLists.ts useSkillSuggestions): job builder sends GET masters/skills?pageSize=20; " +
  "server accepts only 25/50/100/250 (core/pagination.py) and answers 400, so every builder page logs an error";
export const BUG_PUBLIC_CORS =
  "BUG-U59-02 (client api/client.ts withCredentials + server core/middleware.py public rule): the SPA on its own origin " +
  "(VITE_API_URL, dev) calls /api/v1/public/* with credentials; public responses never allow credentials, so the browser " +
  "blocks the careers, apply and status pages. Same-origin (production via nginx) is unaffected";

export type JobView ="overview" | "applicants" | "interviews" | "details";

export function jobPath(jobId: string, view?: JobView, extra = ""): string {
  const query = view ? `?view=${view}${extra}` : "";
  return `/c/${COMPANY}/jobs/${jobId}${query}`;
}

/** The count shown in a stage tab, "Shortlisted (3)" -> 3. Waits until the tab is visible. */
export async function stageCount(page: Page, label: string): Promise<number> {
  const tab = page.getByRole("tab", { name: new RegExp(`^${label}( \\(\\d+\\))?$`) }).first();
  await expect(tab).toBeVisible({ timeout: 20_000 });
  const text = (await tab.textContent()) ?? "";
  const match = /\((\d+)\)/.exec(text);
  return match?.[1] !== undefined ? Number(match[1]) : 0;
}

/** Permission guard screen (shared/components/feedback/Screens.tsx). */
export async function expectPermissionDenied(page: Page): Promise<void> {
  await expect(page.getByText("You don't have permission to open this page")).toBeVisible({ timeout: 20_000 });
}

export async function openJob(page: Page, jobId: string, view?: JobView, extra = ""): Promise<void> {
  await openPath(page, jobPath(jobId, view, extra));
}

/**
 * Fails fast when the public careers pages do not load (BUG_PUBLIC_CORS). Without it a blocked flow waits for the
 * whole test timeout on its first click. The job links appear once the careers list has loaded.
 */
export async function expectPublicPageLoads(page: Page): Promise<void> {
  await openPath(page, `/careers/${COMPANY}`);
  await expect(page.locator(`a[href*="/careers/${COMPANY}/jobs/"]`).first()).toBeVisible({ timeout: 30_000 });
}

export const BUG_EDITOR_GETHTML =
  "BUG-U59-03 (U48 client shared/components/rich-text/RichTextEditor.tsx onUpdate/getHTML): opening the job description " +
  "editor and typing throws 'Cannot read properties of null (reading cached)' in ProseMirror DOMSerializer (getHTML before the " +
  "view is attached); React Router error render, the Description editor never shows";

export const BUG_SAVE_NO_PATCH =
  "BUG-U59-04 (U48/U46 job builder DetailsSection save): after typing formatted text and pasting a payload into the " +
  "Description on a published post, 'Save and send back to review' sends no PATCH /jobs/<id> (observed: no response in 30 s)";
export const BUG_SCHEDULE_SEND =
  "BUG-U59-05 (U52/V1.5 interviews ScheduleBulkDialog): the bulk schedule Send button stays disabled for one eligible " +
  "shortlisted applicant after the round, date, first slot and gap are filled; the V1.5 screening spec fails the same way";

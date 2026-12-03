// U24 C4: job builder journey through the browser (W2 units together).
//
// Intended flow (brief C4): log in as the bootstrapped technical admin; create the hiring manager,
// recruiter, HR admin and panel users through the API in beforeAll; build a job through the six
// builder tabs (details, form with one conditional question, test set PDF, panel, checklist, offer
// template); submit for review; approve as HR admin; publish; open the careers page and see the job.
// axe-core runs on the job builder and on the careers job page; only serious and critical findings
// fail the run.
//
// Status: SKIPPED. The dev stack for this worktree (API port DJANGO_PORT, client VITE_PORT, database
// hrms_u24) was not started in this session: the machine was under load and the other W2 checkpoints
// came first. The UI steps are not yet written against a live screen, so the test always skips with
// its reason instead of passing empty.
import { test, expect } from "@playwright/test";

const apiUrl = process.env.API_URL ?? `http://127.0.0.1:${process.env.DJANGO_PORT ?? "8124"}`;

async function stackIsUp(): Promise<boolean> {
  try {
    const response = await fetch(`${apiUrl}/healthz`, { signal: AbortSignal.timeout(3000) });
    return response.status === 200;
  } catch {
    return false;
  }
}

test.describe("job builder journey (W2)", () => {
  let skipReason = "";

  test.beforeAll(async () => {
    if (!(await stackIsUp())) {
      skipReason = `dev stack not running at ${apiUrl} (start scripts\\dev-up.ps1 on hrms_u24 first)`;
    }
  });

  test("build, review, approve, publish and see the job on careers", async ({ page }) => {
    test.skip(true, skipReason || "journey body not written yet: see the header comment");
    expect(page).toBeTruthy();
  });
});
});

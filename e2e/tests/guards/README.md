# U34 guard tests (Playwright)

Negative paths and guarantees a user can see in the browser: wrong-company links, role menus, no-company
access, removal of a company, hiring-manager scope, candidate refusals (blacklist, duplicate, too fast),
autosave, status page, keyboard-only apply, zoom, focus, DataTable keys, Ctrl+K and axe (WCAG 2.1 AA).

Run (PowerShell, worktree stack on the U34 ports, Edge only):

    $env:VITE_PORT="5234"; $env:DJANGO_PORT="8134"; $env:BASE_URL="http://localhost:5234"
    cd e2e; npx.cmd playwright test tests/guards

Before candidate specs (the one-time-code limit is per IP and per e-mail per hour, state in the U34 DB only):

    DELETE FROM core_ratecounter;   -- against hrms_u34 only

## Specs

| File | Tests | Covers |
|---|---|---|
| access-guards.spec.ts | 6 | Wrong-company screen (no silent switch), switcher, role menus, landing (AS-26), idle warning + logout (fake clock) |
| access-guards-2.spec.ts | 4 | No-company refusal at sign-in, company removal refused on the next request (403) and on reload, HM job list is a subset of the company list, no Publish for HM |
| candidate-guards.spec.ts | 1 | Blacklisted e-mail: neutral refusal at the code step, no mail written (K03) |
| candidate-phone-blacklist.spec.ts | 1 | Blacklisted phone refused at submit (K03) |
| candidate-reapply.spec.ts | 2 | Duplicate refused (409) with status-link mail; withdraw from the status link; re-apply; duplicate wording (server text) |
| candidate-fast-autosave.spec.ts | 3 | G07 too-fast refused; status page asks for a code on a fresh context (C10); G06 autosave restores a non-personal answer and is cleared after submit |
| a11y-pages.spec.ts | 9 | axe on login, applicants grid, job builder tab 2, careers, apply form (both companies) |
| a11y-screens.spec.ts | 6 | axe on interview packet and status page; focus to h1 on route change; DataTable keys; Ctrl+K; 200% reflow (640 CSS px) |
| keyboard-apply.spec.ts | 2 | Keyboard-only apply at 390x844 (Tab order, stepper announced, first invalid question focused); BUG-U34-02 (test.fail) |

Shared: `helpers.ts` (demo users from seed_demo, DEMO_PASSWORD from the worktree .env), `candidate-journey.ts`
(candidate steps; waits 8 s before submit for G07; handles the trusted-device send, which sends no code).

## axe results (WCAG 2.0 A/AA + 2.1 AA, per page)

| Page | VDTC | VITE | Total violations (all impacts) |
|---|---|---|---|
| Login | 0 | - | 0 |
| Applicants grid (rows) | 0 | 0 | 0 |
| Job builder, tab 2 | 0 | 0 | 0 |
| Careers list | 0 | 0 | 0 |
| Apply form, first step | 0 | 0 | 0 |
| Interview packet | 0 | - | 0 |
| Status page (after code) | 0 | - | 0 |

Zero serious or critical violations on every page. Minor (moderate/minor) counts: 0 on every page.

## Known issues and questions

- BUG-U34-02 (owner U07/U08 form engine, FileControl): focus of the first invalid question lands on the file
  question's "Choose file" button, which has no aria-describedby (the description is on the hidden input).
  Expected: the focused control carries the error description. Test: keyboard-apply.spec.ts (test.fail).
- QUESTION-U34-01: the job list payload carries no department id, so the own-department rule (E05) cannot be
  checked from the list alone. The HM test checks subset-of-company only; a UI check by department name is open.
- The users list is paginated under "results"; the company PUT is /users/<id>/companies.
- The client refreshes the signed-in user only on session events, so a removal shows on the next request
  (server 403), not on the next menu click. The spec asserts that behaviour.
- Duplicate-apply wording: the server sends "You have already applied for this job. We have emailed you the link
  to follow it." That is the accepted text (not a bug).

# e2e support (U33)

Shared helpers for the flow tests (`tests/flows/**`) and the guard tests (`tests/guards/**`, U34).
Import from the barrel-free file you need, e.g. `import { test, expect } from "../../support/test";`.
Adding exports is fine; changing or removing one needs the owning unit's agreement.

## Running against the worktree stack

Ports and secrets come from the worktree `.env` (`DJANGO_PORT`, `VITE_PORT`, `MAIL_FILE_DIR`,
`TECHNICAL_ADMIN_INITIAL_PASSWORD`). `playwright.config.ts` reads the ports from the process environment,
so export them as well (PowerShell):

```powershell
$env:VITE_PORT = "5233"; $env:DJANGO_PORT = "8133"; $env:BASE_URL = "http://localhost:5233"
cd e2e; npx.cmd playwright test tests/flows
```

Same-host rule: the SPA and the API must share one host name. Set `BASE_URL` and `API_URL` on the same host
(`http://localhost:5233` and `http://localhost:8133`), and make `client\.env` `VITE_API_URL` the same host
(`scripts\dev-up.ps1` writes it from `PUBLIC_URL` when the file is missing; it never overwrites an existing one).
The candidate device cookie is `SameSite=Strict`: with the SPA on `localhost` and the API on `127.0.0.1` it is
never sent, an OTP verify "succeeds" and the status page still answers `401 OTP_REQUIRED` (BUG-U59-06). The
worktree `CORS_ALLOWED_ORIGINS` must also list the SPA origin.

Use `localhost` for `BASE_URL`: the app's origin list (PUBLIC_URL) is `http://localhost:<VITE_PORT>`.
Browsers: Microsoft Edge only (`channel: "msedge"`); never run `npx playwright install`.

## Files and what they export

| File | Exports | Use |
|---|---|---|
| `env.ts` | `env` (appOrigin, apiOrigin, mailDir, bootstrapEmail, bootstrapPassword), `apiBase` | Settings. Read once from process env, then `../../.env`. Never printed. |
| `stack.ts` | `checkStack()`, `assertStackUp()` | `assertStackUp()` in `beforeAll` of every flow; fails with the start-up hint. |
| `auth.ts` | `loginAs(page, email, password)`, `newPassword()`, `apiLogin(request, email, password)` | UI sign-in; completes the forced first password change (C08) when it appears and returns the password in use. `apiLogin` returns a session with `post`/`patch` (adds `Idempotency-Key`) and `get`. |
| `users.ts` | `ensurePerson(page, spec, request)`, `signInBootstrapAdmin(page, request)`, `signInAs(page, key)`, `apiAs(request, key)`, `remember`, `readCache`, `ROLE_LABEL` | Seeded people. Created once through `/admin/users` (New user dialog) and cached in `support/.cache/users.json` (git-ignored by `support/.gitignore`; test-results is cleared by Playwright each run). A stale cache (DB reset) is detected by a sign-in check and the person is recreated. |
| `mail.ts` | `latestMail({to, subjectIncludes, sinceMs})`, `listMail()`, `otpFrom(msg)`, `statusPathFrom(msg)`, `parseEml()` | Reads the file transport in `MAIL_FILE_DIR`. Matches `To` or `X-HRMS-Original-To` (dev redirect). Pass `sinceMs = Date.now()` taken before the action. Polls up to 20 s. |
| `formatters.ts` | `dmy(y,m,d)`, `inrDigits(n)`, `rupees(n)`, `DATE_DMY`, `TIME_12H`, `DATETIME_12H`, `expectNoIsoTimestamps(page)`, `expectTwelveHourIn(text)` | D01-D04 display rules. |
| `nav.ts` | `openPath(page, path)` | In-app navigation (History API). Needed while BUG-U33-01 is open. |
| `test.ts` | `test`, `expect` | Use instead of `@playwright/test`. The `page` fixture fails the test on console or page errors (except the expected 401 probes of `/me` and `/auth/refresh`) and keeps a screenshot under `test-results/u33-shots/` when the test fails. |

## Known issues the helpers work around

- **BUG-U33-01 (U04, auth):** `POST /api/v1/auth/refresh` without a JSON content type answers 415, so a
  full page load signs the user out, and the console shows a 415 on every anonymous visit. Flows move
  between screens with `openPath`. The 415 console entry is allow-listed in `test.ts` with the bug id, so
  it stays visible in annotations and not silently dropped.

## Conventions

- Field labels carry a required asterisk ("Email*"): match with `getByLabel(/^Email/)`.
- Screens read `DD-MM-YYYY` and `hh:mm AM/PM`; assert through `formatters.ts`.
- Never log passwords, tokens or the cache contents. Credentials live only in the git-ignored cache.
- Emails go to the dev redirect mailbox only (`DEV_MAIL_REDIRECT_TO`); use `example.com` addresses for seeded people.

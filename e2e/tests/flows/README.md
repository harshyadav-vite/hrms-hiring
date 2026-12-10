# End-to-end hiring flows (U33)

Two full hiring flows driven through the real UI with Playwright: VDTC (Audit Associate, Articleship) and Vite
(Software Engineer, Backend), each from company set-up and requisition through job publication, candidate apply,
screening, interviews, document request, offer release, acceptance and the hiring record. The Vite spec ends with the
one-person-in-two-companies check (company switcher).

## Run

Stack (own DB `hrms_u33`, API 8133, client 5233; Redis on 6379 must be up, `scripts\dev-up.ps1` starts it):

    scripts\reset-db.ps1 -Name hrms_u33        # clean state; also delete e2e\support\.cache and the .mail folder
    scripts\dev-up.ps1
    cd e2e
    $env:VITE_PORT='5233'; $env:DJANGO_PORT='8133'; $env:BASE_URL='http://localhost:5233'
    npx playwright test tests/flows --workers=1

Use the `localhost` origin (a 127.0.0.1 origin gets 403 on token refresh). One worker only: the specs are serial and
share state in `e2e/support/.cache` (git-ignored, holds the ids and seeded users' changed passwords: do not delete it
between specs). Specs run in file order: support, vdtc-hiring, vdtc-job, vdtc-recruit-apply, vdtc-screening,
vdtc-session, vdtc-stage-interviews, vdtc-stage-offer-flow, vite-hiring. To rerun part of a flow keep the DB and
cache and use `--grep` on one file. A rerun with the same candidate within an hour hits the OTP rate limit (clear
`core_ratecounter` in `hrms_u33` only).

## Result (clean run from a reset DB, `u33-e2e-107.log`)

69 passed, 0 failed, 14.7 min.

| Spec | Tests |
|---|---|
| support.spec.ts | 9 |
| vdtc-hiring.spec.ts | 2 |
| vdtc-job.spec.ts | 7 |
| vdtc-recruit-apply.spec.ts | 4 |
| vdtc-screening.spec.ts | 2 |
| vdtc-session.spec.ts | 1 |
| vdtc-stage-interviews.spec.ts | 4 |
| vdtc-stage-offer-flow.spec.ts | 7 |
| vite-hiring.spec.ts | 33 |

Timing notes: the first offer-letter preview converts through LibreOffice (cold start about 70 s) and can outlast the
client's 60 s request timeout; `support/offer.ts` presses Preview again. A VDTC-only pass takes about 7 min.

## Report

HTML report: `e2e/playwright-report/index.html` (git-ignored); open with `npx playwright show-report`. Traces and
screenshots of failures: `e2e/test-results/`.

## Bugs found

| Id | Owner | Where | Status |
|---|---|---|---|
| BUG-U33-01 | U04/client | silent refresh and logout sent no JSON body (415, signed out on reload) | fixed on main (a07056a) |
| BUG-U33-03 | U05 | SMTP Test connection in file/console transport | fixed on main (825474b) |
| BUG-U33-04 | U04 | refresh-token race signed users out after a page load | fixed on main (3ebe29f, 0877e2a) |
| BUG-U33-05 | printing | Resumes PDF print blocked by a sandboxed print frame | fixed on main (5b3577f) |
| BUG-U33-06 | documents | a document request whose items are all optional never completes (no item to verify), so the offer cannot be released; flows mark the items Required | open, low; worked around, no test.fail |

Observation (not a bug id): the first offer preview after a stack start can exceed the client's 60 s timeout and
shows "Check your connection and try again." while the server finishes the conversion.

An earlier "session ended after forced first password change" report did not reproduce.

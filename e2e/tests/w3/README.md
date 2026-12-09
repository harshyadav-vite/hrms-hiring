# E2E tests for W3 (U28)

`apply-journey.spec.ts` drives the candidate apply journey on a 390x844 phone viewport with Microsoft
Edge (`channel: "msedge"`, no browser download).

## Start the stack (this worktree)

The ports and the database come from the worktree `.env` (created by `scripts\new-worktree.ps1`):
API `DJANGO_PORT=8128`, client `VITE_PORT=5228`, database `hrms_u28`, `MAIL_TRANSPORT=file` with
mail files in `MAIL_FILE_DIR`.

1. PostgreSQL must be running (`local-stack\pgsql\bin\pg_isready.exe`).
2. Create or reset the database: `scripts\reset-db.ps1 -Name hrms_u28`.
3. Start the API and the client: `scripts\dev-up.ps1` from the worktree root. Redirect its output to a
   file (piping it hangs). Logs and PIDs go to `local-stack\run\U28-*`.
4. Run the journey: from `e2e`, `npx playwright test tests/w3`. Set `API_URL` or `BASE_URL` if the
   ports differ.

Stop the stack with `scripts\dev-down.ps1`.

## Current status

The journey is skipped with its reason when the API does not answer `/healthz`. The UI steps are not
yet written against a live stack. The mail helper `newestMailFor(address)` reads the newest `.eml`
for an address from `MAIL_FILE_DIR`, for the OTP code step.

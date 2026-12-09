# HRMS: Hiring module

Hiring for V. D. Tiwari & Co. and Vite Knowledge. Spec: `../HRMS-Hiring-Module-Plan_v1.5_2026-11-30.md`;
decisions: `../hrms-docs/DECISIONS.md`; contracts: `../hrms-docs/build/CONTRACTS.md`;
house standards: `../system-designs-master/`.

```
server/    Django 6.1 + DRF (Python 3.12), apps/<name> per domain, core/ platform code
client/    React 19 + Vite + TypeScript (strict), Tailwind 4, MUI 9
e2e/       Playwright (uses the installed Edge, no browser download)
scripts/   PowerShell dev scripts (PowerShell 5.1, no admin rights)
shared/    JSON test vectors read by both pytest and vitest
changelog.d/  one fragment per unit (see its README)
```

## Run it (Windows, from `D:\HRMS-Hiring_module\hrms`)

Needs the local stack in `..\local-stack` (PostgreSQL 18, Redis, LibreOffice), Python 3.12 and Node 24+.

```powershell
scripts\setup-venv.ps1                         # shared venv at server\.venv (once)
scripts\make-env.ps1 -DbPassword <postgres pw> # creates .env, generates secrets, shows ENCRYPTION_KEYS once: store it separately
cd client; npm ci; cd ..
scripts\reset-db.ps1                           # drop/create DB from .env, migrate, seed (seed commands run only if they exist)
scripts\dev-up.ps1                             # Postgres, Redis, Django :8000, Celery worker + beat, Vite :5173
scripts\dev-down.ps1                           # stop app processes (-IncludeInfra also stops Postgres and Redis)
```

API health: `http://127.0.0.1:8000/healthz`. Logs and PID files: `..\local-stack\run`.
Redis is only the Celery broker; the app runs correctly with Redis flushed.

## Tests

```powershell
scripts\test-server.ps1 [path]     # ruff check, lint-imports, pytest      (e.g. apps\requisitions)
scripts\test-client.ps1 [pattern]  # tsc -b, eslint, vitest run
scripts\test-all.ps1               # both + makemigrations --check
cd e2e; npm ci; npx playwright test   # needs the dev stack running
```

Pytest uses its own database `test_<DB_NAME>`, eager Celery and an in-memory cache, so it never touches your dev data.

## Parallel work: one worktree per unit

```powershell
scripts\new-worktree.ps1 -Unit U07 -Slug requisitions   # D:\HRMS-Hiring_module\.worktrees\U07, branch unit/U07-requisitions
```

The script writes the worktree `.env` from `hrms\.env` with its own database `hrms_u07`, Celery key prefix `u07`,
ports 8107 (API) and 5207 (client), and mail written to `.mail\` as `.eml` files. It runs `npm ci` in `client\`
(skip with `-SkipNpm`). All worktrees share the one Python venv at `hrms\server\.venv`.
For a dev database in a worktree run `scripts\reset-db.ps1 -Name hrms_u07`; the shared `hrms` database is never
reset from a worktree. Remove a finished worktree with `git worktree remove <path>`.

## Production TLS certificates (certbot)

nginx in the `web` image runs as the unprivileged user (uid/gid 101), not root. certbot writes
`privkey.pem` as root, mode 0600, so nginx could not read it at the next start or reload.

- `./deploy.sh` checks that uid 101 can read `$CERTS_DIR/privkey.pem` and `fullchain.pem`. Run as root
  it fixes the key (`chgrp 101`, `chmod 640`); otherwise it stops and prints the command to run.
- Renewals: install the hook once, so every renewal copies the certificate into `CERTS_DIR` with the
  right owner and reloads nginx:

  ```
  certbot renew --deploy-hook /opt/hrms/scripts/certbot-deploy-hook.sh
  ```

  Or put `deploy-hook = /opt/hrms/scripts/certbot-deploy-hook.sh` in `/etc/letsencrypt/cli.ini`. Set
  `HRMS_DIR` (the checkout) and `CERTS_DIR` in the environment if they are not `/opt/hrms` and `./certs`.
  Test with `certbot renew --dry-run`, then check `docker compose -f docker-compose.prod.yml logs web`.

## Rules in one breath

camelCase on the wire, no trailing slashes, `Idempotency-Key` on every write, permission keys never role names,
dates `DD-MM-YYYY`, time `hh:mm A` IST, ₹ with Indian grouping, no `/admin`, secrets only in the untracked `.env`.

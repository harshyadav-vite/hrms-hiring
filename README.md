# HRMS: Hiring Module (v1.7.0)

Hiring for V. D. Tiwari & Co. (`vdtc`) and Vite Knowledge (`vite`), in one system with the two companies kept apart.
It covers the whole path from a requisition to a signed-off hire: requisition and approval, job builder and publishing,
hosted careers pages, a phone-friendly apply and status page, screening pipeline, interview scheduling and day-of
screens, test scores, document collection, offer letters and the hiring record. Phases 1 to 3 of the plan are built.
See [CHANGELOG.md](CHANGELOG.md) for what is in 1.7.0 (a simpler, consistent staff UI with a Home page and grouped
menu; Standard and Workman onboarding pipeline templates, the Workman step still under development), 1.6.0 (masters
lists, job page, rich-text job texts, rehire requisitions and defaults, applicant tags, add a company) and 1.5.0 (the
first release). For staff: the [quick manual](docs/QUICK-MANUAL.md) (roles, who can do what, hiring flowcharts).

**Upgrading from 1.6:** run `manage.py migrate` (one new column, `stages 0002`), then optionally
`manage.py seed_pipeline_templates` (see "Pipeline templates" below).

Spec: `../HRMS-Hiring-Module-Plan_v1.5_2026-11-30.md`; decisions: `../hrms-docs/DECISIONS.md`; contracts:
`../hrms-docs/build/CONTRACTS.md`; house standards: `../system-designs-master/`.

```
server/    Django 6.1 + DRF (Python 3.12), apps/<name> per domain, core/ platform code
client/    React 19 + Vite + TypeScript (strict), Tailwind 4, MUI 9
e2e/       Playwright (uses the installed Edge, no browser download)
security/  repeatable security scans (bandit, semgrep, pip-audit, npm audit, gitleaks, ZAP)
scripts/   PowerShell dev scripts (PowerShell 5.1, no admin rights) and bash deploy/backup scripts
shared/    JSON test vectors read by both pytest and vitest
docker/    Dockerfiles, nginx config, entrypoint (production)
changelog.d/  one fragment per unit, compiled into CHANGELOG.md
```

## Local stack (Windows, from `D:\HRMS-Hiring_module\hrms`)

The tools live outside the repo in `..\local-stack` (portable, no services, no admin rights): PostgreSQL 18
(port 5432), Redis (127.0.0.1:6379), LibreOffice (for .docx to PDF), and the security tools. Python 3.12 and
Node 26+ are needed on the PC. Versions and paths: `..\local-stack\TOOLS.md`.

```powershell
scripts\setup-venv.ps1                         # shared venv at server\.venv (once)
                                               # (also installs requirements-beat.txt with --no-deps: see Known limits)
scripts\make-env.ps1 -DbPassword <postgres pw> # creates .env, generates secrets, shows ENCRYPTION_KEYS once: store it separately
cd client; npm ci; cd ..
scripts\reset-db.ps1                           # drop/create the DB from .env, migrate, seed, bootstrap the technical admin
scripts\dev-up.ps1                             # Postgres, Redis, Django :8000, Celery worker + beat, Vite :5173
scripts\dev-down.ps1                           # stop app processes (-IncludeInfra also stops Postgres and Redis)
```

- API: `http://127.0.0.1:8000` (health: `/healthz`, readiness: `/readyz`); client: `PUBLIC_URL`
  (`http://127.0.0.1:5173` by default; open it on exactly that host, see the same-host rule below). OpenAPI pages exist in development only.
- Same-host rule: the SPA and the API must use the same host name (`localhost` with `localhost`, never
  `localhost` with `127.0.0.1`). The candidate device cookie is `SameSite=Strict`, so across the two names it is never
  sent, and after a correct OTP the status page still answers `401 OTP_REQUIRED`. `scripts\dev-up.ps1` writes the
  git-ignored `client\.env` with `VITE_API_URL=http://<host of PUBLIC_URL>:<DJANGO_PORT>` when that file is missing
  (an existing file is never changed: edit it yourself if you change `PUBLIC_URL`). Open the SPA on that host and
  list its origin in `CORS_ALLOWED_ORIGINS`.
- Logs and PID files: `..\local-stack\run`; JSON log files, kept 30 days: `..\local-stack\logs`.
- Redis is only the Celery broker; the app runs correctly with Redis flushed.
- `reset-db.ps1` is destructive for the database named in `.env`. Dev mail is written as `.eml` files, never sent.
- A worktree per unit: `scripts\new-worktree.ps1 -Unit U07 -Slug requisitions` creates
  `D:\HRMS-Hiring_module\.worktrees\U07` with its own database `hrms_u07`, ports 8107 and 5207 and a Celery key prefix.
  Run `scripts\reset-db.ps1 -Name hrms_u07` for a database there.

### Local demo data

```powershell
cd server
.\.venv\Scripts\python.exe manage.py seed_demo --size small     # both companies; --company vdtc|vite|all, --size small|normal
.\.venv\Scripts\python.exe manage.py remove_demo                # takes it out again (nothing is deleted)
```

Put `DEMO_PASSWORD=<a password you choose>` in your dev `.env` first (never commit it; it is never printed).
The command creates demo users for every role (`demo.<role>@<company domain>`), requisitions, jobs, about 25
applications across every stage, interviews, documents and offers, all through the app's own services. The logins are
written to `var/demo-logins.txt` (git-ignored). Running it twice creates nothing new. It is refused in production.

### Pipeline templates (Standard and Workman onboarding)

```powershell
.\.venv\Scripts\python.exe manage.py seed_pipeline_templates                 # every active company
.\.venv\Scripts\python.exe manage.py seed_pipeline_templates --company vdtc  # one company
```

Creates "Standard pipeline" (ends at Hired) and "Workman onboarding pipeline" (adds a "Workman onboarding" step after
Hired, shown as under development) in each company. Safe to run again; it never changes the company's default
template. Jobs pick one on the Pipeline stages tab. Steps after Hired can only be added this way, never from the screen.

## First login

The first technical admin is `tech@vite.co.in` ("Technical Admin", C08). Set `TECHNICAL_ADMIN_INITIAL_PASSWORD`
in `.env` before `reset-db.ps1` (or before the first `deploy.sh`); `make-env.ps1` leaves it blank. If it is blank,
`bootstrap_technical_admin` stops with a message and you set it and run it again. At the first sign-in the system forces
a password change (12 or more characters); until then only the change-password screen answers. After the first
deploy, blank the value in `.env` and redeploy. There is no MFA (decided; ADR-U04-01).

## Company set-up order

The technical admin does this once per company (menu groups "Company and messages" and "Hiring setup"). Publishing a job and sending email are refused until the
set-up checklist is complete.

1. Company details and branding (name, logo, colours).
2. Mail server: SMTP (and IMAP for the Sent copy), then press Test.
3. Allowed email domains, then allowed browser origins.
4. Sender addresses (each Test passes; one default per company; senders must be on an allowed domain).
5. Email templates (ten candidate emails, fresh draft wording is seeded; review and edit) and the offer letter
   template (a DRAFT placeholder is seeded and cannot be released; upload the real .docx).
6. Masters: departments (with code), locations, employment types and rejection reasons; then create staff users
   and give each their company, roles and departments.

## Tests

```powershell
scripts\test-server.ps1 [path]     # ruff check, lint-imports, pytest      (e.g. apps\requisitions)
scripts\test-client.ps1 [pattern]  # tsc -b, eslint, vitest run
scripts\test-all.ps1               # both + makemigrations --check
cd client; npm run build           # vite build
```

A full `test-all` takes about an hour on the 16 GB build PC (8,400 server tests; the offer and signatory tests start
LibreOffice, whose first conversion takes about 90 seconds). Run it with nothing else heavy open: a few timing tests
in `core\tests\test_html_sanitizer.py` are sensitive to load. Another checkout (a clone or a worktree) needs its own
`.env` with its own `DB_NAME`, `DJANGO_PORT`, `VITE_PORT` and `CELERY_KEY_PREFIX` (`scripts\new-worktree.ps1` does this
for `.worktrees\Unn`; a plain clone keeps the values of `.env.example` until you change them).

Pytest uses its own database `test_<DB_NAME>`, eager Celery and an in-memory cache, so it never touches dev data.
It includes the `libreoffice` tests (real Word to PDF conversion; slow on a busy PC) and the `slow` tests.

### E2E and security runs

```powershell
cd e2e; npm ci
npx playwright test tests/flows --workers=1     # full hiring flows (needs the dev stack: see e2e\tests\flows\README.md)
npx playwright test tests/guards                # access, candidate refusals, keyboard, zoom, axe (needs seed_demo --size small)
powershell -ExecutionPolicy Bypass -File security\run-all.ps1            # scans + ZAP + summary (-SkipZap: static only)
```

The OWASP Top 10 (2021 and 2025) and API Top 10 (2023) checks are ordinary tests in `server\tests\security`; the
row-by-row status is `..\hrms-docs\build\security.json`. Tool results: `security\reports\tools-summary.json` and
`security\reports\triage.md`. E2E is slow on this PC; follow the run notes in `e2e\tests\flows\README.md`.

## Backups and restore (B03)

A Celery beat job takes a nightly backup at 02:00 IST: `pg_dump -Fc`, encrypted with AES-256-GCM using
`BACKUP_ENCRYPTION_PASSPHRASE`, kept 30 days in `BACKUP_DIR` (`D:\HRMS-backups` on the dev PC), and recorded as a
Job run. Files live in PostgreSQL, so one dump holds everything.

```powershell
scripts\backup.ps1                                   # a backup now (dev)
scripts\restore.ps1 -File D:\HRMS-backups\hrms-2026-12-01-0200.dump.enc -TargetDb hrms_restore_check   # drill into a scratch DB
```

On the server: `make backup` and `make restore FILE=<file> TARGET=<scratch db>`. A restore into the live database
needs both `-IKnow` and `-Replace`. Test a restore once before relying on it. Keep the passphrase and
`ENCRYPTION_KEYS` apart from the backups.

## Deploy with Docker (`hrms.vdtc.co.in`, B08)

Docker is not installed on the build PC: the images have never been built here. Build and deploy on a machine with
Docker (the target server). Compose files are checked by tests and `deploy.sh` by `bash -n` only.

First deploy (the checklist from the house deployment guide, adapted: no MFA, no metrics stack):

1. Copy `.env.prod.example` to `.env`, fill every value (`ENVIRONMENT=prod`, `PUBLIC_URL=https://hrms.vdtc.co.in`,
   `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, database password, `TRUSTED_PROXY_COUNT` of at least 1,
   `TECHNICAL_ADMIN_INITIAL_PASSWORD`), then `chmod 600 .env`.
   `CORS_ALLOWED_ORIGINS` may hold only the HRMS SPA's own origin(s), never a company's careers-site origin
   (those are set per company in Settings): origins in it receive credentialed answers on public paths.
   `manage.py migrate` stops with `ops.E005` when an active company also lists one of them.
2. Generate the secrets (Django key, `ENCRYPTION_KEYS`, `HMAC_KEY`, `JWT_SIGNING_KEY`, backup passphrase) and store
   `ENCRYPTION_KEYS` and the passphrase **separately** from the database and backups.
3. Put the TLS certificate for `hrms.vdtc.co.in` in `CERTS_DIR` (`fullchain.pem`, `privkey.pem`).
4. Run `./deploy.sh`. It checks the settings, builds the images (tagged with the commit), starts the database and
   Redis, takes a backup if data exists, migrates, seeds, bootstraps the technical admin, starts everything and waits
   for `/readyz`. Roll back with `./deploy.sh <previous-tag>` (a rollback does not undo migrations).
5. Sign in as the technical admin, change the password, **blank `TECHNICAL_ADMIN_INITIAL_PASSWORD` and redeploy**,
   then do the company set-up above.
6. Take one backup and restore it into a scratch database; check `/readyz` from outside; confirm the nightly job ran.

TLS notes: nginx in the `web` image runs as the unprivileged uid 101, so `privkey.pem` (certbot writes it as root,
mode 0600) must be readable by uid or group 101. `deploy.sh` checks this and, as root, fixes it (`chgrp 101`,
`chmod 640`); otherwise it stops and prints the command. For renewals install the hook once, so every renewal copies
the certificate with the right owner and reloads nginx:

```
certbot renew --deploy-hook /opt/hrms/scripts/certbot-deploy-hook.sh
```

Or set `deploy-hook = /opt/hrms/scripts/certbot-deploy-hook.sh` in `/etc/letsencrypt/cli.ini`. Set `HRMS_DIR` and
`CERTS_DIR` if they are not `/opt/hrms` and `./certs`. Test with `certbot renew --dry-run`, then check
`docker compose -f docker-compose.prod.yml logs web`. Day-to-day: `make ps`, `make logs SERVICE=api`, `make health`.

### ENCRYPTION_KEYS warning (C13)

`ENCRYPTION_KEYS` encrypts sensitive answers, compensation answers, mail-server passwords and other secrets held in the database. If it
is lost, that data cannot be read again, and restoring a backup does not help (backups are protected separately by
`BACKUP_ENCRYPTION_PASSPHRASE`). `make-env.ps1` shows it once. Store it in a password
manager or sealed copy that is **not** next to the database or the backups. Never change or drop an old key; rotate by
adding a new key at the front of the list and keeping the old ones.

## Known limits

Out of scope for this build (DECISIONS): Phase 4 (live WhatsApp, reports, resume parsing, job boards, separate
websites); the DPDP flows (no data export, correction or erasure requests, consent versions, retention or anonymising
job: all data is kept); MFA for any role; impersonation; a full user manual (only the quick manual in
`docs/QUICK-MANUAL.md`) and ViteDocs; static UI mock-ups. The Workman onboarding step is a placeholder (under
development).
Also: WhatsApp is built but switched off; files are stored in PostgreSQL (no object store); one Redis broker only;
English only; the Docker images are untested on the build PC.
`django-celery-beat` 2.9.0 (`server/requirements-beat.txt`) is installed with `pip install --no-deps` after
`requirements.txt` because its package metadata still caps Django below 6.1; the code runs on Django 6.1 and is covered
by `core/tests/test_beat_scheduler.py`. `setup-venv.ps1` and `docker/Dockerfile.server` do this; move the pin into
`requirements.txt` once a release declares Django 6.1 support.

## Open decisions

Two product questions are waiting for the owner. The system works as described until they are answered.

- **Access-token lifetime.** `ACCESS_TOKEN_MINUTES` is currently 540 (9 hours). A shorter value (for example 15 to
  60 minutes) would limit a stolen token; the silent refresh already covers it. Change it in `.env`.
- **Who may raise a requisition (AS-180).** Today a hiring manager may raise a requisition (and import drafts) for
  any active department of the company, though they only see their own departments' requisitions and the ones they
  raised. Should raising be limited to their own departments?

## Records

- Decisions: [DECISIONS.md](../hrms-docs/DECISIONS.md) (A01, A04, A07, A12, B01 to B05, B08, C07, C08, C13 shape this
  README). Contracts: [CONTRACTS.md](../hrms-docs/build/CONTRACTS.md). Follow-ups: [FOLLOWUPS.md](../hrms-docs/build/FOLLOWUPS.md).
- ADRs (`../hrms-docs/adr/`): ADR-U01-01 files in PostgreSQL; ADR-U01-02 cross-app imports; ADR-U01-03 log files on
  Windows; ADR-U01-04 Redis as broker only; ADR-U04-01 no MFA; ADR-U10-01 backups via Celery; ADR-U14-01 LibreOffice
  conversion; ADR-U35-01 release v1.5.0; ADR-U47-01 HTML sanitiser on nh3; ADR-U57-01 rehire defaults; ADR-U60-01
release v1.6.0.
- Assumptions: [ASSUMPTIONS.md](../hrms-docs/ASSUMPTIONS.md), AS-01 to AS-292 (every unit's choices, each reversible;
  AS-249 to AS-292 are the v1.6 and v1.7 units' and are listed with their unit in that file),
  by author for AS-01 to AS-248:

  | Author | Assumptions |
  |---|---|
  | Orchestrator, planner | AS-01–07, AS-42–44, AS-243; AS-08–33 |
  | U00 | AS-34–36 |
  | U01 | AS-53–62, AS-64 |
  | U02 | AS-46–52 |
  | U03 | AS-37–41, AS-45, AS-63 |
  | U04 | AS-86–95, AS-116–119 |
  | U05 | AS-70–78 |
  | U06 | AS-79–85, AS-111–113, AS-115 |
  | U07 / U08 | AS-104–108, AS-120–123, AS-125 / AS-109–110, AS-124, AS-126 |
  | U09 | AS-65–69, AS-103 |
  | U10 | AS-96–102, AS-114 |
  | U11 / U12 | AS-130–134, AS-180 / AS-167–170, AS-175 |
  | U13 / U14 | AS-141–146, AS-174 / AS-147–149, AS-158–160, AS-183–184, AS-214 |
  | U15 / U16 / U17 | AS-135–140, AS-172–173 / AS-150–157, AS-179 / AS-161–166, AS-171, AS-176–178, AS-181–182 |
  | U18 (W1 tests) | AS-127–129 |
  | U19 | AS-185–188, AS-201–202, AS-215 |
  | U20 / U21 / U22 | AS-195–200, AS-203–206, AS-216–221 / AS-189–194 / AS-207–213 |
  | U23 | AS-222–223 |
  | U25 / U26 / U27 | AS-234–241 / AS-224–225, AS-231–233, AS-244 / AS-226–230, AS-242 |
  | U29 | AS-245 |
  | U36 / U37 | AS-246–247 / AS-248 |

## Rules in one breath

camelCase on the wire, no trailing slashes, `Idempotency-Key` on every write, permission keys never role names,
dates `DD-MM-YYYY`, time `hh:mm A` IST, ₹ with Indian grouping, no `/admin`, secrets only in the untracked `.env`.

# Changelog

All notable changes to the HRMS Hiring Module are recorded here, in the
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) style. Dates are DD-MM-YYYY.
This file is compiled from the per-unit fragments in `changelog.d/` (kept as they are, one per unit).

## Unreleased

Nothing yet.

## 1.5.0 — 11-12-2026

First release: Phases 1 to 3 of the plan for V. D. Tiwari & Co. (`vdtc`) and Vite Knowledge Pvt. Ltd. (`vite`).
Out of scope for this release: Phase 4 (live WhatsApp, reports, resume parsing, job boards, separate websites),
the DPDP data-subject flows, MFA and impersonation.

### Platform

- Sign-in for staff with a short-lived access token and a rotating, httpOnly refresh cookie (12-hour cap that does not
  slide), idle timeout with a countdown, sign-out in every open tab, and a forced password change on first login.
  A just-used refresh token is accepted once more from the same browser for 20 seconds, so a page reload or two open
  tabs no longer sign the user out.
- Lock-out after 5 failed sign-ins in 5 minutes (per address and per email) for 15 minutes, without revealing whether
  an account exists. Passwords need 12 or more characters, not common, not like the email or name. Forgot-password link
  (30 minutes, single use), administrator reset with forced change, an email on sign-in from a new device, and a daily
  job that deactivates accounts unused for 90 days (technical admins exempt).
- `bootstrap_technical_admin` creates the first technical admin (`tech@vite.co.in`) once and never overwrites a changed
  password.
- Users screen (Admin > Users): search, filters, company access per user, several roles per company, department
  scope for hiring managers, deactivate and reactivate, administrator password reset, export, bulk deactivate and
  staff import from Excel.
- Every company's data is separate: each request is scoped to the company in the address, and a person who works
  in both companies switches with the company switcher. Roles are fixed bundles (technical admin, HR admin,
  recruiter, hiring manager, panel member); screens and buttons follow permission keys, not role names.
- Every change is written to an append-only, monthly-partitioned event log (who, when, from where, before and after)
  that the database itself refuses to alter. History is shown on each record.
- Every write can be repeated safely (idempotency keys), numbers are gap-free and IST-aware
  (application, requisition, offer reference), and rate limits are kept in PostgreSQL.
- Sensitive values are encrypted with rotatable keys and masked on screen and in exports; files are stored in
  PostgreSQL with content checks and de-duplication, and viewing, downloading and printing are logged.
- Shared screens: grids with server search, filters, sort, paging, column choice, export, selection and bulk actions
  with per-row results; a five-step Excel/CSV import with a downloadable template; a document viewer for PDF and
  images; the (i) sent-history icon; A4 print layout; dates as DD-MM-YYYY, time as `hh:mm A` IST, amounts as
  `₹ 6,00,000`.
- Design system: tokens, a dense theme, company branding at run time, WCAG contrast checks, keyboard shortcuts
  (`/` search, Ctrl+K command palette, Ctrl+Enter save), and a route announcer for screen readers.
- Excel import reads at most 5,003 rows and 200 columns, and exports are formula-safe with real dates; large exports
  run as background jobs that re-check permission.
- Structured JSON logs with a request id on every line, `/healthz` and `/readyz`, OpenAPI pages in development only,
  Django `/admin` disabled.

### Company setup

- Company details and branding with a live preview, logo upload (PNG or JPG up to 1 MB), allowed email domains
  (exact match) and allowed browser origins.
- Mail server screen (SMTP to send, IMAP for the Sent copy) with a real Test. Passwords are encrypted, never shown
  again and never returned by any endpoint. In development the Test says no mail server was contacted.
- Approved sender addresses with a Test, one default per company, and a block on senders outside the allowed domains.
- A set-up checklist: publishing and sending are refused until it is complete. Both companies are created by
  `seed_companies` and are never overwritten.
- Masters (Setup > Masters): departments (with a code used in application numbers), locations, employment types
  (Full-time, Part-time, Contract, Internship, Articleship, Trainee) and rejection reasons, each with search, export,
  bulk activate and deactivate, and Excel import (existing rows are skipped, never changed).
- Blacklist (HR admin and technical admin): block an email and/or phone across both companies with a reason and a
  note, remove with a typed reason (history is kept), Excel import and masked export, and "Blacklist" from the
  applicant drawer. Adding an entry lists that person's open applications and notifies each company's HR admins;
  nothing is rejected automatically.

### Requisitions & jobs

- Requisitions (Hiring > Requisitions): raise as a draft, edit and submit; the number `REQ-<COMPANY>-<YYYY>-<NNNN>`
  is given at the first submit. The HR admin approves or returns with a comment; the raiser is told. Nobody can approve
  their own requisition (a technical admin can, and it is logged). A replacement needs a justification, a grade and
  whom it replaces. An approved requisition is locked. Search, filters, export, bulk approve and bulk return, and
  Excel import as drafts. Hiring managers see their own departments' requisitions and the ones they raised.
- Job posts: grid with filters, export, new, clone and bulk close or pause; a job builder with six tabs, a live
  candidate preview, an autosave indicator and a review bar. A job is created from an approved requisition (openings
  capped by it) and moves through submit for review, approve, send back, publish, pause, resume, close, reopen and
  archive, with separation of duties, readiness checks and notifications. Jobs close by themselves at 23:59 IST on
  the closing date.
- Clone a job (form, test set, checklist, offer template, panel, scoring; not dates, requisition or status). QR code
  as PNG and SVG and a printable A4 poster.
- Application form tab: sections and questions with add, duplicate, delete, undo, all question types, options with
  "Other", conditions ("show only if", all must be true), flag-only knockout rules, drag or keyboard reorder, a live
  preview at desktop and mobile width, templates, and Excel or CSV question import. The default block (name, email,
  phone, resume, declaration) always stays. Publishing a form makes a new version.
- Documents tab: a per-job document checklist (file, short answer, date, yes/no), checklist templates, and a check
  that it has at least one item before review.
- Test set tab (team only, never shown to candidates): maximum and pass marks, instructions, labelled PDF papers and an
  answer key visible only to the HR admin and the hiring manager.
- Offer template tab: pick an offer letter template and preview it. Offer letter templates (upload .docx, versions,
  twelve merge fields and no salary field, a salary-wording check, sample preview as PDF) live under
  Settings > Offer templates; a DRAFT placeholder template is seeded for every company.
- Company-wide custom pipeline stages and stage templates (HR admin), chosen per job; changes that would strand open
  applications are refused.

### Apply & status page

- Hosted, branded, mobile-first careers pages for each company: search, department, location and employment-type
  filters; link-only jobs are never listed; internal jobs are listed only to signed-in staff of that company;
  paused or closed jobs say they are not accepting applications.
- Candidates apply from a phone: confirm the email with a 6-digit code (valid 10 minutes, 5 tries, limited sends,
  30-day trusted device), fill the job's own form, upload the resume, review and submit. They get an application
  number and an emailed link to follow it. Typed answers are kept for one day on their own device and cleared after
  sending. A hidden-field trap and an 8-second minimum guard against bots; blocked emails and phones get the same
  neutral message as everyone else.
- Status page: dated progress, withdraw while the application is open, interview confirmation, document upload and
  offer answer, all in one place. A new device first asks for an email code.
- Re-apply rules: allowed after Withdrawn (while the job is open); not after Rejected or after a declined offer.

### Pipeline

- Applicant grid for the whole company, kanban per job (drag only Applied, Screening and Shortlisted), and an
  applicant drawer and full page with History, Emails, Notes, Tags, Decisions, Test score, Documents, Offer and Salary
  tabs.
- Screening moves, reject with a reason from the master list and an optional rejection email, HR-admin restore,
  internal notes (append-only), company tags, bulk move, reject and tag with per-row results, and export.
- Contact details are masked unless the viewer holds the permission (screen and export); compensation answers never
  appear in a payload; unmasking needs a typed reason and is logged.
- "Other applications" tab shows the person's applications in both companies (company, job, number, stage and applied
  date only); opening it is logged. Global search across applicants.
- Hiring managers see jobs of their own departments; panel members see only their own jobs and live interviews.

### Interviews

- Schedule one interview or a whole day of slots (first slot, gap, optional break), edit and reorder slots before
  sending. Each candidate gets an invitation with a calendar file in IST, and the organizer is the sender mailbox.
- Reschedule, postpone and cancel send updates and reset the answer; staff can record a phone-in answer. The
  Interviews screen shows Awaiting, Confirmed or Declined (declines in red, recruiters notified).
- Reminders at 6:00 PM the evening before and a nudge 48 hours after an unanswered invitation.
- Interview day screen: large Present and Absent buttons that work on a phone; an interview packet for the panel
  (summary, test score, answers with sensitive ones hidden, resume, earlier decisions; never shows pay).
- Panel decision (Qualified, Not qualified, On hold) with a required score on the job's scale, who was present and a
  team-only note; changes keep the earlier entry and need a reason; locked once documents are requested.
- Negotiated salary: a panel member who took part in a Qualified interview forwards the figure to HR; only the HR admin
  sees it, masked until Reveal, and every reveal is logged.
- Test scores: one at a time or a keyboard-first grid for the whole day (marks up to the maximum, one decimal), with
  corrections that keep history. Print an A4 interview sheet or every sheet of a day in slot order, and one stamped,
  merged PDF of the day's resumes.

### Documents & offers

- Request documents from a candidate who is Qualified in the last round (checklist frozen on the request, due date
  default seven days, single and bulk). Candidates upload on their status page; staff verify each item or mark it
  Needs re-upload, send one email listing what to fix, and a fully verified set is locked. Overdue flag, a reminder at
  10:00 IST two days before the due date, and cancel (HR admin).
- Release an offer letter from the applicant card: designation, joining date, accept-by date and sender, a filled PDF
  preview, then release. The reference `<COMPANY>/HR/OL/<FY>/<NNNN>` is assigned only at release. Pay wording in a
  letter is refused; a DRAFT placeholder letter cannot be released. Revise (new reference, the old one marked
  replaced) or withdraw (the candidate returns to Documents).
- Candidates accept (tick and type their full name) or decline on their status page, even after the accept-by date.
  On acceptance the application becomes Hired, the hiring manager and HR are notified, and the HR admin gets a hiring
  record PDF with the verified documents and the negotiated salary; every read is logged.

### Messaging

- Ten candidate email templates per company, versioned and sanitised, with preview and test send; fresh draft wording
  seeded for every company. A send log with filters, export and Resend (token-bearing emails are hidden and
  regenerated, never replayed). The (i) sent-history icon for one person or a selection, with a 24-hour repeat-send
  check. Every email carrying the status link shows the same link.
- WhatsApp settings, template map and signed webhook are built but switched off.
- Staff notifications with preferences and the bell.

### Ops

- Docker images, compose files, nginx (TLS, CSP, security headers) and a one-command `deploy.sh` for
  `hrms.vdtc.co.in`, with rollback to an earlier image tag and a backup before every migration.
- Nightly encrypted database backup at 02:00 IST (AES-256-GCM, 30-day retention) and `restore_backup` with a safe
  restore drill into a scratch database.
- System health, Job runs / failed jobs and Event log screens for the technical admin.
- `seed_demo` and `remove_demo` fill and clear realistic demo data for both companies in development only.
- Deploy checks: `deploy.sh` stops unless nginx (uid 101) can read the TLS key; `scripts/certbot-deploy-hook.sh`
  keeps that true after every renewal.

### Security

- Verified against the OWASP Top 10 (2021 and 2025) and the OWASP API Security Top 10 (2023) with automated tests, and
  scanned with bandit, semgrep, pip-audit, npm audit, gitleaks and OWASP ZAP (baseline and API); every finding is
  triaged and none is a confirmed open bug.
- Bulk selections validate ids per row and re-apply row permission in background jobs; file attach checks company and
  owner; access tokens carry a type; production refuses to start without a trusted proxy and strong keys.
- Public routes return explicit fields only; a leak sweep covers every public URL, and the negotiated salary is
  checked in every read, export, print, message, notification, event and log.
- End-to-end tests drive both companies' full hiring flows (requisition to hiring record) and the access, refusal,
  keyboard, zoom and WCAG 2.1 AA guard checks in a real browser.
- Uploaded .docx files are checked as a whole package (no macros, external links, OLE, include fields or decoys);
  PDF actions and scripts are stripped when resumes are merged.
- Every write request now runs its handler in one transaction; a failure after commit no longer turns a saved request
  into a retryable error; rate-limit counters commit on their own connection; an oversize body answers 413; the client
  image runs nginx as an unprivileged user.

### Fixed

- Reloading the page no longer signs the user out (the silent refresh and logout send a JSON body, and the refresh
  race is closed).
- The Resumes PDF prints again; the first focus after a failed apply lands on the visible Choose-file button.
- Offer previews hold no database transaction while LibreOffice converts the letter. Preview, release and revise wait
  up to 180 seconds and the dialog says "Preparing the letter" while LibreOffice starts, instead of a connection error.
- A document request whose items are all optional now completes, so the offer can be released.
- The background scheduler (Celery beat) starts again on Django 6 (django-celery-beat 2.9.0), so interview and document
  reminders, the pending-upload purge, backups and the other timed jobs run. The package is installed after the main
  requirements with `pip install --no-deps -r server/requirements-beat.txt` because its metadata still caps Django
  below 6.1; `scripts\setup-venv.ps1` and the server Docker image do this.
- `dev-up.ps1` starts Redis reliably; the job list carries each job's department id.

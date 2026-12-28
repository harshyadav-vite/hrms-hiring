# U32 triage (security scans, main 30e2b70 + U32 branch)

Raw outputs: `security/reports/*.json`. Tool versions: bandit 1.9.4, semgrep 1.187.0, pip-audit 2.10.1,
npm 11.20.0, gitleaks 8.30.1, OWASP ZAP 2.17.1 (JRE 25.0.5).
Decision vocabulary: `fixed-needed (BUG-U32-NN)`, `false-positive (why)`, `accepted-risk (needs orchestrator sign-off)`.

## C1 static and dependency scans

### bandit (server, tests and migrations excluded): 53 findings (HIGH 1, MEDIUM 3, LOW 49)

| Finding | Location | Decision |
|---|---|---|
| B613 HIGH: bidirectional control characters in source | server/apps/messaging/sanitizer.py:43 | false-positive: the characters are inside the `_CONTROL` regex character class that the sanitizer uses to STRIP bidi and zero-width characters from user text. They are the intended payload of the regex. Hygiene note for the messaging owner (not a bug): spell them as `‏`-style escapes so the source is plainly readable. |
| B608 MEDIUM x3: SQL string built with f-strings | server/core/management/commands/rotate_encrypted_columns.py:60, 66, 76 | false-positive: table, primary-key and column names come from `model._meta` through `connection.ops.quote_name`, never from input. Values are passed as parameters (`%s`). Already marked `# noqa: S608` by the author. |
| LOW x49: B101 assert (23), B105 hard-coded-password heuristic (15), B603/B404/B607 subprocess (8), B110 try/except pass (3) | various | false-positive for B105: the flagged names are token-type/route-spec constants and fixtures, not credentials (checked: accounts/models.py:157, documents/route_specs.py, core/testing/fixtures.py:14, requisitions/factories.py:23). B603/B607 subprocess calls are the fixed LibreOffice / pg tool invocations with argument lists (no shell). B110/B101 low, accepted as code style. |

### semgrep (rules stored locally in security/semgrep/rules: owasp-top-ten, python, django, typescript, react; registry YAML fetched once)

| Finding | Location | Decision |
|---|---|---|
| django nan-injection (1) | server/core/middleware.py:202 (`bool(secret and supplied and ...)`) | false-positive: the value is a header presence check whose result is a boolean; no `float`/`complex`/`bool` cast of user input drives a sink. The comparison already uses `hmac.compare_digest`. |
| Parse warnings (2, not findings): TypeScript parser could not parse two client files | client/src/form-engine/index.ts:3 (`import type`), client/src/modules/documents/documents.test.tsx:29 (generic arrow call) | coverage gap noted, not a security issue. Those two files are not covered by semgrep rules for their syntax; ESLint and tsc cover them. Recorded for the orchestrator. |

### pip-audit (server/requirements.txt + requirements-beat.txt, 62 packages resolved incl. transitive): 0 known vulnerabilities. pass.

### npm audit
- client, `--omit=dev`: 0 vulnerabilities. pass.
- client, full: 1 low, `minimatch` (low-severity advisory; details in security/reports/npm-audit-client.json). accepted-risk, approved by the orchestrator (sign-off 09-12-2026). Reason: it is a dev-only transitive dependency of the lint toolchain, so it is not in the shipped bundle (`npm audit --omit=dev` on client is clean). The only fix is a lockfile change, which U32 may not make; it is to be picked up by the dependency owner as routine hygiene.
- e2e, `--omit=dev` and full: 0. pass.

### gitleaks (full git history, `--redact`, config `.gitleaks.toml`): 0 findings after sign-off

Before the allowlist: 22 generic-api-key hits across 15 commits, all in test files, all literal test values
(idempotency keys, test passwords and tokens). Decision: false-positive (test literals).

Allowlist (approved by the orchestrator, sign-off on 09-12-2026 after re-running gitleaks on main and spot-checking
the values as dummy literals). Limited to test files only:
- `^server/apps/[^/]+/tests/.*`, `^server/apps/[^/]+/[^/]+/tests/.*`
- `^server/core/tests/.*`
- `^client/src/.*\.test\.tsx?$`

Nothing broader: no fixtures, factories, settings, scripts or application code. Re-run result: 0 findings, and 0 findings
outside those paths. A no-git gitleaks scan of `security/reports` finds 0 leaks, so the committed reports hold no
secret values. Secret values are not reproduced here.

## C2 OWASP ZAP 2.17.1 (localhost only: SPA http://localhost:5232, API http://localhost:8132)

Staff bearer token: a demo HR admin (hr.u32@vdtc.co.in in the hrms_u32 database), set and signed in by
security/zap/fetch_token.py per run. The token lives only in the process environment and the ZAP replacer rule
(removed afterwards). It is not in any report (the script refuses to write a report containing it).

### Baseline (zap-baseline.json, passive spider of the SPA origin): High 0, Medium 6, Low 5, Informational 4
| Alert | Where | Decision |
|---|---|---|
| Missing anti-clickjacking header (x-frame-options) x3 (10020) | Vite dev server `/`, `/robots.txt`, `/sitemap.xml` | n_a-dev. Prod: docker/nginx-security-headers.conf sets `X-Frame-Options: DENY` on the server block. |
| CSP header not set x3 (10038) | same paths | n_a-dev. Prod: docker/nginx-security-headers.conf sets Content-Security-Policy; a dev-only Vite page needs inline scripts. |
| X-Content-Type-Options missing x3 (10021) | same paths and `/src/main.tsx`, `/@vite/client` | n_a-dev. Prod: `nosniff` in docker/nginx-security-headers.conf. |
| Modern Web Application (10109) x3, Suspicious comments (10027) on `/@vite/client` | Vite dev client | Informational: Vite's own client code, not app code. false-positive. |

### API (zap-api.json, fresh ZAP session, end-to-end re-run): High 1, Medium 179, Low 316, Informational 1644
Authenticated active scan of `/api/v1/` (OpenAPI import of the dev schema with a servers entry, then the spider; 278 distinct alert URLs, 28 of them public), then an unauthenticated pass over `/api/v1/public/`. The public pass runs without the token.

| Alert | Count | Decision |
|---|---|---|
| Spring4Shell (40045), High, confidence Medium, POST `/api/v1/public/companies/slug` with payload `class.module.classLoader.DefaultAssertionStatus=nonsense` | 1 | false-positive. The application is Django, not Spring. The evidence is a plain `HTTP/1.1 400 Bad Request` for an unparsed body; no Java class loading is possible here. |
| CSP header not set (10038) on JSON API responses | 177 | n_a-dev. Prod: `location /api/` in docker/nginx.conf:78-97 includes the security-headers snippet (CSP there at docker/nginx-security-headers.conf:11). |
| HTTP Only Site (plain http) | 2 | n_a-dev (B07: HSTS and Secure cookies only in prod settings). Prod: TLS plus `Strict-Transport-Security` (docker/nginx-security-headers.conf:3). |
| Server header leaks version | 316 | n_a-dev. Prod: `server_tokens off;` at docker/nginx.conf:5 hides the version. The dev server is Django runserver. |
| User Agent Fuzzer | 1644 | Informational: ZAP's own fuzzing responses, no finding. |

Authenticated pass: High 0, Medium 140, Low 278 (the rest are the public pass). No authorization, injection, or data-exposure alert was raised.

Coverage gaps (honest limits):
- The `/api/v1/dev/` endpoints (dev only) produced no alerts and are not in the OpenAPI schema; not covered.
- The OpenAPI import now succeeds: the script adds a servers entry to a copy of the dev schema before importing
  (security/zap/zap_run.py). ZAP's importFile returns a list of error messages, so the empty list printed by the script
  means success, not zero URLs. The earlier run (before the fix) had imported nothing; that run is superseded.
- ZAP active scan is limited to what the schema and spider reach; this is not a full penetration test.

Result: no true positives from ZAP. No BUG ids raised by the ZAP run.

## v1.6.0 release gate (22-12-2026, U60)

- **pip-audit:** Django 6.1.3 had 7 advisories (incl. CVE-2026-132092, SQL injection in `range`/`in` lookups with percent signs in aliases or key transforms). Fixed by pinning Django 6.1.4 (BUG-U60-01); re-run clean.
- **bandit:** HIGH 0, MEDIUM 3 (B608, unchanged false positives), LOW 52.
- **semgrep:** 2 false positives: `nan-injection` (core/middleware.py, unchanged) and `dangerouslySetInnerHTML` in `SafeHtml.tsx`, which renders DOMPurify output only (server sanitizer nh3/html5 + client DOMPurify, ADR-U47-01).
- **npm audit:** client prod 0, client full 1 low (minimatch, dev-only, accepted as in v1.5), e2e prod 0. Tiptap 3.35.2 exact pin, MIT (SEC-V16-07 test).
- **gitleaks:** 0 over the full history, with and without the allowlist.
- **ZAP:** not re-run (v1.5 decision): run before the first production deploy (FOLLOWUPS).

## v1.7.0 release (28-12-2026)

- **Scans not re-run; the v1.6.0 reports above stand.** No dependency changed between v1.6.0 and v1.7.0 (`server/requirements*.txt`, `client/package.json`, `e2e/package.json` identical apart from the version field), so pip-audit and npm audit would repeat the v1.6.0 results.
- The code change is the client UI redesign (U66–U77, no API or model change) and one small server feature (U78: `StageTemplate.workman_onboarding`, set only by a management command, ignored by the API; `postHireSteps` on three read endpoints).
- **OWASP Top 10 and API Top 10:** the `server/tests/security` tests passed in the v1.7.0 server run (8410 passed). E2E guards 34/34 (access control, candidate refusals, axe WCAG 2.1 AA).
- **Open privacy item (FOLLOWUPS):** document checklist items marked `sensitive_pii` are not access-restricted; `documents.view` (recruiter, panel seat) opens them. Decision pending with the user.
- **ZAP:** still to run before the first production deploy (FOLLOWUPS).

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

### pip-audit (server/requirements.txt, 62 packages resolved incl. transitive): 0 known vulnerabilities. pass.

### npm audit
- client, `--omit=dev`: 0 vulnerabilities. pass.
- client, full: 1 low, `minimatch` (dev-only transitive via the lint toolchain; fix available only through a lockfile change). accepted-risk: low severity, not in the shipped bundle, lockfile change needs orchestrator sign-off.
- e2e, `--omit=dev` and full: 0. pass.

### gitleaks (full git history, `--redact`, default ruleset, `.gitleaks.toml` with no allowlist): 22 findings across 15 commits, all rule `generic-api-key`, all in test files.

Every hit is a literal string in a test file: idempotency keys, test passwords and test tokens (`HTTP_IDEMPOTENCY_KEY=...`, `LINK_TOKEN = ...`, `temporaryPassword`, `BROWSER_GUARD_BYPASS_SECRET = ...` in tests). Locations (file:line at scan time): interviews/tests/test_decision.py:149,150; offers/tests/test_candidate.py:158; candidates/tests/test_status.py:332,335; messaging/tests/test_review_fixes.py:335 (historic commit b8f44e2b2a); messaging/tests/test_secret_redaction.py:18; messaging/tests/test_whatsapp.py:129 (historic commit b2489ac19d); messaging/tests/test_history_log.py:480; jobs/tests/test_api_review.py:87,90; messaging/tests/test_templates.py:402; jobs/tests/test_api_details.py:182,188; client/src/modules/admin-users/UsersPage.test.tsx:195,261; accounts/tests/test_lockout.py:20; core/tests/test_middleware_formatting.py:134,287; core/tests/test_events.py:321; core/tests/test_idempotency.py:91; core/tests/test_logging.py:76.

Decision: false-positive (test literals). I did NOT add allowlist entries: the brief allows allowlisting only fixtures proven fake, and I have not verified all 22 values one by one. The orchestrator should either approve path-scoped allowlist entries for these test files or ask for the literals to be made obviously fake. Until then gitleaks is reported as `fail` in tools-summary.json (22 unresolved, all false positives).
Secret values are not reproduced here. A separate gitleaks run over `security/reports` (no-git) found 0 leaks, so the committed reports contain no secret values.

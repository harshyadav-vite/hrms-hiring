# Security scans (U32)

Repeatable scans for the HRMS Hiring Module: bandit, semgrep, pip-audit, npm audit, gitleaks, and OWASP ZAP
(baseline + API scan). Decisions are in `reports/triage.md`; the machine-readable summary for U31 and U35 is
`reports/tools-summary.json`.

## Rerun everything (one command)

```powershell
powershell -ExecutionPolicy Bypass -File security\run-all.ps1            # static scans + ZAP + summary
powershell -ExecutionPolicy Bypass -File security\run-all.ps1 -SkipZap   # static scans + summary only
```

`run-all.ps1` runs, in order: `run-static.ps1` (C1), then the dev stack for ZAP (reset `hrms_u32`, `dev-up`,
`seed_u32.py`), ZAP in daemon mode on 127.0.0.1:8090, `zap\run-zap.ps1` (C2), ZAP shutdown, `dev-down`, and
finally `summarize.py` (C3). Logs go to `local-stack\run\u32-*.log`. Only processes the script starts are stopped.

Individual steps:

| Step | Command |
|---|---|
| Static and dependency scans | `security\run-static.ps1` |
| Demo data for ZAP | `server\.venv\Scripts\python.exe -I security\zap\seed_u32.py` (run from `server\`) |
| ZAP daemon | `local-stack\tools\zap\ZAP_2.17.1\zap.bat -daemon -port 8090 -host 127.0.0.1 -dir local-stack\tools\zap\zap-home -config api.disablekey=true` (with `JAVA_HOME` and `PATH` pointing at `local-stack\tools\jre\jdk-25.0.5.1+2-jre`; JRE 25 must come first, or ZAP fails with an UnsupportedClassVersionError) |
| Baseline + API scan | `security\zap\run-zap.ps1` (`-SkipBaseline` to skip the baseline) |
| Summary | `server\.venv\Scripts\python.exe -I security\summarize.py` |
| Stop ZAP | `server\.venv\Scripts\python.exe -I security\zap\zap_run.py shutdown` |

## Tools and versions

| Tool | Version | Location |
|---|---|---|
| bandit | 1.9.4 | `local-stack\tools\venv\Scripts\bandit.exe` |
| semgrep | 1.187.0 | `local-stack\tools\venv\Scripts\semgrep.exe` (`--metrics=off`) |
| pip-audit | 2.10.1 | `local-stack\tools\venv\Scripts\pip-audit.exe` |
| npm | 11.20.0 | system Node |
| gitleaks | 8.30.1 | `local-stack\tools\gitleaks\gitleaks.exe` |
| OWASP ZAP | 2.17.1 | `local-stack\tools\zap\ZAP_2.17.1\` (JRE 25.0.5) |

## Semgrep rules (stored locally)

`security/semgrep/rules/` holds the registry rule packs `owasp-top-ten`, `python`, `django`, `typescript`, `react`.
They were downloaded once, as YAML from `https://semgrep.dev/c/p/<pack>` (Accept: application/x-yaml), and committed.
The scan itself uses only these local files and makes no registry call. To refresh them, repeat that download
deliberately; do not let a scan fetch them.

## Configs and scripts

- `run-static.ps1`: C1 scans, raw outputs in `reports/`.
- `.gitleaks.toml`: default ruleset, no allowlist (allowlisting needs orchestrator sign-off).
- `zap/zap_run.py`: ZAP JSON API driver (stdlib only). Refuses non-localhost targets and refuses to write a report
  that contains the token.
- `zap/run-zap.ps1`: fetches the staff token into an environment variable for the process, runs the baseline and the
  API scan, clears the variable.
- `zap/fetch_token.py`: sets a fresh random password for the demo HR admin in `hrms_u32` and prints only the access
  token. Nothing is written to disk.
- `zap/seed_u32.py`: demo data (VDTC company, one HR admin, one published job). Built with the test factories
  because the publish workflow needs two approvers and readiness checks. For scans only; never run it on the shared
  `hrms` database.
- `summarize.py`: builds `reports/tools-summary.json` (fields: tool, version, command, ranAt, result, high, medium,
  low, bugs, report; plus raw, triage, notes). Result is `pass` when nothing is left open after triage.

## Reports

No secrets are committed. A no-git gitleaks scan of `security/reports` must report zero leaks before commit.
Gitleaks output is redacted (`--redact`). ZAP output contains alert metadata only.

## Known limits

- The dev stack serves over http (B07). HSTS, Secure cookies and the security headers are production controls
  (`docker/nginx.conf`, `docker/nginx-security-headers.conf`, `server/config/settings/prod.py`); ZAP findings for them
  are recorded as `n_a-dev` in triage.md.
- The `/api/v1/dev/` endpoints are not covered by the ZAP OpenAPI import.
- ZAP is run against the localhost dev stack only; this is not a penetration test.

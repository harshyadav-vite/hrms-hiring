# W1 integration tests (U18)

These tests drive the W0 and W1 endpoints through real HTTP calls (`api(user)` and `anon_api`, never
forced authentication) and sweep every mounted route. The route list is read from Django's URL
resolver (`_routes.py`), so a route added later is swept automatically. They cover the sign-in
session (login, refresh rotation, reuse detection, idle and absolute limits, lockout, password reset
and forced change), company scoping and object-level isolation (401, 403 `COMPANY_ACCESS_DENIED`,
404 BOLA), the permission matrix of CONTRACTS 4.6 (checked against the live registry too), company
set-up end to end with a stub mail transport, idempotency replay and reuse, and event and log
hygiene (actor and IP on every mutation; no secret, token or search text in any event or log line).
Known defects are `xfail(strict=True)` with a `BUG-U18-NN` reason.

Run from `server/`:

    .venv\Scripts\python.exe -m pytest tests/integration/w1 -q

or the whole server suite with `scripts\test-server.ps1` from the worktree root.

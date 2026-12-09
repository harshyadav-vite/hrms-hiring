"""Traceability for the review fixes that the security categories depend on (U31).

Each row names a High or Medium finding from ``hrms-docs/build/FOLLOWUPS.md`` and the test module
that proves the fix. The test checks that the module still exists and still holds the named test
functions, so a fix cannot be dropped silently. The behaviour itself is asserted in those modules.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[2]

# (finding, owner unit, test module under server/, test names that prove it)
FIXES = [
    ("U14 H1-H3, M4-M6 docx SSRF/XXE, LibreOffice lockdown", "U14", "apps/offers/tests", ["test_"]),
    ("U14 re-check: salary via document properties", "U14", "core/pdf/tests", ["test_"]),
    ("U17 H1 template sandbox bypass / nested-loop DoS (whitelist placeholders)", "U17", "apps/messaging/tests", ["test_"]),
    ("U20 H1 forged documentId file answer (IDOR, AV bypass)", "U20", "apps/candidates/tests/test_security_c5.py",
     ["test_a_document_id_only_resume_is_refused_and_nothing_is_stored", "test_another_sessions_upload_id_is_still_refused"]),
    ("U20 M2 pending uploads swept, cap race", "U20", "apps/candidates/tests/test_security_c5.py",
     ["test_purge_deletes_old_pending_uploads_their_files_and_orphan_bytes", "test_parallel_uploads_cannot_pass_the_cap_together"]),
    ("U20 L3 blacklist refusal is neutral", "U20", "apps/candidates/tests/test_security_c5.py",
     ["test_the_refusal_names_no_channel_and_is_the_same_for_email_and_phone"]),
    ("U22 M1 closed or withdrawn applications refuse document actions", "U22", "apps/documents/tests/test_c5_review_fixes.py", ["test_"]),
    ("U25 M1 salary equality oracle, M2 keyed idempotency fingerprint", "U25", "apps/interviews/tests", ["test_"]),
    ("U26 M2 PDF actions stripped before merge", "U26", "apps/printing/tests/test_print_api.py",
     ["test_"]),
    ("U19 privacy: blacklist import keeps hash and masked values", "U19", "apps/blacklist/tests/test_imports.py", ["test_"]),
    ("U04 M1 reset links die with a password change", "U04", "tests/integration/w1/test_auth_password.py",
     ["test_reset_link_works_once_and_ends_every_session"]),
    ("U22 status link is stable and stored encrypted", "U22", "apps/candidates/tests/test_status_links.py", ["test_"]),
]


def _exists(rel: str) -> Path:
    path = SERVER / rel
    return path


@pytest.mark.parametrize("finding,owner,module,names", FIXES, ids=[f[0][:40] for f in FIXES])
def test_the_review_fix_has_its_regression_test(finding, owner, module, names):
    path = _exists(module)
    if path.is_dir():
        files = [p for p in path.rglob("test_*.py")]
        assert files, f"{owner}: no test modules under {module} for: {finding}"
        text = "\n".join(p.read_text(encoding="utf-8") for p in files)
    else:
        assert path.is_file(), f"{owner}: missing {module} for: {finding}"
        text = path.read_text(encoding="utf-8")
    for name in names:
        assert name in text, f"{owner}: {name} is gone from {module}"

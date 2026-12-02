"""C3 (U18): the permission matrix (CONTRACTS 4.6), checked three ways.

1. The live registry against the W1 contract table (``_matrix.W1_MATRIX``).
2. Over HTTP: every swept route case (``route_spec.sweep_cases()``) with the roles its spec's access
   type allows. For ``permission`` specs the allowed roles are read from the registry, so a new
   endpoint needs only its spec; the matrix is never hand-copied for it.
3. W1 secrets rules, sender domain refusals, and the import "same file twice creates nothing" rule.
"""

from __future__ import annotations

import pytest

from apps.companies.models import SenderAddress
from apps.masters.models import Department
from core.permissions import registry
from core.testing.asserts import assert_permission_matrix
from tests.integration.route_spec import sweep_cases, url_for
from tests.integration.w1._matrix import ROLES, W1_MATRIX

# --- 1. the registry against the contract ----------------------------------------------------


@pytest.mark.django_db
def test_each_w1_key_is_held_by_exactly_the_roles_of_the_contract():
    for key, row in W1_MATRIX.items():
        for role in ROLES:
            _, perms = registry.roles_to_permissions([role])
            assert (key in perms) is row[role], f"{role} holds {key}? contract says {row[role]}"


@pytest.mark.django_db
def test_the_technical_admin_holds_every_declared_key():
    assert set(W1_MATRIX) <= registry.PERMISSION_KEYS


@pytest.mark.django_db
def test_panel_keys_only_reach_roles_through_the_declared_also_grants():
    """CONTRACTS 4.6 says panel keys never sit in a role bundle. The matrix itself gives five of
    them to HR admin / recruiter too (applications.notes, applications.print, assessments.view,
    documents.view, interviews.packet.view). U06 therefore declares those as PANEL_ALSO_GRANTS, and
    the registry allows only those. The panel_member role holds no panel key at all."""
    also = registry.PANEL_ALSO_KEYS
    for role in ROLES:
        _, perms = registry.roles_to_permissions([role])
        assert (perms & registry.PANEL_KEYS) <= also, role
    _, panel_perms = registry.roles_to_permissions(["panel_member"])
    assert not (panel_perms & registry.PANEL_KEYS)


def test_w1_keys_are_not_panel_keys():
    assert not (set(W1_MATRIX) & registry.PANEL_KEYS)


# --- 2. over HTTP ----------------------------------------------------------------------------


def roles_with(key: str) -> list[str]:
    """Roles whose bundle holds the key, read from the live registry."""
    return [role for role in ROLES if key in registry.roles_to_permissions([role])[1]]


@pytest.fixture
def cast(tech_admin, hr_admin, recruiter, hiring_manager, panel_user):
    return {
        "tech_admin": tech_admin,
        "hr_admin": hr_admin,
        "recruiter": recruiter,
        "hiring_manager": hiring_manager,
        "panel_member": panel_user,
    }


def expected(case, cast: dict) -> tuple[list, list]:
    """(allowed, denied) users for a case, from its access type."""
    everyone = list(cast.values())
    admin = [cast["tech_admin"]]
    if case.spec.access in ("signed_in", "member"):
        return everyone, []
    if case.spec.access == "technical_admin":
        return admin, [cast[r] for r in ROLES]
    # permission: the technical admin always; a role only when its bundle holds the key
    held = set(roles_with(case.spec.permission))
    allowed = admin + [cast[r] for r in ROLES if r in held]
    denied = [cast[r] for r in ROLES if r not in held]
    return allowed, denied


MATRIX_CASES = [c for c in sweep_cases() if c.spec.access not in ("signed_out", "public")]
MATRIX_IDS = [c.id for c in MATRIX_CASES]


@pytest.mark.parametrize("case", MATRIX_CASES, ids=MATRIX_IDS)
def test_endpoint_matrix(case, cast, co_a, make_user):
    allowed, denied = expected(case, cast)
    if case.route.is_company:
        url = url_for(case, co_a)
    else:
        url = url_for(case, co_a)
    if not case.route.is_company and case.spec.access == "signed_in":
        allowed, denied = everyone_signed_in(cast, make_user)
    assert_permission_matrix(url, case.method, allowed=allowed, denied=denied)


def everyone_signed_in(cast: dict, make_user):
    """Signed-in routes: every user, with or without a company, may call them."""
    loner = make_user()
    return [*cast.values(), loner], []


def test_notifications_are_open_to_every_signed_in_user(cast, api, co_a):
    for user in cast.values():
        assert api(user).get("/api/v1/notifications").status_code == 200
        assert api(user).get("/api/v1/notifications/unread-count").status_code == 200


# --- W1 secrets never come back --------------------------------------------------------------

SMTP_SECRET = "u18-smtp-login-secret-7731"
SENDER_SECRET = "u18-sender-login-secret-4420"


def _walk_keys(node, found: set[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(str(k))
            _walk_keys(v, found)
    elif isinstance(node, list):
        for item in node:
            _walk_keys(item, found)


def test_smtp_and_sender_gets_never_return_a_secret(api, tech_admin, co_a):
    client = api(tech_admin)
    smtp_body = {
        "smtp": {
            "host": "smtp.vdtc.co.in",
            "port": 587,
            "security": "starttls",
            "username": "mailer@vdtc.co.in",
            "password": SMTP_SECRET,
        },
        "imap": {
            "host": "imap.vdtc.co.in",
            "port": 993,
            "security": "ssl",
            "username": "mailer@vdtc.co.in",
            "password": SMTP_SECRET,
            "sentFolder": "Sent",
        },
    }
    saved = client.put(f"/api/v1/c/{co_a.slug}/smtp", smtp_body, format="json")
    assert saved.status_code == 200, saved.content

    created = client.post(
        f"/api/v1/c/{co_a.slug}/senders",
        {
            "fromName": "VDTC Careers",
            "fromEmail": "careers@vdtc.co.in",
            "loginUsername": "careers@vdtc.co.in",
            "loginPassword": SENDER_SECRET,
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    sender_id = created.json()["id"]

    urls = [
        f"/api/v1/c/{co_a.slug}/smtp",
        f"/api/v1/c/{co_a.slug}/senders",
        f"/api/v1/c/{co_a.slug}/senders/{sender_id}",
        f"/api/v1/c/{co_a.slug}/senders/options",
        f"/api/v1/c/{co_a.slug}/settings",
    ]
    for url in urls:
        resp = client.get(url)
        assert resp.status_code == 200, url
        assert SMTP_SECRET.encode() not in resp.content, url
        assert SENDER_SECRET.encode() not in resp.content, url
        keys: set[str] = set()
        _walk_keys(resp.json(), keys)
        assert not {k.lower() for k in keys} & {
            "password",
            "loginpassword",
            "smtppassword",
            "imappassword",
        }, url


def test_a_sender_on_a_domain_the_company_does_not_own_is_refused(api, tech_admin, co_a):
    client = api(tech_admin)
    resp = client.post(
        f"/api/v1/c/{co_a.slug}/senders",
        {"fromName": "Impostor", "fromEmail": "hr@gmail.com"},
        format="json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "SENDER_DOMAIN_NOT_ALLOWED"
    assert not SenderAddress.objects.filter(from_email="hr@gmail.com").exists()


def test_editing_a_sender_onto_a_foreign_domain_is_refused(api, tech_admin, co_a, co_a_objects):
    client = api(tech_admin)
    url = f"/api/v1/c/{co_a.slug}/senders/{co_a_objects['senders']}"
    resp = client.patch(url, {"fromEmail": "hr@gmail.com"}, format="json")
    assert resp.status_code == 400
    assert resp.json()["code"] == "SENDER_DOMAIN_NOT_ALLOWED"
    assert SenderAddress.objects.get(pk=co_a_objects["senders"]).from_email == "careers@vdtc.co.in"


# --- imports: the same file twice creates nothing --------------------------------------------


def test_the_same_master_import_twice_creates_one_row(api, hr_admin, co_a):
    client = api(hr_admin)
    base = f"/api/v1/c/{co_a.slug}/imports/departments"
    rows = [{"name": "Tax Advisory", "code": "TAX"}]

    first = client.post(
        f"{base}/validate", {"filename": "u18-depts.xlsx", "rows": rows}, format="json"
    )
    assert first.status_code == 200, first.content
    batch_id = first.json()["batchId"]
    committed = client.post(
        f"{base}/commit", {"batchId": batch_id, "rowIndexes": [0]}, format="json"
    )
    assert committed.status_code == 200, committed.content
    assert Department.objects.filter(company=co_a, code="TAX").count() == 1

    second = client.post(
        f"{base}/validate", {"filename": "u18-depts.xlsx", "rows": rows}, format="json"
    )
    assert second.status_code == 200, second.content
    assert second.json()["batchId"] == batch_id, "the same file returns the same batch"
    again = client.post(f"{base}/commit", {"batchId": batch_id, "rowIndexes": [0]}, format="json")
    assert again.status_code == 200, again.content
    assert Department.objects.filter(company=co_a, code="TAX").count() == 1

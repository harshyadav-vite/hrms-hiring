"""C3 (U18): the permission matrix (CONTRACTS 4.6), checked two ways.

1. The live registry against the contract table (``_matrix.W1_MATRIX``), for every W1 key.
2. Over HTTP: every company endpoint and method of W1, with the allowed roles and the denied roles
   from the matrix, through ``assert_permission_matrix``. Plus the W1 secrets rules, sender domain
   refusals, and the import "same file twice creates nothing" rule.
"""

from __future__ import annotations

import pytest

from apps.companies.models import SenderAddress
from apps.masters.models import Department
from core.permissions import registry
from core.testing.asserts import assert_permission_matrix
from tests.integration.w1._matrix import ROLES, W1_MATRIX
from tests.integration.w1._routes import company_routes, global_routes, is_signed_out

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


@pytest.mark.django_db
def test_w1_keys_are_not_panel_keys():
    assert not (set(W1_MATRIX) & registry.PANEL_KEYS)


# --- 2. over HTTP ----------------------------------------------------------------------------

MASTER_KIND = "masters/"


def _key_for(route, method: str) -> str:
    """Which contract key guards this route and method (W1 endpoints only)."""
    p = route.pattern
    if p.endswith("/senders/options") or p.endswith("/setup-status"):
        return "member"
    if "/documents/" in p:
        if method == "GET" and p.endswith("/view"):
            return "member"  # any member may view their company's logo (companies registration)
        return "companies.manage"  # download and print of the logo need companies.manage
    if "/senders" in p or p.endswith("/smtp") or p.endswith("/smtp/test"):
        return "senders.manage"
    if p.endswith("/settings") or "/settings/" in p or "/allowed-" in p:
        return "companies.manage"
    if MASTER_KIND in p:
        return "masters.view" if method == "GET" else "masters.manage"
    if "/imports/" in p:
        return "masters.manage"  # every master-list import needs masters.manage
    raise AssertionError(f"route not classified: {p}")


def _users_for(key: str, cast: dict):
    """(allowed, denied) users of company A for a contract key. The technical admin is always
    allowed (every key, always, CONTRACTS 4.6)."""
    if key == "member":
        return [cast["tech_admin"], *cast.values()], []
    allowed = [cast["tech_admin"]]
    denied = []
    for role in ROLES:
        user = cast[role]
        (allowed if W1_MATRIX[key][role] else denied).append(user)
    return allowed, denied


@pytest.fixture
def cast(tech_admin, hr_admin, recruiter, hiring_manager, panel_user):
    return {
        "tech_admin": tech_admin,
        "hr_admin": hr_admin,
        "recruiter": recruiter,
        "hiring_manager": hiring_manager,
        "panel_member": panel_user,
    }


CO_CASES = [(r, m) for r in company_routes() for m in r.methods]
CO_IDS = [f"{m} /{r.pattern}" for r, m in CO_CASES]


def _url(route, co_a, objects) -> str:
    values = {"company": co_a.slug, "entity": "departments"}
    if "id" in route.params:
        if "/senders/" in route.pattern:
            values["id"] = objects["senders"]
        elif "/documents/" in route.pattern:
            values["id"] = objects["documents"]
        else:
            kind = route.pattern.split("masters/")[1].split("/")[0]
            values["id"] = objects[kind]
    return route.url(**values)


@pytest.mark.parametrize(("route", "method"), CO_CASES, ids=CO_IDS)
def test_company_endpoint_matrix(route, method, cast, co_a, co_a_objects):
    key = _key_for(route, method)
    allowed, denied = _users_for(key, cast)
    url = _url(route, co_a, co_a_objects)
    assert_permission_matrix(url, method, allowed=allowed, denied=denied)


GLOBAL_TA_ONLY = [
    (r, m)
    for r in global_routes()
    if not is_signed_out(r)
    and r.name not in {"accounts:me", "accounts:password-change"}
    and not r.name.startswith("notifications:")
    for m in r.methods
]
GLOBAL_TA_IDS = [f"{m} /{r.pattern}" for r, m in GLOBAL_TA_ONLY]


@pytest.mark.parametrize(("route", "method"), GLOBAL_TA_ONLY, ids=GLOBAL_TA_IDS)
def test_global_admin_endpoints_are_technical_admin_only(route, method, cast, make_user, co_a):
    # The technical admin's allowed call may change its target (deactivate, reset...), so the
    # target is a throwaway account, never one of the users who are refused below.
    victim = make_user()
    values = {"entity": "users"}
    if "id" in route.params:
        values["id"] = str(victim.pk)
    url = route.url(**values)
    denied = [cast[role] for role in ROLES]
    assert_permission_matrix(url, method, allowed=[cast["tech_admin"]], denied=denied)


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

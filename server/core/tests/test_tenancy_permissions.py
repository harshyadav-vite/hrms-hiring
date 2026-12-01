import sys
import types

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from django.urls import path
from rest_framework.response import Response

from apps.accounts.models import CompanyMembership
from core.permissions import registry
from core.permissions.drf import (
    require_any_permission,
    require_global_permission,
    require_permission,
)
from core.permissions.roles import ROLES
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)
from core.views import CompanyAPIView, GlobalAPIView, PublicAPIView


class Ping(CompanyAPIView):
    def get(self, request, company):
        ctx = request.ctx
        return Response(
            {
                "company": ctx.company.slug,
                "roles": sorted(ctx.roles),
                "perms": sorted(ctx.perms),
                "department_ids": sorted(str(d) for d in ctx.department_ids),
                "is_technical_admin": ctx.is_technical_admin,
                "source": ctx.source,
            }
        )


class NeedsManage(CompanyAPIView):
    permission_classes = [require_permission("masters.manage")]

    def get(self, request, company):
        return Response({"ok": True})


class NeedsEither(CompanyAPIView):
    permission_classes = [require_any_permission("masters.manage", "users.manage")]

    def get(self, request, company):
        return Response({"ok": True})


class Typo(CompanyAPIView):
    permission_classes = [require_permission("masters.mange")]

    def get(self, request, company):
        return Response({"ok": True})


class GlobalOnly(GlobalAPIView):
    permission_classes = [require_global_permission("users.manage")]

    def get(self, request):
        return Response({"ok": True})


class PublicThing(PublicAPIView):
    def get(self, request):
        return Response({"has_ctx": hasattr(request, "ctx"), "user": request.user is None})


urlpatterns = [
    path("api/v1/c/<slug:company>/ping", Ping.as_view()),
    path("api/v1/c/<slug:company>/manage", NeedsManage.as_view()),
    path("api/v1/c/<slug:company>/either", NeedsEither.as_view()),
    path("api/v1/c/<slug:company>/typo", Typo.as_view()),
    path("api/v1/global-only", GlobalOnly.as_view()),
    path("api/v1/public/thing", PublicThing.as_view()),
]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]


# --- company resolution ---


def test_member_gets_context_with_role_permissions(api, hr_admin, company):
    body = api(hr_admin).get(f"/api/v1/c/{company.slug}/ping").json()
    assert body["company"] == "vdtc" and body["roles"] == ["hr_admin"]
    assert set(body["perms"]) == set(registry.ROLE_BUNDLES["hr_admin"])
    assert body["isTechnicalAdmin"] is False and body["source"] == "api"


def test_unknown_company_slug_is_404(api, hr_admin):
    assert_problem(api(hr_admin).get("/api/v1/c/nope/ping"), 404, "NOT_FOUND")


def test_inactive_company_is_404(api, hr_admin, company):
    company.status = "inactive"
    company.save()
    assert_problem(api(hr_admin).get(f"/api/v1/c/{company.slug}/ping"), 404, "NOT_FOUND")


def test_non_member_is_refused_not_switched(api, outsider, company):
    resp = api(outsider).get(f"/api/v1/c/{company.slug}/ping")
    assert_problem(resp, 403, "COMPANY_ACCESS_DENIED")
    assert_other_company_denied(api(outsider), "get", f"/api/v1/c/{company.slug}/ping")


def test_unauthenticated_company_request_is_401(anon_api, company):
    assert_problem(anon_api.get(f"/api/v1/c/{company.slug}/ping"), 401, "NOT_AUTHENTICATED")


def test_technical_admin_enters_any_company_with_all_keys(api, tech_admin, company, other_company):
    for target in (company, other_company):
        body = api(tech_admin).get(f"/api/v1/c/{target.slug}/ping").json()
        assert body["roles"] == ["technical_admin"] and body["isTechnicalAdmin"] is True
        assert set(body["perms"]) == set(registry.PERMISSION_KEYS)


def test_removed_membership_is_refused_on_the_very_next_request(api, hr_admin, company):
    client = api(hr_admin)
    assert client.get(f"/api/v1/c/{company.slug}/ping").status_code == 200
    CompanyMembership.objects.filter(user=hr_admin, company=company).update(status="inactive")
    assert_problem(client.get(f"/api/v1/c/{company.slug}/ping"), 403, "COMPANY_ACCESS_DENIED")


def test_changed_roles_apply_on_the_next_request(api, make_user, company):
    user = make_user(company=company, roles=["hr_admin"])
    client = api(user)
    assert client.get(f"/api/v1/c/{company.slug}/manage").status_code == 200
    CompanyMembership.objects.filter(user=user).update(roles=["recruiter"])
    assert_problem(client.get(f"/api/v1/c/{company.slug}/manage"), 403, "FORBIDDEN")


def test_departments_come_from_the_membership(api, hiring_manager, department, company):
    body = api(hiring_manager).get(f"/api/v1/c/{company.slug}/ping").json()
    assert body["departmentIds"] == [str(department.id)]


def test_user_in_two_companies_is_scoped_per_company(api, make_user, company, other_company):
    user = make_user(company=company, roles=["hr_admin"])
    CompanyMembership.objects.create(user=user, company=other_company, roles=["recruiter"])
    client = api(user)
    assert client.get(f"/api/v1/c/{company.slug}/ping").json()["roles"] == ["hr_admin"]
    assert client.get(f"/api/v1/c/{other_company.slug}/ping").json()["roles"] == ["recruiter"]


def test_roles_union_for_several_roles(api, make_user, company, monkeypatch):
    """E07: a user holding several roles gets the union of their bundles."""
    state = dict(registry._get())
    state["bundles"] = {
        **state["bundles"],
        "recruiter": frozenset({"masters.view"}),
        "hiring_manager": frozenset({"users.manage"}),
    }
    monkeypatch.setattr(registry, "_state", state)
    user = make_user(company=company, roles=["recruiter", "hiring_manager"])
    ctx_perms = api(user).get(f"/api/v1/c/{company.slug}/ping").json()["perms"]
    assert set(ctx_perms) == {"masters.view", "users.manage"}


# --- permission classes ---


def test_permission_matrix_for_a_keyed_endpoint(
    hr_admin, recruiter, hiring_manager, panel_user, tech_admin, outsider, company
):
    assert_permission_matrix(
        f"/api/v1/c/{company.slug}/manage",
        "get",
        allowed=[hr_admin, tech_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
    )


def test_require_any_permission(api, recruiter, hr_admin, company):
    assert api(hr_admin).get(f"/api/v1/c/{company.slug}/either").status_code == 200
    assert_problem(api(recruiter).get(f"/api/v1/c/{company.slug}/either"), 403, "FORBIDDEN")


def test_undeclared_key_is_a_loud_error_not_a_silent_deny(api, hr_admin, company):
    client = api(hr_admin)
    client.raise_request_exception = False
    resp = client.get(f"/api/v1/c/{company.slug}/typo")
    assert resp.status_code == 500  # ImproperlyConfigured surfaces as INTERNAL_ERROR
    assert resp.json()["code"] == "INTERNAL_ERROR"


def test_global_permission_is_technical_admin_only(api, tech_admin, hr_admin, recruiter):
    assert api(tech_admin).get("/api/v1/global-only").status_code == 200
    assert_problem(api(hr_admin).get("/api/v1/global-only"), 403, "FORBIDDEN")
    assert_problem(api(recruiter).get("/api/v1/global-only"), 403, "FORBIDDEN")


def test_global_view_requires_sign_in(anon_api):
    assert_problem(anon_api.get("/api/v1/global-only"), 401, "NOT_AUTHENTICATED")


# --- public views ---


def test_public_view_has_no_context_and_is_not_cached(anon_api):
    resp = anon_api.get("/api/v1/public/thing")
    assert resp.status_code == 200
    assert resp.json() == {"hasCtx": False, "user": True}
    assert resp["Cache-Control"] == "no-store"


def test_public_view_ignores_a_staff_token(api, hr_admin):
    resp = api(hr_admin).get("/api/v1/public/thing")
    assert resp.status_code == 200 and resp.json()["user"] is True


def test_public_view_is_rate_limited_per_ip(anon_api, monkeypatch):
    monkeypatch.setattr("core.views.PUBLIC_RATE_LIMIT", 3)
    codes = [
        anon_api.get("/api/v1/public/thing", REMOTE_ADDR="9.9.9.9").status_code for _ in range(5)
    ]
    assert codes == [200, 200, 200, 429, 429]
    resp = anon_api.get("/api/v1/public/thing", REMOTE_ADDR="9.9.9.9")
    assert_problem(resp, 429, "RATE_LIMITED")
    assert int(resp["Retry-After"]) >= 1
    assert (
        anon_api.get("/api/v1/public/thing", REMOTE_ADDR="8.8.8.8").status_code == 200
    )  # other IP


# --- registry ---


def test_technical_admin_has_every_declared_key(tech_admin, company, other_company):
    for target in (company, other_company):
        roles, perms = registry.resolve_permissions(tech_admin, target)
        assert roles == {"technical_admin"} and perms == registry.PERMISSION_KEYS


def test_member_of_nothing_has_nothing(make_user, company):
    assert registry.resolve_permissions(make_user(), company) == (frozenset(), frozenset())


def test_inactive_user_resolves_to_nothing(hr_admin, company):
    hr_admin.status = "inactive"
    assert registry.resolve_permissions(hr_admin, company) == (frozenset(), frozenset())


def test_every_granted_key_is_declared():
    for role, keys in registry.ROLE_BUNDLES.items():
        assert keys <= registry.PERMISSION_KEYS, role
    assert registry.PANEL_KEYS <= registry.PERMISSION_KEYS


def test_panel_only_keys_never_appear_in_a_role_bundle():
    panel_only = registry.PANEL_KEYS - registry.PANEL_ALSO_KEYS
    assert {"applications.read_panel", "interviews.decide", "salary.forward"} <= panel_only
    for role, keys in registry.ROLE_BUNDLES.items():
        assert not (keys & panel_only), role


def test_panel_also_keys_are_panel_keys_and_the_technical_admin_still_holds_all(
    tech_admin, company
):
    assert registry.PANEL_ALSO_KEYS <= registry.PANEL_KEYS
    roles, perms = registry.resolve_permissions(tech_admin, company)
    assert perms == registry.PERMISSION_KEYS


def test_known_roles_are_the_four_assignable_ones():
    assert ROLES == ("hr_admin", "recruiter", "hiring_manager", "panel_member")
    assert set(registry.ROLE_BUNDLES) == set(ROLES)


def test_describe_returns_the_label():
    assert registry.describe("masters.view")
    with pytest.raises(KeyError):
        registry.describe("nope.nope")


@pytest.fixture
def fake_app():
    """Register a throw-away app permissions module, then restore the real registry."""
    added = []

    def install(name, **attrs):
        module = types.ModuleType(f"apps.{name}.permissions")
        for key, value in attrs.items():
            setattr(module, key, value)
        sys.modules[f"apps.{name}.permissions"] = module
        added.append(name)

    yield install
    for name in added:
        sys.modules.pop(f"apps.{name}.permissions", None)
    registry.reload()


def _load_with(apps_list):
    with override_settings(HRMS_APPS=apps_list):
        registry._load()


def test_duplicate_key_is_refused(fake_app):
    fake_app("fakea", PERMISSIONS=[("masters.view", "dup")])
    with pytest.raises(ImproperlyConfigured, match="declared twice"):
        _load_with(["masters", "fakea"])


def test_unknown_role_in_grants_is_refused(fake_app):
    fake_app("fakeb", PERMISSIONS=[("fakeb.x", "x")], ROLE_GRANTS={"super_admin": {"fakeb.x"}})
    with pytest.raises(ImproperlyConfigured, match="unknown role"):
        _load_with(["fakeb"])


def test_grant_of_undeclared_key_is_refused(fake_app):
    fake_app("fakec", PERMISSIONS=[], ROLE_GRANTS={"hr_admin": {"ghost.key"}})
    with pytest.raises(ImproperlyConfigured, match="undeclared"):
        _load_with(["fakec"])


def test_panel_also_key_may_be_in_a_role_bundle_and_in_panel_grants(fake_app):
    fake_app(
        "fakee",
        PERMISSIONS=[("fakee.x", "x"), ("fakee.y", "y")],
        ROLE_GRANTS={"recruiter": {"fakee.x"}},
        PANEL_GRANTS={"fakee.x", "fakee.y"},
        PANEL_ALSO_GRANTS={"fakee.x"},
    )
    _load_with(["fakee"])


def test_panel_also_must_be_a_subset_of_panel_grants(fake_app):
    fake_app(
        "fakef",
        PERMISSIONS=[("fakef.x", "x")],
        ROLE_GRANTS={"recruiter": {"fakef.x"}},
        PANEL_ALSO_GRANTS={"fakef.x"},
    )
    with pytest.raises(ImproperlyConfigured, match="PANEL_ALSO_GRANTS"):
        _load_with(["fakef"])


def test_panel_only_key_inside_a_role_bundle_is_refused_even_if_another_key_is_also(fake_app):
    fake_app(
        "fakeg",
        PERMISSIONS=[("fakeg.x", "x"), ("fakeg.y", "y")],
        ROLE_GRANTS={"recruiter": {"fakeg.x", "fakeg.y"}},
        PANEL_GRANTS={"fakeg.x", "fakeg.y"},
        PANEL_ALSO_GRANTS={"fakeg.x"},
    )
    with pytest.raises(ImproperlyConfigured, match="Panel keys"):
        _load_with(["fakeg"])


def test_panel_key_inside_a_role_bundle_is_refused(fake_app):
    fake_app(
        "faked",
        PERMISSIONS=[("faked.x", "x")],
        ROLE_GRANTS={"recruiter": {"faked.x"}},
        PANEL_GRANTS={"faked.x"},
    )
    with pytest.raises(ImproperlyConfigured, match="Panel keys"):
        _load_with(["faked"])

"""Applications permissions match the matrix of CONTRACTS section 4.6."""

import pytest

from apps.applications import permissions
from core.permissions import registry

EXPECTED_ROLE_GRANTS = {
    "hr_admin": {
        "applications.compensation.view",
        "applications.contact.view",
        "applications.export",
        "applications.move",
        "applications.notes",
        "applications.print",
        "applications.read",
        "applications.reject",
        "applications.restore",
        "applications.tags",
        "applications.tags.manage",
    },
    "recruiter": {
        "applications.export",
        "applications.move",
        "applications.notes",
        "applications.print",
        "applications.read",
        "applications.reject",
        "applications.tags",
    },
    "hiring_manager": {
        "applications.export",
        "applications.notes",
        "applications.print",
        "applications.read",
        "applications.tags",
    },
}
EXPECTED_KEYS = {
    "applications.compensation.view",
    "applications.contact.view",
    "applications.export",
    "applications.move",
    "applications.notes",
    "applications.print",
    "applications.read",
    "applications.read_panel",
    "applications.reject",
    "applications.restore",
    "applications.tags",
    "applications.tags.manage",
}
EXPECTED_PANEL = {"applications.notes", "applications.print", "applications.read_panel"}
EXPECTED_PANEL_ALSO = {"applications.notes", "applications.print"}


def test_role_grants_are_exactly_the_matrix():
    got = {role: set(keys) for role, keys in permissions.ROLE_GRANTS.items() if keys}
    assert got == EXPECTED_ROLE_GRANTS


def test_declared_keys_and_panel_grants():
    assert {key for key, _ in permissions.PERMISSIONS} == EXPECTED_KEYS
    assert set(permissions.PANEL_GRANTS) == EXPECTED_PANEL
    assert set(permissions.PANEL_ALSO_GRANTS) == EXPECTED_PANEL_ALSO
    assert all(label.strip() for _, label in permissions.PERMISSIONS)


def test_registry_bundles_contain_the_grants_and_nothing_extra_from_this_app():
    for role, keys in EXPECTED_ROLE_GRANTS.items():
        assert keys <= registry.ROLE_BUNDLES[role]
    for role in registry.ROLES:
        mine = registry.ROLE_BUNDLES[role] & EXPECTED_KEYS
        assert mine == EXPECTED_ROLE_GRANTS.get(role, set()), role
    assert EXPECTED_PANEL <= registry.PANEL_KEYS
    assert EXPECTED_KEYS <= registry.PERMISSION_KEYS


@pytest.mark.django_db
def test_technical_admin_holds_every_key_and_the_role_bundle_matches(
    company, make_user, tech_admin, ctx_for
):
    assert EXPECTED_KEYS <= ctx_for(tech_admin, company).perms
    for role, keys in EXPECTED_ROLE_GRANTS.items():
        user = make_user(company=company, roles=[role])
        assert keys <= ctx_for(user, company).perms
    for role in registry.ROLES:
        user = make_user(company=company, roles=[role])
        assert not ((EXPECTED_PANEL - EXPECTED_PANEL_ALSO) & ctx_for(user, company).perms), role

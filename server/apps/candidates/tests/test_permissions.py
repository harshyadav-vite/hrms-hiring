"""The candidates app declares no permission keys: candidates are not users (CONTRACTS 4.6)."""

from apps.candidates import permissions


def test_candidates_declare_no_permissions():
    assert permissions.PERMISSIONS == []
    assert permissions.ROLE_GRANTS == {}
    assert permissions.PANEL_GRANTS == set()

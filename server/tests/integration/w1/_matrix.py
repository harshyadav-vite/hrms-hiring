"""The permission matrix of CONTRACTS section 4.6, restricted to the keys W1 owns.

The table is copied from the contract on purpose: the registry is checked *against* it
(``test_permission_matrix.py``), and the HTTP tests are driven by it.
"""

from __future__ import annotations

ROLES = ("hr_admin", "recruiter", "hiring_manager", "panel_member")

# key -> {role: held}; technical admin holds every key and is handled separately.
W1_MATRIX: dict[str, dict[str, bool]] = {
    "users.manage": dict.fromkeys(ROLES, False),
    "companies.manage": dict.fromkeys(ROLES, False),
    "senders.manage": dict.fromkeys(ROLES, False),
    "companies.create": dict.fromkeys(ROLES, False),
    "events.view": dict.fromkeys(ROLES, False),
    "system.health.view": dict.fromkeys(ROLES, False),
    "masters.view": {
        "hr_admin": True,
        "recruiter": True,
        "hiring_manager": True,
        "panel_member": True,
    },
    "masters.manage": {
        "hr_admin": True,
        "recruiter": False,
        "hiring_manager": False,
        "panel_member": False,
    },
}


def roles_holding(key: str) -> list[str]:
    return [role for role, held in W1_MATRIX[key].items() if held]


def roles_not_holding(key: str) -> list[str]:
    return [role for role, held in W1_MATRIX[key].items() if not held]

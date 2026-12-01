"""The default application form (CONTRACTS section 7, F13)."""

from __future__ import annotations

from typing import Any


def default_application_schema(declaration_text: str) -> dict[str, Any]:
    """Application form holding only the locked default block; `declaration_text` is the label of
    the declaration checkbox (AS-05)."""
    return {
        "schemaVersion": 1,
        "kind": "application",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sdefault",
                "title": "Your details",
                "items": [
                    {
                        "id": "qfullname",
                        "type": "short_text",
                        "label": "Full name",
                        "required": True,
                        "pii": "pii",
                        "system": "full_name",
                        "locked": True,
                        "validation": {"maxLength": 200},
                    },
                    {
                        "id": "qemail",
                        "type": "short_text",
                        "label": "Email address",
                        "help": "Verified by a one-time code",
                        "required": True,
                        "pii": "pii",
                        "system": "email",
                        "locked": True,
                        "validation": {"format": "email"},
                    },
                    {
                        "id": "qphone",
                        "type": "short_text",
                        "label": "Phone number",
                        "help": "10 digits for India, or start with + and the country code",
                        "required": True,
                        "pii": "pii",
                        "system": "phone",
                        "locked": True,
                    },
                    {
                        "id": "qresume",
                        "type": "file",
                        "label": "Resume",
                        "help": "PDF only, up to 5 MB",
                        "required": True,
                        "pii": "pii",
                        "system": "resume",
                        "locked": True,
                        "validation": {"accept": ["pdf"], "maxSizeMb": 5, "maxFiles": 1},
                    },
                    {
                        "id": "qdeclaration",
                        "type": "yes_no",
                        "label": declaration_text,
                        "required": True,
                        "pii": "none",
                        "system": "declaration",
                        "locked": True,
                        "validation": {"mustBeTrue": True},
                    },
                ],
            }
        ],
    }

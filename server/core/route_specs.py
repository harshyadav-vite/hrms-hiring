"""Route specs for the core views: file views (documents) and the generic import endpoints.

The import routes are declared from ``core.importer.all_specs()``: every company or global import
entity gets its own specs (so a new entity is swept with its own permission key automatically). The
document routes cover the company logo, the only owner with a file provider on main; a later owner
adds its own access rule in its own app (see server/tests/integration/route_spec.py).
"""

from __future__ import annotations

import hashlib

from core import importer
from core.models import Document, DocumentBlob
from tests.integration.route_spec import RouteSpec

LOGO_DATA = b"\x89PNG\r\n\x1a\n-u18-company-logo"


def company_logo(company) -> dict:
    """The company's logo document (find or create), as the file routes name it."""
    sha = hashlib.sha256(LOGO_DATA).hexdigest()
    DocumentBlob.objects.get_or_create(
        sha256=sha, defaults={"data": LOGO_DATA, "size_bytes": len(LOGO_DATA)}
    )
    document, _ = Document.objects.get_or_create(
        company=company,
        owner_type="company.logo",
        defaults={
            "owner_id": company.pk,
            "kind": "logo",
            "original_filename": "logo.png",
            "content_type": "image/png",
            "size_bytes": len(LOGO_DATA),
            "sha256_id": sha,
        },
    )
    return {"id": str(document.pk)}


_IMPORT_ACTIONS = (
    ("schema", "GET"),
    ("template", "GET"),
    ("parse", "POST"),
    ("validate", "POST"),
    ("commit", "POST"),
)


def _import_specs() -> list[RouteSpec]:
    specs: list[RouteSpec] = []
    for entity_spec in importer.all_specs():
        entity = entity_spec.entity

        def entity_kwargs(_company, value=entity) -> dict:
            return {"entity": value}

        if entity_spec.scope == "company":
            prefix, access, permission = "core:import", "permission", entity_spec.permission
        else:
            prefix, access, permission = "core:global-import", "technical_admin", None
        for action, method in _IMPORT_ACTIONS:
            specs.append(
                RouteSpec(
                    f"{prefix}-{action}",
                    (method,),
                    access=access,
                    permission=permission,
                    url_kwargs=entity_kwargs,
                    note=f"import entity {entity}",
                )
            )
    return specs


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "core:document-view", ("GET",), access="member", url_kwargs=company_logo, object_scoped=True
    ),
    RouteSpec(
        "core:document-download",
        ("GET",),
        access="permission",
        permission="companies.manage",
        url_kwargs=company_logo,
        object_scoped=True,
    ),
    RouteSpec(
        "core:document-printed",
        ("POST",),
        access="permission",
        permission="companies.manage",
        url_kwargs=company_logo,
        object_scoped=True,
    ),
    *_import_specs(),
]

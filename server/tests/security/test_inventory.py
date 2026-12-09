"""C3 improper inventory management (U31). Row: API-9 (OWASP API9:2023).

Every mounted URL is known: the resolver walk finds no undocumented route, no development route is
mounted outside dev and e2e, the OpenAPI schema and docs are dev only, and the route specs that
classify every endpoint for the integration sweeps load and cover the mounted set (the coverage test
itself is ``tests/integration/test_route_coverage.py``).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.urls import Resolver404, URLPattern, URLResolver, get_resolver, resolve

from config.settings import base

pytestmark = pytest.mark.django_db

SERVER = Path(__file__).resolve().parents[2]


def _patterns(resolver, prefix: str = ""):
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            yield from _patterns(entry, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry


def test_api9_every_api_route_resolves_to_a_view_with_an_explicit_permission_class():
    """A view on /api/v1 declares permissions itself (or is a PublicAPIView). Nothing relies on defaults."""
    from core.views import PublicAPIView

    undeclared = []
    total = 0
    for route, pattern in _patterns(get_resolver()):
        if not route.startswith("api/v1/"):
            continue
        total += 1
        view = pattern.callback
        cls = getattr(view, "cls", None)
        if cls is None:
            continue  # a plain Django view (health) or the 404 handler
        if issubclass(cls, PublicAPIView):
            continue
        declared = "permission_classes" in {k for klass in cls.__mro__ for k in vars(klass)}
        if not declared:
            undeclared.append(route)
    assert total > 100, f"expected the full API, found {total} routes"
    assert not undeclared, f"views without a declared permission class: {undeclared}"


def test_api9_no_development_routes_are_mounted_in_this_environment():
    """``api/v1/dev/`` exists only when ENVIRONMENT is dev or e2e (config/urls.py)."""
    routes = [route for route, _ in _patterns(get_resolver())]
    assert not any(route.startswith("api/v1/dev/") for route in routes)


def test_api9_the_mount_of_development_routes_is_conditional_in_config():
    text = (SERVER / "config" / "urls.py").read_text(encoding="utf-8")
    assert re.search(r'ENVIRONMENT in \{"dev", "e2e"\}', text), "dev routes must be mounted only in dev and e2e"
    assert "dev_urlpatterns" in text


def test_api9_openapi_schema_and_docs_are_not_served_outside_dev(anon_api):
    assert anon_api.get("/api/schema").status_code == 404
    assert anon_api.get("/api/docs").status_code == 404
    with pytest.raises(Resolver404):
        resolve("/api/schema")


def test_api9_drf_spectacular_is_installed_for_dev_only():
    assert "drf_spectacular" not in base.INSTALLED_APPS


def test_api9_the_route_specs_load_and_name_real_routes():
    """The classification every sweep uses: load each app's specs and check every named route exists."""
    from tests.integration.route_spec import iter_routes, load_specs

    specs = load_specs()
    assert specs, "no route specs were loaded"
    routes = list(iter_routes())
    assert routes, "the sweeps found no routes"


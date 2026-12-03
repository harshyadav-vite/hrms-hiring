"""Route coverage (U18): every mounted /api/v1/ route and method has a RouteSpec, and specs are sound.

A new endpoint that no ``route_specs.py`` covers fails ``test_every_mounted_route_has_a_spec`` with the
file to add it to. The unit tests below prove that failure message without mounting anything.
"""

from __future__ import annotations

import pytest
from rest_framework.views import APIView

from core import importer
from tests.integration.route_spec import (
    Route,
    RouteSpec,
    coverage,
    kwargs_for,
    sweep_cases,
)


def _view(module: str) -> type:
    return type("FakeView", (APIView,), {"__module__": module, "get": lambda self, request: None})


def test_every_mounted_route_has_a_spec():
    problems = coverage().problems
    assert problems == [], "\n".join(problems)


def test_the_specs_are_loaded_from_the_apps_and_core():
    modules = {case.module for case in sweep_cases()}
    assert {"core.route_specs", "apps.masters.route_specs", "apps.accounts.route_specs"} <= modules


def test_an_unclassified_route_fails_and_names_the_file_to_edit():
    route = Route(
        "api/v1/c/<slug:company>/newunit/<uuid:id>", _view("apps.newunit.views"), "newunit:detail"
    )
    problems = coverage(routes=[route], loaded=[]).problems
    assert len(problems) == 1
    message = problems[0]
    assert "no RouteSpec" in message
    assert "apps/newunit/route_specs.py" in message
    assert "newunit:detail" in message


def test_a_spec_that_names_no_mounted_route_is_stale():
    loaded = [("apps.gone.route_specs", RouteSpec("gone:list", ("GET",), access="member"))]
    problems = coverage(routes=[], loaded=loaded).problems
    assert any("stale" in p and "gone:list" in p for p in problems)


def test_an_id_route_must_be_object_scoped_and_given_a_factory():
    route = Route(
        "api/v1/c/<slug:company>/newunit/<uuid:id>", _view("apps.newunit.views"), "newunit:detail"
    )
    spec = RouteSpec("newunit:detail", ("GET",), access="member")
    problems = coverage(routes=[route], loaded=[("apps.newunit.route_specs", spec)]).problems
    assert any("object_scoped=True" in p for p in problems)
    assert any("needs url_kwargs" in p for p in problems)


def test_the_method_must_be_served_by_the_route():
    route = Route("api/v1/c/<slug:company>/newunit", _view("apps.newunit.views"), "newunit:list")
    spec = RouteSpec("newunit:list", ("DELETE",), access="member")
    problems = coverage(routes=[route], loaded=[("apps.newunit.route_specs", spec)]).problems
    assert any("does not serve" in p for p in problems)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"access": "bogus"}, "access must be one of"),
        ({"access": "permission"}, "permission is required exactly"),
        ({"access": "member", "permission": "x.y"}, "permission is required exactly"),
        ({"access": "member", "methods": ("FETCH",)}, "methods must be HTTP verbs"),
    ],
)
def test_invalid_specs_are_refused_when_declared(kwargs, message):
    args = {"name": "x:y", "methods": ("GET",), **kwargs}
    with pytest.raises(ValueError, match=message):
        RouteSpec(**args)


def test_every_company_import_entity_is_swept_with_its_own_permission():
    """A new import entity gets its specs from ImportSpec.permission (core/route_specs.py), so the
    matrix checks it with the key the app declared."""
    commit_cases = [c for c in sweep_cases() if c.route.name == "core:import-commit"]
    for spec in importer.all_specs():
        if spec.scope != "company":
            continue
        matches = [
            c
            for c in commit_cases
            if kwargs_for(c.spec, None).get("entity") == spec.entity
            and c.spec.permission == spec.permission
        ]
        assert matches, f"company import {spec.entity!r} ({spec.permission}) has no swept case"


def test_global_object_needs_a_reason_and_object_scoping():
    route = Route(
        "api/v1/c/<slug:company>/newunit/<uuid:id>", _view("apps.newunit.views"), "newunit:detail"
    )

    def problems_for(**kw):
        spec = RouteSpec("newunit:detail", ("GET",), access="member", url_kwargs=lambda c: {}, **kw)
        return coverage(routes=[route], loaded=[("apps.newunit.route_specs", spec)]).problems

    assert problems_for(object_scoped=True, global_object="K01: applies to every company") == []
    assert any("without a reason" in p for p in problems_for(object_scoped=True, global_object=" "))
    assert any("not object_scoped" in p for p in problems_for(global_object="why"))

"""Route specs: how the integration sweeps classify every mounted endpoint (U18).

Each app that owns views declares its routes in ``apps/<app>/route_specs.py``::

    from core.route_spec import RouteSpec

    ROUTE_SPECS = [
        RouteSpec("jobs:job-list", ("GET",), access="permission", permission="jobs.view"),
        RouteSpec("jobs:job-detail", ("PATCH",), access="permission", permission="jobs.create",
                  url_kwargs=job_kwargs, object_scoped=True),
    ]

``core/route_specs.py`` declares the core views (file views, generic imports). The sweeps load every
module listed here and FAIL for any mounted ``/api/v1/`` route and method that no spec covers, naming
the file to add it to. A spec that names a route which is not mounted fails too (stale spec).

Access types (what the sweeps assert):

* ``signed_out``      reachable without a token (sign-in, refresh, logout, reset). Not swept for 401.
* ``public``          reachable without a token by design (public logo). Must not answer 401.
* ``signed_in``       any signed-in user, company or not (me, notifications, password change).
* ``member``          any member of the company, every role (and the technical admin).
* ``permission``      the permission key ``permission``; roles that hold it (CONTRACTS 4.6, read from
                      the live registry) are allowed, the rest refused; the technical admin is always
                      allowed.
* ``technical_admin`` the technical admin only.

``url_kwargs(company)`` returns the path parameters other than the company slug. It runs in the
right company (the company of the caller, and the other company for the BOLA sweep is never used to
build ids); it creates or finds real rows, so nothing is hard-coded. ``object_scoped=True`` marks a
route whose ``<uuid:id>`` names one row, so the BOLA sweep runs on it. ``body`` is a probe body for
write methods in that BOLA sweep, for endpoints that validate before they look a row up.

``global_object="<reason>"`` (one-off, U19) marks an ``object_scoped`` route whose row is meant to be
visible from every company (for example K01: blacklist entries apply across all companies; only the
URL is per company, for the permission). It is exempt from exactly one case: "company A's object
is invisible under company B". Every other case still runs, plus one that proves the exemption is
not a hole: the key holder of company B reaches the row (no 404 masking) and a user of company B
without the key gets 403. A ``global_object`` without a reason, or on a route that is not
``object_scoped``, fails the coverage test. The route must still scope what it *returns* to the URL
company (test that in the app).
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.urls import get_resolver
from django.urls.resolvers import URLPattern, URLResolver

HTTP_METHODS = ("get", "post", "put", "patch", "delete")
PLACEHOLDER = re.compile(r"<(?:(?P<conv>\w+):)?(?P<name>\w+)>")
ACCESS_TYPES = frozenset(
    {"signed_out", "public", "signed_in", "member", "permission", "technical_admin"}
)
UrlKwargs = Callable[[Any], dict]


@dataclass(frozen=True)
class RouteSpec:
    name: str  # the URL name, e.g. "masters:departments-detail"; unique per route
    methods: tuple[str, ...]
    access: str
    permission: str | None = None
    url_kwargs: UrlKwargs | None = None
    object_scoped: bool = False
    global_object: str | None = None  # the reason the row is visible from every company
    body: dict | None = None
    note: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        if self.access not in ACCESS_TYPES:
            raise ValueError(
                f"RouteSpec {self.name!r}: access must be one of {sorted(ACCESS_TYPES)}"
            )
        if (self.access == "permission") != (self.permission is not None):
            raise ValueError(
                f"RouteSpec {self.name!r}: permission is required exactly for access='permission'"
            )
        methods = tuple(m.upper() for m in self.methods)
        if not methods or any(m.lower() not in HTTP_METHODS for m in methods):
            raise ValueError(
                f"RouteSpec {self.name!r}: methods must be HTTP verbs, got {self.methods!r}"
            )
        object.__setattr__(self, "methods", methods)


@dataclass(frozen=True)
class Route:
    pattern: str  # e.g. "api/v1/c/<slug:company>/masters/departments/<uuid:id>"
    view: type
    name: str

    @property
    def methods(self) -> list[str]:
        return [m.upper() for m in HTTP_METHODS if hasattr(self.view, m)]

    @property
    def params(self) -> list[str]:
        return [m.group("name") for m in PLACEHOLDER.finditer(self.pattern)]

    @property
    def is_company(self) -> bool:
        return self.pattern.startswith("api/v1/c/<slug:company>/")

    @property
    def view_module(self) -> str:
        return getattr(self.view, "__module__", "")

    def url(self, **values) -> str:
        def fill(match: re.Match) -> str:
            name = match.group("name")
            if name not in values:
                raise KeyError(
                    f"no value for <{name}> in {self.pattern}: the RouteSpec's url_kwargs must return it"
                )
            return str(values[name])

        return "/" + PLACEHOLDER.sub(fill, self.pattern)


def iter_routes() -> list[Route]:
    """Every URL pattern that resolves to a class-based view, with its full pattern."""
    found: list[Route] = []

    def walk(patterns, prefix: str) -> None:
        for entry in patterns:
            if isinstance(entry, URLResolver):
                walk(entry.url_patterns, prefix + str(entry.pattern))
            elif isinstance(entry, URLPattern):
                view = getattr(entry.callback, "view_class", None)
                if view is not None:
                    found.append(Route(prefix + str(entry.pattern), view, entry.name or ""))

    walk(get_resolver().url_patterns, "")
    return found


def api_routes() -> list[Route]:
    return [r for r in iter_routes() if r.pattern.startswith("api/v1/")]


# --- discovery -----------------------------------------------------------------------------------


def spec_modules() -> list[str]:
    return ["core.route_specs", *[f"apps.{name}.route_specs" for name in settings.HRMS_APPS]]


def load_specs() -> list[tuple[str, RouteSpec]]:
    """(module, spec) for every ``ROUTE_SPECS`` list in the modules above. A module that does not
    exist yet contributes nothing; a module that exists but is broken fails loudly."""
    loaded: list[tuple[str, RouteSpec]] = []
    for module_name in spec_modules():
        if importlib.util.find_spec(module_name) is None:
            continue
        module = importlib.import_module(module_name)
        for spec in getattr(module, "ROUTE_SPECS", []):
            if not isinstance(spec, RouteSpec):
                raise TypeError(f"{module_name}.ROUTE_SPECS holds {spec!r}, not a RouteSpec")
            loaded.append((module_name, spec))
    return loaded


def owner_file(route: Route) -> str:
    """The route_specs.py that owns a view, from the view's module (apps.jobs.views -> apps/jobs/...)."""
    parts = route.view_module.split(".")
    if parts[0] == "apps" and len(parts) > 1:
        return f"apps/{parts[1]}/route_specs.py"
    return f"{parts[0]}/route_specs.py"


def missing_message(route: Route, method: str) -> str:
    return (
        f"{method} /{route.pattern} (name {route.name!r}, view {route.view_module}) has no RouteSpec. "
        f"Add RouteSpec({route.name!r}, ({method!r},), access=..., permission=..., url_kwargs=...) "
        f"to ROUTE_SPECS in {owner_file(route)} (create the file if it is missing). "
        "Access types and rules: server/tests/integration/route_spec.py."
    )


# --- coverage -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    route: Route
    method: str
    spec: RouteSpec
    module: str
    index: int

    @property
    def id(self) -> str:
        tag = self.spec.permission or self.spec.access
        return f"{self.method} /{self.route.pattern} [{tag}] #{self.index}"


@dataclass(frozen=True)
class Coverage:
    cases: list[Case]
    problems: list[str]


def coverage(
    routes: list[Route] | None = None, loaded: list[tuple[str, RouteSpec]] | None = None
) -> Coverage:
    routes = api_routes() if routes is None else routes
    loaded = load_specs() if loaded is None else loaded
    problems: list[str] = []

    by_name: dict[str, list[Route]] = {}
    for route in routes:
        by_name.setdefault(route.name, []).append(route)
    for name, group in by_name.items():
        if not name:
            problems.append(f"unnamed route {group[0].pattern}: give it a name= in its urls.py")
        elif len(group) > 1:
            problems.append(
                f"route name {name!r} is shared by {[r.pattern for r in group]}: names must be unique"
            )

    cases: list[Case] = []
    covered: set[tuple[str, str]] = set()
    for index, (module, spec) in enumerate(loaded):
        matches = by_name.get(spec.name, [])
        if not matches:
            problems.append(
                f"{module}: RouteSpec names {spec.name!r}, but no mounted route has that name (stale)"
            )
            continue
        route = matches[0]
        for method in spec.methods:
            if method not in route.methods:
                problems.append(
                    f"{module}: RouteSpec {spec.name!r} lists {method}, which {route.pattern} does not serve"
                )
                continue
            covered.add((route.name, method))
            cases.append(Case(route, method, spec, module, index))
            if spec.url_kwargs is None and set(route.params) - {"company"}:
                problems.append(
                    f"{module}: RouteSpec {spec.name!r} needs url_kwargs for {route.params}"
                )
            if spec.global_object is not None and not spec.global_object.strip():
                problems.append(
                    f"{module}: RouteSpec {spec.name!r} sets global_object without a reason"
                    " (say why every company may see this row)"
                )
            if spec.global_object is not None and not spec.object_scoped:
                problems.append(
                    f"{module}: RouteSpec {spec.name!r} sets global_object but is not object_scoped"
                )
            if ("id" in route.params) != spec.object_scoped:
                problems.append(
                    f"{module}: RouteSpec {spec.name!r} must set object_scoped="
                    f"{'True' if 'id' in route.params else 'False'} (the route {'names' if 'id' in route.params else 'has no'} one row by id)"
                )

    for route in routes:
        for method in route.methods:
            if (route.name, method) not in covered:
                problems.append(missing_message(route, method))
    return Coverage(cases=cases, problems=problems)


def sweep_cases() -> list[Case]:
    """The cases every sweep runs over (problems are reported by test_route_coverage)."""
    return coverage().cases


def kwargs_for(spec: RouteSpec, company) -> dict:
    return {} if spec.url_kwargs is None else dict(spec.url_kwargs(company))


def url_for(case: Case, company, slug: str | None = None, kwargs: dict | None = None) -> str:
    """The URL of a case: ``slug`` (default company.slug) and the spec's kwargs for ``company``."""
    values = dict(kwargs if kwargs is not None else kwargs_for(case.spec, company))
    if case.route.is_company:
        values["company"] = slug if slug is not None else company.slug
    return case.route.url(**values)

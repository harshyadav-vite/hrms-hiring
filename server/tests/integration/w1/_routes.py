"""Route introspection for the W1 sweep (U18).

Every endpoint is discovered from Django's URL resolver, never hand-listed, so a route added by a
later unit is swept automatically. Helpers here are plain functions (the module name does not start
with ``test_`` so pytest does not collect it).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from django.urls import get_resolver
from django.urls.resolvers import URLPattern, URLResolver

HTTP_METHODS = ("get", "post", "put", "patch", "delete")
PLACEHOLDER = re.compile(r"<(?:(?P<conv>\w+):)?(?P<name>\w+)>")

# Auth endpoints that are reachable without a token by design (CONTRACTS 8.1).
SIGNED_OUT_PATHS = frozenset(
    {
        "api/v1/auth/login",
        "api/v1/auth/refresh",
        "api/v1/auth/logout",
        "api/v1/auth/password/forgot",
        "api/v1/auth/password/reset",
    }
)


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
    def is_public(self) -> bool:
        return self.pattern.startswith("api/v1/public/")

    @property
    def is_global(self) -> bool:
        return (
            self.pattern.startswith("api/v1/")
            and not self.is_company
            and not self.is_public
            and not self.pattern.startswith("api/v1/dev/")
        )

    def url(self, **values) -> str:
        """Fill the placeholders. ``company`` is the slug; other names come from ``values``."""

        def fill(match: re.Match) -> str:
            name = match.group("name")
            if name not in values:
                raise KeyError(f"no value for <{name}> in {self.pattern}")
            return str(values[name])

        return "/" + PLACEHOLDER.sub(fill, self.pattern)


def iter_routes() -> list[Route]:
    """All routes that resolve to a class-based view, with their full pattern."""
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


def company_routes() -> list[Route]:
    return [r for r in iter_routes() if r.is_company]


def global_routes() -> list[Route]:
    return [r for r in iter_routes() if r.is_global]


def is_signed_out(route: Route) -> bool:
    return route.pattern in SIGNED_OUT_PATHS


def new_uuid() -> str:
    return str(uuid.uuid4())

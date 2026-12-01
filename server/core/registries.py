"""Registries filled from ``apps/<x>/registrations.py`` (CONTRACTS section 4.23).

Core defines the registries; apps register providers in their ``ready()``. A registry never
imports an app. ``clear`` exists for tests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class _Registry:
    def __init__(self) -> None:
        self._items: dict[str, Any] = {}

    def register(self, name: str, fn: Callable) -> None:
        self._items[name] = fn

    def get(self, name: str):
        return self._items.get(name)

    def names(self) -> list[str]:
        return list(self._items)

    def items(self):
        return list(self._items.items())

    def clear(self) -> None:
        self._items.clear()


class DocumentAccessRegistry(_Registry):
    """``register(owner_type_prefix, fn(ctx, document, action) -> bool)``.

    The provider with the longest matching prefix decides; with no provider access is denied.
    """

    ACTIONS = ("view", "download", "print")

    def check(self, owner_type: str, ctx: Any, document: Any, action: str) -> bool:
        best = None
        for prefix in self._items:
            if owner_type.startswith(prefix) and (best is None or len(prefix) > len(best)):
                best = prefix
        if best is None:
            return False
        return bool(self._items[best](ctx, document, action))


class StatusSectionRegistry(_Registry):
    """``register(section_id, order, fn(application) -> dict | None)``."""

    def register(self, name: str, fn: Callable, order: int = 100) -> None:  # type: ignore[override]
        self._items[name] = (order, fn)

    def ordered(self) -> list[tuple[str, Callable]]:
        return [(n, fn) for n, (_, fn) in sorted(self._items.items(), key=lambda kv: kv[1][0])]


class Notifier:
    """core -> notifications bridge: core may not import ``apps.notifications`` (ADR-U01-02), so the
    notifications app registers its ``notify`` function here."""

    def __init__(self) -> None:
        self._fn: Callable | None = None

    def register(self, fn: Callable) -> None:
        self._fn = fn

    def clear(self) -> None:
        self._fn = None

    def notify(self, **kwargs) -> int:
        return self._fn(**kwargs) if self._fn else 0


@dataclass(frozen=True)
class FileRules:
    allowed: frozenset[str]  # FileKind names: pdf, jpg, png, docx, xlsx
    max_bytes: int


class FileRulesRegistry(_Registry):
    """``register(owner_type_prefix, FileRules(...))``: what a file attached to that owner may be.

    ``storage.attach`` applies the *target* owner type's rules, so an upload accepted under a looser
    owner type cannot be attached to a stricter one. The longest matching prefix wins; none = no
    extra rule (the upload-time checks stand).
    """

    def rules_for(self, owner_type: str) -> FileRules | None:
        best = None
        for prefix in self._items:
            if owner_type.startswith(prefix) and (best is None or len(prefix) > len(best)):
                best = prefix
        return self._items[best] if best is not None else None


document_access = DocumentAccessRegistry()
file_rules = FileRulesRegistry()
job_readiness = _Registry()  # name -> fn(job) -> list[str]
job_clone_hooks = _Registry()  # name -> fn(*, source_job, new_job, ctx)
status_sections = StatusSectionRegistry()
applicant_summary_fields = _Registry()  # name -> fn(application, ctx) -> dict
history_subjects = _Registry()  # subject_type -> fn(ctx, subject_id) -> bool
notifier = Notifier()

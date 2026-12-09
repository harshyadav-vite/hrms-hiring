"""C2 software and data integrity (U31). Rows: WEB21-A08, WEB25-A08.

Uploads are judged by their content, not their name; the event log is append-only at the database
(UPDATE, DELETE and TRUNCATE raise); Celery tasks take ids and re-read the row; containers run as a
non-root user. Replays and body-hash conflicts are in the W1 idempotency suite.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.db import DatabaseError, connection, transaction

from core import storage
from core.events import record_event
from core.models import Event

pytestmark = pytest.mark.django_db

SERVER = Path(__file__).resolve().parents[2]
REPO = SERVER.parent
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
EXE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64


def test_a08_upload_content_is_sniffed_not_the_name():
    """The endpoint-level proof (a renamed .exe posted as cv.pdf is refused) is the W3 test
    tests/integration/w3/test_c1_apply_flow.py::test_resume_is_checked_by_content_not_by_its_name."""
    assert storage.sniff(PDF) == "pdf"
    assert storage.sniff(EXE) is None, "a renamed executable is not an accepted file type"


def _append_one_event() -> int:
    record_event(event_type="security.integrity_probe", source="system", payload={"probe": 1})
    return Event.objects.order_by("-id").values_list("id", flat=True).first()


def test_a08_event_log_refuses_update_at_the_database():
    event_id = _append_one_event()
    with pytest.raises(DatabaseError), transaction.atomic():
        Event.objects.filter(pk=event_id).update(event_type="tampered")
    assert Event.objects.get(pk=event_id).event_type == "security.integrity_probe"


def test_a08_event_log_refuses_delete_at_the_database():
    event_id = _append_one_event()
    with pytest.raises(DatabaseError), transaction.atomic():
        Event.objects.filter(pk=event_id).delete()
    assert Event.objects.filter(pk=event_id).exists()


def test_a08_event_log_refuses_truncate_at_the_database():
    _append_one_event()
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("TRUNCATE core_event")
    assert Event.objects.exists()


TASK_DECORATORS = {"hrms_task", "shared_task", "task"}
PRIMITIVE_ANNOTATIONS = {"str", "int", "UUID", "uuid.UUID", "bool", "float", "None"}


def _decorator_name(node) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Attribute):
        return target.attr
    if isinstance(target, ast.Name):
        return target.id
    return ""


def _task_functions():
    for path in list(SERVER.joinpath("apps").rglob("*.py")) + list(SERVER.joinpath("core").rglob("*.py")):
        if {"tests", "migrations"} & set(path.parts) or path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                _decorator_name(d) in TASK_DECORATORS for d in node.decorator_list
            ):
                yield path.relative_to(SERVER).as_posix(), node


def test_a08_celery_tasks_take_ids_only():
    """A queued task carries an id and re-reads the row; no model, dict or list crosses the broker."""
    offenders = []
    seen = 0
    for rel, fn in _task_functions():
        seen += 1
        for arg in fn.args.args:
            if arg.arg in {"self", "cls"}:
                continue
            ann = ast.unparse(arg.annotation) if arg.annotation is not None else ""
            name_ok = arg.arg.endswith(("id", "ids", "_id", "_ids", "key", "name", "kind", "purpose"))
            if ann in PRIMITIVE_ANNOTATIONS or name_ok or ann == "":
                if ann == "" and not name_ok:
                    offenders.append(f"{rel}:{fn.name}({arg.arg}) has no annotation")
                continue
            if ann.startswith(("list", "dict", "set", "tuple", "Q")) or "Model" in ann or ann[:1].isupper():
                offenders.append(f"{rel}:{fn.name}({arg.arg}: {ann})")
    assert seen >= 10, f"expected the task modules to be scanned, found {seen}"
    assert not offenders, "\n".join(offenders)


def test_a08_server_image_runs_as_non_root():
    text = (REPO / "docker" / "Dockerfile.server").read_text(encoding="utf-8")
    runtime = text.split("AS runtime", 1)[1]
    assert "\nUSER app" in runtime or "USER app" in runtime


@pytest.mark.xfail(
    strict=True,
    reason="BUG-U31-01: docker/Dockerfile.client has no USER line; the nginx image runs its master process as root",
)
def test_a08_client_image_runs_as_non_root():
    text = (REPO / "docker" / "Dockerfile.client").read_text(encoding="utf-8")
    assert any(line.strip().startswith("USER ") for line in text.splitlines())

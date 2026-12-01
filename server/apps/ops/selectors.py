"""Read-only probes behind the System health screen (B05) and the admin lists.

``health_snapshot()`` never raises: every probe is isolated, so a dead Redis or a missing backup
folder shows up as a status on the screen and the page still loads (A03: the app must keep working
with Redis down). Each probe is a separate function so tests can replace one.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from collections.abc import Callable
from pathlib import Path

import structlog
from django.conf import settings
from django.db import connection
from django.db.models import Count, Sum
from django.utils import timezone

from apps.ops.services.run_backup import BACKUP_GLOB
from core.event_partitions import month_start
from core.health import check_libreoffice
from core.logging import redact
from core.models import DocumentBlob, FailedJob, JobRun, OutboundMessage

log = structlog.get_logger("hrms.ops")

QUEUES = ("default", "heavy", "beat")
HEARTBEAT_JOB = "core.requeue_stale_messages"  # runs every 10 minutes: the beat's pulse
HEARTBEAT_LATE_AFTER = dt.timedelta(minutes=30)
BACKUP_STALE_AFTER = dt.timedelta(hours=26)
RETRY_PENDING_FOR = dt.timedelta(minutes=15)
BACKUP_JOBS = ("ops.nightly_backup", "ops.manual_backup")
# JobRun.counts of an export job holds an encrypted copy of the search text and internal ids.
HIDDEN_COUNT_KEYS = frozenset({"secret", "query", "view", "company_id", "columns"})


def iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


def _safe(probe: Callable[[], dict], name: str) -> dict:
    try:
        return probe()
    except Exception:  # noqa: BLE001 - one broken probe must not blank the whole screen
        log.warning("ops.health.probe_failed", probe=name, exc_info=True)
        return {"status": "error"}


# --- probes ---


def probe_database() -> dict:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        size = cursor.fetchone()[0]
        cursor.execute(
            "SELECT relname, pg_total_relation_size(relid) AS bytes, n_live_tup "
            "FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 10"
        )
        tables = [{"name": r[0], "bytes": int(r[1]), "rows": int(r[2])} for r in cursor.fetchall()]
    blobs = DocumentBlob.objects.aggregate(total=Sum("size_bytes"), count=Count("sha256"))
    return {
        "status": "ok",
        "size_bytes": int(size),
        "top_tables": tables,
        "documents": {"count": blobs["count"] or 0, "total_bytes": int(blobs["total"] or 0)},
    }


def probe_event_partitions(today: dt.date | None = None) -> dict:
    today = today or dt.datetime.now(dt.UTC).date()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "JOIN pg_class p ON p.oid = i.inhparent WHERE p.relname = 'core_event' "
            "ORDER BY c.relname"
        )
        names = [r[0] for r in cursor.fetchall()]
    wanted = [f"core_event_{month_start(today, n):%Y_%m}" for n in range(0, 4)]
    missing = [n for n in wanted if n not in names]
    return {
        "status": "ok" if not missing else "missing",
        "partitions": [n for n in names if not n.endswith("default")],
        "missing": missing,
    }


def probe_redis() -> dict:
    """Redis is only the Celery broker (A03). Down = status "unreachable", never an error page."""
    import redis

    try:
        client = redis.Redis.from_url(
            settings.CELERY_BROKER_URL, socket_connect_timeout=1, socket_timeout=1
        )
        client.ping()
        prefix = f"{settings.CELERY_KEY_PREFIX}:"
        depth = {queue: int(client.llen(f"{prefix}{queue}")) for queue in QUEUES}
    except Exception:  # noqa: BLE001
        return {"status": "unreachable", "queues": {}}
    return {"status": "ok", "queues": depth}


def probe_workers(redis_status: str) -> dict:
    if redis_status != "ok":
        return {"status": "unknown", "count": 0, "nodes": []}
    from config.celery import app

    replies = app.control.inspect(timeout=2).ping() or {}
    nodes = sorted(replies)
    return {"status": "ok" if nodes else "none", "count": len(nodes), "nodes": nodes}


def probe_beat(now: dt.datetime | None = None) -> dict:
    now = now or timezone.now()
    run = JobRun.objects.filter(name=HEARTBEAT_JOB).order_by("-started_at").first()
    if run is None:
        return {"status": "none", "last_run_at": None, "age_seconds": None}
    age = now - run.started_at
    return {
        "status": "ok" if age <= HEARTBEAT_LATE_AFTER else "late",
        "last_run_at": iso(run.started_at),
        "age_seconds": int(age.total_seconds()),
    }


def probe_messages(now: dt.datetime | None = None) -> dict:
    since = (now or timezone.now()) - dt.timedelta(hours=24)
    rows = (
        OutboundMessage.objects.filter(queued_at__gte=since).values("state").annotate(n=Count("id"))
    )
    by_state = {r["state"]: r["n"] for r in rows}
    return {
        "status": "ok",
        "queued": by_state.get("queued", 0) + by_state.get("sending", 0),
        "failed": by_state.get("failed", 0),
        "sent": by_state.get("sent", 0),
        "window_hours": 24,
    }


def job_run_payload(run: JobRun) -> dict:
    finished = run.finished_at
    visible = {k: v for k, v in (run.counts or {}).items() if k not in HIDDEN_COUNT_KEYS}
    return {
        "id": str(run.id),
        "name": run.name,
        "state": run.state,
        "started_at": iso(run.started_at),
        "finished_at": iso(finished),
        "duration_seconds": (
            round((finished - run.started_at).total_seconds(), 1) if finished else None
        ),
        "counts": redact(visible),
        "error": run.error,
    }


def failed_job_status(job: FailedJob, now: dt.datetime | None = None) -> str:
    now = now or timezone.now()
    if job.resolved_at:
        return "resolved"
    if job.retried_at and now - job.retried_at < RETRY_PENDING_FOR:
        return "retry_pending"
    return "retried" if job.retried_at else "open"


def failed_job_payload(job: FailedJob) -> dict:
    return {
        "id": str(job.id),
        "task_name": job.task_name,
        "task_id": job.task_id,
        "args": redact(job.args or {}),
        "error": job.error,
        "failed_at": iso(job.failed_at),
        "retried_at": iso(job.retried_at),
        "resolved_at": iso(job.resolved_at),
        "status": failed_job_status(job),
    }


def probe_jobs() -> dict:
    runs = list(JobRun.objects.order_by("-started_at")[:20])
    open_qs = FailedJob.objects.filter(resolved_at__isnull=True)
    return {
        "status": "ok",
        "recent_runs": [job_run_payload(r) for r in runs],
        "open_failed_jobs": open_qs.count(),
        "failed_jobs": [failed_job_payload(j) for j in open_qs.order_by("-failed_at")[:10]],
    }


def list_backup_files() -> list[dict]:
    raw = settings.BACKUP_DIR
    directory = Path(raw) if raw else None
    if directory is None or not directory.is_dir():
        return []
    files = []
    for path in directory.glob(BACKUP_GLOB):
        stat = path.stat()
        files.append(
            {
                "name": path.name,
                "bytes": stat.st_size,
                "modified_at": iso(dt.datetime.fromtimestamp(stat.st_mtime, dt.UTC)),
            }
        )
    return sorted(files, key=lambda f: f["modified_at"], reverse=True)


def probe_backup(now: dt.datetime | None = None) -> dict:
    now = now or timezone.now()
    latest = JobRun.objects.filter(name__in=BACKUP_JOBS).order_by("-started_at").first()
    last_ok = (
        JobRun.objects.filter(name__in=BACKUP_JOBS, state="ok").order_by("-started_at").first()
    )
    files = list_backup_files()
    age = now - last_ok.started_at if last_ok else None
    if latest is not None and latest.state == "failed":
        status = "failed"
    elif age is None:
        status = "none"
    elif age > BACKUP_STALE_AFTER:
        status = "stale"
    else:
        status = "ok"
    counts = last_ok.counts if last_ok else {}
    return {
        "status": status,
        "file": counts.get("file"),
        "bytes": counts.get("bytes"),
        "at": iso(last_ok.started_at) if last_ok else None,
        "age_hours": round(age.total_seconds() / 3600, 1) if age is not None else None,
        "seconds": counts.get("seconds"),
        "verified": bool(counts.get("verified")),
        "error": latest.error if latest is not None and latest.state == "failed" else "",
        "files_kept": len(files),
    }


def _disk(path_text: str) -> dict | None:
    if not path_text:
        return None
    path = Path(path_text)
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return {
        "free_bytes": usage.free,
        "total_bytes": usage.total,
        "used_percent": round(100 * (usage.total - usage.free) / usage.total, 1),
    }


def probe_disk() -> dict:
    return {
        "status": "ok",
        "backup_dir": _disk(settings.BACKUP_DIR),
        "log_dir": _disk(settings.LOG_FILE_DIR),
    }


def health_snapshot() -> dict:
    """Everything the System health screen shows, as one JSON-ready dict (keys snake_case; the
    renderer camel-cases them). Never raises."""
    redis_part = _safe(probe_redis, "redis")
    return {
        "generated_at": iso(timezone.now()),
        "app": {"version": settings.APP_VERSION, "environment": settings.ENVIRONMENT},
        "database": _safe(probe_database, "database"),
        "event_partitions": _safe(probe_event_partitions, "event_partitions"),
        "redis": redis_part,
        "workers": _safe(lambda: probe_workers(redis_part.get("status", "")), "workers"),
        "beat": _safe(probe_beat, "beat"),
        "messages": _safe(probe_messages, "messages"),
        "jobs": _safe(probe_jobs, "jobs"),
        "backup": _safe(probe_backup, "backup"),
        "libreoffice": {"status": "ok" if check_libreoffice() else "missing"},
        "disk": _safe(probe_disk, "disk"),
    }


# --- event log viewer ---


def event_payload(event) -> dict:
    """One event for the viewer. The payload is redacted again here (defence in depth): the writer
    already redacts, but a row written by another path must never leak a secret on this screen."""
    from core.events import describe

    company = event.company
    return {
        "id": str(event.id),
        "occurred_at": iso(event.occurred_at),
        "company_id": str(event.company_id) if event.company_id else None,
        "company_code": company.code if company is not None else None,
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_label": event.actor_label,
        "event_type": event.event_type,
        "summary": describe(event),
        "subject_type": event.subject_type,
        "subject_id": str(event.subject_id) if event.subject_id else None,
        "source": event.source,
        "is_privileged": event.is_privileged,
        "ip": event.ip,
        "request_id": event.request_id,
        # A JSON string, not an object: the response renderer camel-cases object keys and the
        # viewer must show the keys exactly as stored.
        "payload_json": json.dumps(redact(event.payload or {}), default=str, sort_keys=True),
    }

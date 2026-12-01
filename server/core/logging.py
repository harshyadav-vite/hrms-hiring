"""Structured logging (CONTRACTS section 4.20, ADR-U01-03).

structlog renders one JSON object per line to stdout and, when ``LOG_FILE_DIR`` is set, to a
per-process daily file ``<process>-YYYY-MM-DD.jsonl``. The file handler opens a dated file
instead of renaming on rotation (renaming an open file fails on Windows) and deletes files older
than ``LOG_RETENTION_DAYS``.

``REDACT_KEYS`` is shared with the event writer (``core.events``).
"""

from __future__ import annotations

import logging
import logging.config
import os
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from django.conf import settings

REDACTED = "[redacted]"

# Single words, plus the two-word key ``account_number``. Matching is by whole word after splitting
# snake_case and camelCase, so "company" never matches "pan".
REDACT_KEYS = frozenset(
    {
        "password",
        "token",
        "otp",
        "secret",
        "salary",
        "authorization",
        "cookie",
        "refresh",
        "pan",
        "aadhaar",
        "account_number",
        # Grid search text often holds phone numbers or emails (AS-42): never log or store it.
        "search",
        "q",  # defence in depth: an older client or a hand-typed URL may still use ?q=
    }
)

_SINGLE_WORD_KEYS = frozenset(k for k in REDACT_KEYS if "_" not in k)
_CAMEL_SPLIT = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_IST = ZoneInfo("Asia/Kolkata")


def _words(key: str) -> list[str]:
    return [w.lower() for w in _CAMEL_SPLIT.findall(key.replace("-", "_").replace("_", " "))]


def is_redacted_key(key: Any, extra: frozenset[str] = frozenset()) -> bool:
    if not isinstance(key, str):
        return False
    words = _words(key)
    if any(w in _SINGLE_WORD_KEYS or w in extra for w in words):
        return True
    return any(a == "account" and b == "number" for a, b in zip(words, words[1:], strict=False))


def redact(value: Any, *, extra: frozenset[str] = frozenset(), _depth: int = 0) -> Any:
    """Return a copy of ``value`` with sensitive keys masked. Bounded depth, never raises."""
    if _depth > 8:
        return value
    if isinstance(value, dict):
        return {
            k: (
                REDACTED if is_redacted_key(k, extra) else redact(v, extra=extra, _depth=_depth + 1)
            )
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v, extra=extra, _depth=_depth + 1) for v in value]
    return value


_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_TOKENISH = re.compile(r"^[A-Za-z0-9_\-]{20,}$")


def sanitize_path(path: str) -> str:
    """Replace secret-looking path segments (status tokens) with ``<token>``."""
    parts = path.split("/")
    out = []
    for part in parts:
        if part and not _UUID.match(part) and _TOKENISH.match(part):
            out.append("<token>")
        else:
            out.append(part)
    return "/".join(out)


# --- File handler ---


class DatedFileHandler(logging.Handler):
    """Append to ``<dir>/<process>-YYYY-MM-DD.jsonl`` (IST date); prune old files once a day."""

    def __init__(self, directory: str | Path, process: str, retention_days: int) -> None:
        super().__init__()
        self.directory = Path(directory)
        self.process = process
        self.retention_days = retention_days
        self._stream = None
        self._current: str | None = None
        self._io_lock = threading.Lock()
        self._pattern = re.compile(rf"^{re.escape(process)}-(\d{{4}}-\d{{2}}-\d{{2}})\.jsonl$")

    @staticmethod
    def _today() -> str:
        return datetime.now(_IST).strftime("%Y-%m-%d")

    def _open_for(self, day: str) -> None:
        if self._stream is not None:
            self._stream.close()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._stream = open(  # noqa: SIM115 - kept open between records
            self.directory / f"{self.process}-{day}.jsonl", "a", encoding="utf-8"
        )
        self._current = day
        self.cleanup()

    def cleanup(self) -> None:
        cutoff = (datetime.now(_IST) - timedelta(days=self.retention_days)).strftime("%Y-%m-%d")
        try:
            for entry in self.directory.iterdir():
                match = self._pattern.match(entry.name)
                if match and match.group(1) < cutoff:
                    try:
                        entry.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            with self._io_lock:
                day = self._today()
                if self._stream is None or day != self._current:
                    self._open_for(day)
                self._stream.write(line + "\n")
                self._stream.flush()
        except Exception:  # noqa: BLE001 - logging must never break the app
            self.handleError(record)

    def close(self) -> None:
        with self._io_lock:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
        super().close()


# --- Processors ---


def _add_service_context(logger: Any, method: str, event_dict: dict) -> dict:
    event_dict.setdefault("service", "hrms-api")
    event_dict.setdefault("env", getattr(settings, "ENVIRONMENT", "dev"))
    event_dict.setdefault("version", getattr(settings, "APP_VERSION", ""))
    return event_dict


def _redact_processor(logger: Any, method: str, event_dict: dict) -> dict:
    for key in list(event_dict):
        if key in {"event", "timestamp", "level"}:
            continue
        if is_redacted_key(key):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = redact(event_dict[key])
    return event_dict


def _shared_processors() -> list:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
        _add_service_context,
        _redact_processor,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]


def detect_process_name(argv: list[str] | None = None) -> str:
    override = os.environ.get("HRMS_PROCESS")
    if override:
        return override
    argv = argv or sys.argv
    joined = " ".join(argv).lower()
    if "celery" in joined:
        if " beat" in joined:
            return "beat"
        return "worker"
    if "runserver" in joined or "gunicorn" in joined or "uvicorn" in joined:
        return "api"
    if "manage.py" in joined or "django-admin" in joined:
        return "manage"
    return "api"


_configured = False


def configure_logging(*, force: bool = False) -> None:
    """Configure structlog + stdlib logging. Idempotent."""
    global _configured
    if _configured and not force:
        return
    _configured = True

    level = str(getattr(settings, "LOG_LEVEL", "INFO")).upper()
    json_mode = str(getattr(settings, "LOG_FORMAT", "console")).lower() == "json"
    shared = _shared_processors()

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    json_formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )
    console_formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(colors=False),
        ],
    )

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(json_formatter if json_mode else console_formatter)
    handlers: list[logging.Handler] = [stream_handler]

    log_dir = str(getattr(settings, "LOG_FILE_DIR", "") or "")
    if log_dir:
        try:
            file_handler = DatedFileHandler(
                log_dir,
                detect_process_name(),
                int(getattr(settings, "LOG_RETENTION_DAYS", 30)),
            )
            file_handler.setFormatter(json_formatter)  # files are always JSON lines
            handlers.append(file_handler)
        except OSError:
            pass

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)
    # Django's own request logger duplicates our access log; keep warnings only.
    logging.getLogger("django.request").setLevel(logging.ERROR)
    logging.getLogger("django.server").setLevel(logging.CRITICAL)  # prints full URLs with queries

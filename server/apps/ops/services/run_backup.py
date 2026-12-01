"""Take one encrypted database backup (B03, ADR-U10-01).

``pg_dump -Fc`` streams through AES-256-GCM into ``BACKUP_DIR\\hrms-YYYY-MM-DD-HHmm.dump.enc``.
Files live in PostgreSQL (L01), so this one file is the whole system. The file is written as
``*.part``, verified (every block decrypts, the dump starts with ``PGDMP``) and only then renamed,
so a half-written or unreadable backup never carries the final name. The database password goes
to the child process through ``PGPASSWORD``, never on the command line.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import subprocess
import tempfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import structlog
from django.conf import settings
from django.db import connection

from apps.ops.services import backup_crypto as crypto
from core.events import record_event

log = structlog.get_logger("hrms.ops")

IST = ZoneInfo("Asia/Kolkata")
BACKUP_GLOB = "hrms-*.dump.enc"
KEEP_AT_LEAST = 3  # retention never removes the newest three backups, however old they are


class _HashingWriter:
    """File wrapper that counts bytes and hashes what is written (the encrypted bytes)."""

    def __init__(self, handle):
        self._handle = handle
        self.sha256 = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        self.sha256.update(data)
        self.size += len(data)
        return self._handle.write(data)


def db_params() -> dict:
    """Connection settings of the database the app is using right now."""
    cfg = connection.settings_dict
    return {
        "host": cfg.get("HOST") or "localhost",
        "port": str(cfg.get("PORT") or "5432"),
        "user": cfg.get("USER") or "postgres",
        "password": cfg.get("PASSWORD") or "",
        "dbname": cfg["NAME"],
    }


def child_env(password: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "PGPASSWORD"}
    env["PGPASSWORD"] = password
    env["PGCONNECT_TIMEOUT"] = "15"
    return env


def backup_dir() -> Path:
    raw = settings.BACKUP_DIR
    if not raw:
        raise crypto.BackupError("BACKUP_DIR is not set.")
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _tool(name: str, value: str) -> str:
    if not value or not Path(value).is_file():
        raise crypto.BackupError(f"{name} does not point to an existing program.")
    return value


def backup_file_name(now: dt.datetime, directory: Path) -> str:
    local = now.astimezone(IST)
    name = f"hrms-{local:%Y-%m-%d-%H%M}.dump.enc"
    if (directory / name).exists():
        name = f"hrms-{local:%Y-%m-%d-%H%M%S}.dump.enc"
    return name


def verify_backup_file(path: Path, passphrase: str) -> int:
    """Decrypt the whole file and check every block's tag. Returns the dump size in bytes."""
    total = 0
    with open(path, "rb") as handle:
        for index, chunk in enumerate(crypto.decrypt_stream(handle, passphrase)):
            if index == 0 and not chunk.startswith(b"PGDMP"):
                raise crypto.BackupCorrupt("The decrypted data is not a pg_dump custom archive.")
            total += len(chunk)
    if total == 0:
        raise crypto.BackupCorrupt("The backup contains no data.")
    return total


def prune_old_backups(directory: Path, retention_days: int, now: dt.datetime) -> list[str]:
    """Delete ``hrms-*.dump.enc`` files older than ``retention_days`` (and stale ``.part`` files
    older than a day). Other files are never touched. The newest ``KEEP_AT_LEAST`` backups stay
    even if old, so a long failure streak cannot erase the last good copies."""
    cutoff = now.timestamp() - max(retention_days, 1) * 86400
    backups = sorted(directory.glob(BACKUP_GLOB), key=lambda p: p.stat().st_mtime, reverse=True)
    deleted: list[str] = []
    for path in backups[KEEP_AT_LEAST:]:
        if path.stat().st_mtime < cutoff:
            path.unlink()
            deleted.append(path.name)
    for path in directory.glob("hrms-*.dump.enc.part"):
        if path.stat().st_mtime < now.timestamp() - 86400:
            path.unlink()
            deleted.append(path.name)
    return deleted


def run_backup(*, now: dt.datetime | None = None) -> dict:
    """Make, verify and rename one backup; prune old ones. Returns what the JobRun records."""
    started = time.monotonic()
    now = now or dt.datetime.now(dt.UTC)
    passphrase = settings.BACKUP_ENCRYPTION_PASSPHRASE
    crypto.check_passphrase(passphrase)
    pg_dump = _tool("PG_DUMP_PATH", settings.PG_DUMP_PATH)
    directory = backup_dir()
    params = db_params()
    name = backup_file_name(now, directory)
    final_path = directory / name
    part_path = directory / (name + ".part")

    command = [
        pg_dump, "-Fc", "--no-password",
        "-h", params["host"], "-p", params["port"], "-U", params["user"], "-d", params["dbname"],
    ]  # fmt: skip
    with tempfile.TemporaryFile() as stderr_file:
        proc = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
            command,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            env=child_env(params["password"]),
        )
        try:
            with open(part_path, "wb") as handle:
                writer = _HashingWriter(handle)
                crypto.encrypt_stream(proc.stdout, writer, passphrase)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            proc.kill()
            proc.wait()
            part_path.unlink(missing_ok=True)
            raise
        finally:
            if proc.stdout:
                proc.stdout.close()
        code = proc.wait()
        if code != 0:
            stderr_file.seek(0)
            detail = stderr_file.read(600).decode("utf-8", "replace").strip()
            part_path.unlink(missing_ok=True)
            raise crypto.BackupError(f"pg_dump failed (exit {code}): {detail}")

    try:
        dump_bytes = verify_backup_file(part_path, passphrase)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise
    os.replace(part_path, final_path)  # atomic: the final name only ever holds a verified file
    deleted = prune_old_backups(directory, settings.BACKUP_RETENTION_DAYS, now)
    seconds = round(time.monotonic() - started, 1)
    result = {
        "file": name,
        "bytes": writer.size,
        "dump_bytes": dump_bytes,
        "sha256": writer.sha256.hexdigest(),
        "seconds": seconds,
        "verified": True,
        "deleted_old": len(deleted),
    }
    record_event(
        event_type="ops.backup.completed",
        source="system",
        payload={"file": name, "size_bytes": writer.size, "seconds": seconds},
    )
    log.info("ops.backup.completed", file=name, bytes=writer.size, seconds=seconds)
    return result

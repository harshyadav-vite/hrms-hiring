"""Restore an encrypted backup into a database (the restore drill, and disaster recovery).

The encrypted file is decrypted as a stream straight into ``pg_restore`` (no plaintext file on
disk). Safety rules:

* the live database (``hrms``, or whatever ``DB_NAME`` is) is refused unless ``i_know`` is set;
* an existing target is never written into: it needs ``replace`` and then the restore goes to a
  temporary database first and is swapped in only when it finished without error, so a failed
  restore of the live database leaves the old one in place;
* a brand-new target that fails half-way is dropped again.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import psycopg
import structlog
from django.conf import settings
from psycopg import sql

from apps.ops.services import backup_crypto as crypto
from apps.ops.services.run_backup import child_env, db_params

log = structlog.get_logger("hrms.ops")

TARGET_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
LIVE_NAMES = frozenset({"hrms", "postgres", "template0", "template1"})


def live_names() -> set[str]:
    names = set(LIVE_NAMES)
    names.add(db_params()["dbname"])
    if settings.DATABASES["default"].get("NAME"):
        names.add(settings.DATABASES["default"]["NAME"])
    return names


def _admin_connection(params: dict) -> psycopg.Connection:
    return psycopg.connect(
        host=params["host"], port=params["port"], user=params["user"],
        password=params["password"], dbname="postgres", autocommit=True, connect_timeout=15,
    )  # fmt: skip


def _database_exists(conn: psycopg.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone()
    return row is not None


def _create_database(conn: psycopg.Connection, name: str) -> None:
    conn.execute(
        sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(
            sql.Identifier(name)
        )
    )


def drop_database(conn: psycopg.Connection, name: str) -> None:
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def _pipe_into_pg_restore(path: Path, passphrase: str, params: dict, target: str) -> None:
    pg_restore = settings.PG_RESTORE_PATH
    if not pg_restore or not Path(pg_restore).is_file():
        raise crypto.BackupError("PG_RESTORE_PATH does not point to an existing program.")
    command = [
        pg_restore, "--no-owner", "--no-privileges", "--exit-on-error", "--no-password",
        "-h", params["host"], "-p", params["port"], "-U", params["user"], "-d", target,
    ]  # fmt: skip
    with open(path, "rb") as source, tempfile.TemporaryFile() as stderr_file:
        chunks = crypto.decrypt_stream(source, passphrase)  # wrong passphrase raises here
        proc = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
            command,
            stdin=subprocess.PIPE,
            stderr=stderr_file,
            stdout=subprocess.DEVNULL,
            env=child_env(params["password"]),
        )
        feed_error: BaseException | None = None
        try:
            for chunk in chunks:
                proc.stdin.write(chunk)
        except BrokenPipeError:
            pass  # pg_restore stopped early; its exit code and stderr tell why
        except crypto.BackupError as exc:
            feed_error = exc
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if feed_error is not None:
            proc.kill()
            proc.wait()
            raise feed_error
        code = proc.wait()
        if code != 0:
            stderr_file.seek(0)
            detail = stderr_file.read(600).decode("utf-8", "replace").strip()
            raise crypto.BackupError(f"pg_restore failed (exit {code}): {detail}")


def count_tables(params: dict, name: str) -> int:
    with psycopg.connect(
        host=params["host"], port=params["port"], user=params["user"],
        password=params["password"], dbname=name, connect_timeout=15,
    ) as conn:  # fmt: skip
        return conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchone()[0]


def restore_backup(
    file: str | Path, *, target_db: str, i_know: bool = False, replace: bool = False
) -> dict:
    """Restore ``file`` into ``target_db``. Returns ``{"target", "tables", "seconds"}``."""
    started = time.monotonic()
    path = Path(file)
    if not path.is_file():
        raise crypto.BackupError(f"Backup file not found: {path}")
    if not TARGET_NAME.match(target_db):
        raise crypto.BackupError(
            "Target database name must be lower-case letters, digits and underscores."
        )
    is_live = target_db in live_names()
    if is_live and not i_know:
        raise crypto.BackupError(
            f"Refusing to restore into '{target_db}': that is the live database. "
            "Pass --i-know (and --replace) only for a deliberate disaster recovery, with the "
            "app stopped. For a drill use another --target-db."
        )
    passphrase = settings.BACKUP_ENCRYPTION_PASSPHRASE
    crypto.check_passphrase(passphrase)
    params = db_params()
    with _admin_connection(params) as admin:
        exists = _database_exists(admin, target_db)
        if exists and not replace:
            raise crypto.BackupError(
                f"Database '{target_db}' already exists. Choose a new name, or pass --replace."
            )
        work_db = target_db if not exists else f"{target_db}_restoring_{uuid.uuid4().hex[:8]}"
        _create_database(admin, work_db)
        try:
            _pipe_into_pg_restore(path, passphrase, params, work_db)
            tables = count_tables(params, work_db)
            if exists:  # swap: the old database is dropped only after the new one is complete
                drop_database(admin, target_db)
                admin.execute(
                    sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
                        sql.Identifier(work_db), sql.Identifier(target_db)
                    )
                )
        except BaseException:
            drop_database(admin, work_db)
            raise
    seconds = round(time.monotonic() - started, 1)
    log.info("ops.backup.restored", target=target_db, tables=tables, seconds=seconds)
    return {"target": target_db, "tables": tables, "seconds": seconds}

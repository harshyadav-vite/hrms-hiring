"""Word to PDF with headless LibreOffice (CONTRACTS section 4.24, ADR-U14-01).

Risk controls, all of them on every call:

* an argument list, never a shell string;
* a private LibreOffice profile (``-env:UserInstallation``) in a fresh temp directory, deleted
  after;
* one conversion at a time across every process of the system (PostgreSQL advisory lock held for
  the whole run: two soffice instances fight over lock files, above all on Windows);
* a timeout that kills the whole process tree;
* the input is vetted with ``check_docx_safe`` first (no external links to fetch) and the output
  with ``is_valid_pdf``;
* the child gets a minimal environment (no application secrets), with TEMP pointing at the
  private directory.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import structlog
from django.conf import settings
from django.db import connection

from core.errors import DomainError
from core.pdf.docx_tools import check_docx_safe
from core.storage import is_valid_pdf

log = structlog.get_logger("hrms.pdf")

LOCK_NAME = "hrms.soffice"
DEFAULT_TIMEOUT = 120
LOCK_WAIT_SECONDS = 300  # how long a request waits its turn before giving up
MAX_PDF_BYTES = 50 * 1024 * 1024
_ENV_KEEP = (
    "PATH",
    "SYSTEMROOT",
    "SystemDrive",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "USERPROFILE",
    "HOME",
    "LANG",
    "LC_ALL",
    "FONTCONFIG_PATH",
    "FONTCONFIG_FILE",
)


class PdfConversionFailed(DomainError):
    http_status = 502
    code = "PDF_CONVERSION_FAILED"
    title = "The PDF could not be made"


def _failed(detail: str = "") -> PdfConversionFailed:
    return PdfConversionFailed(
        detail or "The letter could not be turned into a PDF. Please try again in a moment."
    )


def soffice_path() -> str:
    path = getattr(settings, "SOFFICE_PATH", None) or ""
    if not path or not os.path.isfile(path):
        log.error("pdf.soffice_missing")
        raise _failed("PDF conversion is not available on this server.")
    return path


# --- one conversion at a time --------------------------------------------------------------------


class _SofficeLock:
    """Session-level PostgreSQL advisory lock ``pg_advisory_lock(hashtext('hrms.soffice'))``.

    Taken with ``pg_try_advisory_lock`` in a short polling loop so a request never waits forever
    behind a stuck conversion; the lock is released in ``__exit__`` (and by PostgreSQL if the
    connection dies).
    """

    def __init__(self, wait_seconds: float = LOCK_WAIT_SECONDS) -> None:
        self.wait_seconds = wait_seconds
        self._held = False

    def __enter__(self) -> _SofficeLock:
        deadline = time.monotonic() + self.wait_seconds
        while True:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(hashtext(%s))", [LOCK_NAME])
                if cursor.fetchone()[0]:
                    self._held = True
                    return self
            if time.monotonic() >= deadline:
                log.error("pdf.lock_timeout")
                raise _failed("The PDF service is busy. Please try again in a moment.")
            time.sleep(0.1)

    def __exit__(self, *exc) -> None:
        if self._held:
            self._held = False
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(hashtext(%s))", [LOCK_NAME])
            except Exception:  # noqa: BLE001 - the session end releases it anyway
                log.error("pdf.unlock_failed")


# --- running soffice ------------------------------------------------------------------------------


def _child_env(tmp: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update({"TMP": tmp, "TEMP": tmp, "TMPDIR": tmp})
    return env


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop soffice and everything it started (soffice.com spawns soffice.bin on Windows)."""
    try:
        if sys.platform == "win32":
            subprocess.run(  # noqa: S603 - fixed argument list
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.communicate(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def _spawn_kwargs() -> dict:
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def _remove_tree(path: str) -> None:
    """Delete the temp directory; a just-killed Windows process may hold files for a moment."""
    for attempt in range(6):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        time.sleep(0.2 * (attempt + 1))
    log.warning("pdf.tempdir_not_removed")


def _run_soffice(exe: str, src: Path, out_dir: Path, profile: Path, tmp: str, timeout: int) -> None:
    args = [
        exe,
        "--headless",
        "--norestore",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        f"-env:UserInstallation={profile.as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(src),
    ]
    started = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603 - argument list, shell=False
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp,
        env=_child_env(tmp),
        shell=False,
        **_spawn_kwargs(),
    )
    try:
        proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        log.error("pdf.conversion_timeout", timeout=timeout)
        raise _failed("Making the PDF took too long and was stopped.") from None
    except BaseException:
        _kill_tree(proc)
        raise
    if proc.returncode != 0:
        log.error("pdf.conversion_exit", returncode=proc.returncode)
        raise _failed()
    log.info("pdf.converted", seconds=round(time.monotonic() - started, 2))


def docx_to_pdf(docx: bytes, *, timeout: int = DEFAULT_TIMEOUT) -> bytes:
    """Convert a .docx to PDF bytes with LibreOffice (``settings.SOFFICE_PATH``).

    Raises ``DOCX_UNSAFE`` for an unsafe document and ``PDF_CONVERSION_FAILED`` when LibreOffice is
    missing, times out (the process tree is killed), exits with an error, or produces no valid PDF.
    """
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    check_docx_safe(docx)
    exe = soffice_path()
    tmp = tempfile.mkdtemp(prefix="hrms-pdf-")
    try:
        run_id = uuid.uuid4().hex
        src = Path(tmp) / f"letter-{run_id}.docx"
        out_dir = Path(tmp) / "out"
        profile = Path(tmp) / f"lo-{run_id}"
        out_dir.mkdir()
        profile.mkdir()
        src.write_bytes(docx)
        with _SofficeLock():
            _run_soffice(exe, src, out_dir, profile, tmp, timeout)
        pdf_path = out_dir / f"{src.stem}.pdf"
        if not pdf_path.is_file() or pdf_path.stat().st_size > MAX_PDF_BYTES:
            log.error("pdf.no_output")
            raise _failed()
        data = pdf_path.read_bytes()
        if not is_valid_pdf(data):
            log.error("pdf.invalid_output")
            raise _failed()
        return data
    finally:
        _remove_tree(tmp)

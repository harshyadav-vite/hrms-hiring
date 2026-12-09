"""docx_to_pdf: the control flow against a fake soffice (runs anywhere), then the real LibreOffice
(``libreoffice`` marker)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from django.db import connection
from django.test import override_settings

from core.errors import ValidationFailed
from core.pdf import convert, docx_text, docx_to_pdf, pdf_text
from core.pdf.tests import helpers as h
from core.storage import is_valid_pdf, pdf_page_count

pytestmark = pytest.mark.django_db  # the advisory lock needs a connection


_CREATED: list[str] = []


@pytest.fixture(autouse=True)
def _record_temp_dirs(monkeypatch):
    """Record the temp directories this test's conversions create, so the "nothing left behind"
    checks look only at them and not at other test runs sharing %TEMP% (parallel worktrees)."""
    import tempfile

    real_mkdtemp = tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        _CREATED.append(path)
        return path

    _CREATED.clear()
    monkeypatch.setattr(convert.tempfile, "mkdtemp", recording_mkdtemp)
    yield
    _CREATED.clear()


FAKE = textwrap.dedent(
    """
    import json, os, sys, time
    from pathlib import Path

    MODE = {mode!r}
    LOG = Path({log!r})
    args = sys.argv[1:]
    outdir = Path(args[args.index("--outdir") + 1])
    src = Path(args[-1])
    from urllib.parse import urlparse
    from urllib.request import url2pathname
    uri = next(a for a in args if a.startswith("-env:UserInstallation="))
    profile = Path(url2pathname(urlparse(uri.split("=", 1)[1]).path))
    xcu = profile / "user" / "registrymodifications.xcu"
    with LOG.open("a") as fh:
        fh.write(json.dumps({{"event": "start", "t": time.time(), "pid": os.getpid(),
                              "args": args, "cwd": os.getcwd(),
                              "env_keys": sorted(os.environ),
                              "xcu": xcu.read_text(encoding="utf-8") if xcu.exists() else None}}) + "\\n")
    PDF = Path({pdf!r}).read_bytes()
    if MODE == "flood":
        chunk = "x" * 65536
        for _ in range(400):
            sys.stdout.write(chunk)
            sys.stderr.write(chunk)
        sys.stdout.flush()
        sys.stderr.flush()
    if MODE == "grow":
        for index in range(60):
            (Path(os.environ["TMP"]) / f"grow{{index}}.bin").write_bytes(b"0" * 1024 * 1024)
            time.sleep(0.2)
    if MODE == "sleep":
        time.sleep(120)
    elif MODE == "slow":
        time.sleep(1.0)
    if MODE == "fail":
        sys.exit(3)
    if MODE == "garbage":
        (outdir / (src.stem + ".pdf")).write_bytes(b"not a pdf")
    elif MODE != "nothing":
        (outdir / (src.stem + ".pdf")).write_bytes(PDF)
    with LOG.open("a") as fh:
        fh.write(json.dumps({{"event": "end", "t": time.time()}}) + "\\n")
    """
)


def make_fake(tmp_path: Path, mode: str) -> tuple[str, Path]:
    import io

    from pypdf import PdfWriter

    log = tmp_path / f"u14-fake-{mode}.log"
    script = tmp_path / f"u14_fake_soffice_{mode}.py"
    pdf = tmp_path / "u14-fake.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    pdf.write_bytes(buffer.getvalue())
    script.write_text(FAKE.format(mode=mode, log=str(log), pdf=str(pdf)))
    if sys.platform == "win32":
        launcher = tmp_path / f"u14-fake-{mode}.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        launcher = tmp_path / f"u14-fake-{mode}.sh"
        launcher.write_text(f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n')
        launcher.chmod(0o755)
    return str(launcher), log


def events(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def leftover_dirs() -> set[str]:
    """Temp directories created by this test's conversions that still exist."""
    return {Path(p).name for p in _CREATED if Path(p).exists()}


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# --- fake soffice -------------------------------------------------------------------------------


def test_arguments_profile_environment_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "super-secret-value")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "another-secret")
    exe, log = make_fake(tmp_path, "ok")
    before = leftover_dirs()
    with override_settings(SOFFICE_PATH=exe):
        pdf = docx_to_pdf(h.make_docx(["hello"]))
    assert is_valid_pdf(pdf)
    start = events(log)[0]
    args = start["args"]
    assert args[0] == "--headless" and "--norestore" in args
    assert args[args.index("--convert-to") + 1] == "pdf"
    profile = next(a for a in args if a.startswith("-env:UserInstallation=file:///"))
    assert "/lo-" in profile
    assert "DB_PASSWORD" not in start["env_keys"] and "DJANGO_SECRET_KEY" not in start["env_keys"]
    assert leftover_dirs() == before  # temp directory (docx, profile, output) is gone
    assert not Path(start["cwd"]).exists()


def test_each_call_gets_its_own_profile(tmp_path):
    exe, log = make_fake(tmp_path, "ok")
    with override_settings(SOFFICE_PATH=exe):
        docx_to_pdf(h.make_docx())
        docx_to_pdf(h.make_docx())
    profiles = [
        next(a for a in e["args"] if a.startswith("-env:UserInstallation="))
        for e in events(log)
        if e["event"] == "start"
    ]
    assert len(profiles) == 2 and profiles[0] != profiles[1]


def test_missing_soffice_is_a_clean_failure(tmp_path):
    with override_settings(SOFFICE_PATH=str(tmp_path / "nope.exe")):
        with pytest.raises(convert.PdfConversionFailed) as err:
            docx_to_pdf(h.make_docx())
    assert err.value.code == "PDF_CONVERSION_FAILED"
    with override_settings(SOFFICE_PATH=None):
        with pytest.raises(convert.PdfConversionFailed):
            docx_to_pdf(h.make_docx())


@pytest.mark.parametrize("mode", ["fail", "garbage", "nothing"])
def test_failure_modes_raise_and_clean_up(tmp_path, mode):
    exe, _log = make_fake(tmp_path, mode)
    before = leftover_dirs()
    with override_settings(SOFFICE_PATH=exe):
        with pytest.raises(convert.PdfConversionFailed) as err:
            docx_to_pdf(h.make_docx())
    assert err.value.code == "PDF_CONVERSION_FAILED"
    assert leftover_dirs() == before


def test_unsafe_document_never_reaches_soffice(tmp_path):
    exe, log = make_fake(tmp_path, "ok")
    with override_settings(SOFFICE_PATH=exe):
        with pytest.raises(ValidationFailed) as err:
            docx_to_pdf(h.with_external_image(h.make_docx()))
    assert err.value.code == "DOCX_UNSAFE"
    assert events(log) == []


def test_timeout_kills_the_process_tree_and_raises(tmp_path):
    exe, log = make_fake(tmp_path, "sleep")
    before = leftover_dirs()
    started = time.monotonic()
    with override_settings(SOFFICE_PATH=exe):
        with pytest.raises(convert.PdfConversionFailed) as err:
            docx_to_pdf(h.make_docx(), timeout=2)
    assert time.monotonic() - started < 30
    assert err.value.code == "PDF_CONVERSION_FAILED" and "too long" in err.value.detail
    pid = events(log)[0]["pid"]  # the python child behind the launcher
    deadline = time.monotonic() + 10
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not pid_alive(pid), "the child of the launcher must be killed with the tree"
    assert leftover_dirs() == before


def test_non_positive_timeout_is_a_programming_error():
    with pytest.raises(ValueError):
        docx_to_pdf(h.make_docx(), timeout=0)


# --- the locked-down profile (H3) and the output limits (M6) ---------------------------------------


def test_the_private_profile_is_seeded_with_the_lockdown_settings_before_soffice_starts(tmp_path):
    exe, log = make_fake(tmp_path, "ok")
    with override_settings(SOFFICE_PATH=exe):
        docx_to_pdf(h.make_docx(["hello"]))
    xcu = events(log)[0]["xcu"]
    assert xcu is not None, "the profile had no registrymodifications.xcu when soffice started"
    for needle in (
        'oor:name="MacroSecurityLevel"',
        'oor:name="DisableMacrosExecution"',
        'oor:name="BlockUntrustedRefererLinks"',
        'oor:name="Link"',  # update links when loading: never
        'oor:name="ooInetProxyType"',
    ):
        assert needle in xcu, needle
    assert re.search(r'MacroSecurityLevel"[^>]*><value>3</value>', xcu)
    assert re.search(r'DisableMacrosExecution"[^>]*><value>true</value>', xcu)
    assert re.search(r'BlockUntrustedRefererLinks"[^>]*><value>true</value>', xcu)
    assert re.search(r'Writer/Content/Update"><prop oor:name="Link"[^>]*><value>0</value>', xcu)
    assert re.search(r'ooInetHTTPProxyName"[^>]*><value>127\.0\.0\.1</value>', xcu)
    assert re.search(r'ooInetHTTPProxyPort"[^>]*><value>9</value>', xcu)


def test_the_profile_settings_are_well_formed_xml():
    from lxml import etree

    root = etree.fromstring(convert.profile_settings_xml().encode())
    assert len(root) == len(convert.PROFILE_SETTINGS)


def test_soffice_output_is_not_kept_and_cannot_block_it(tmp_path):
    exe, log = make_fake(tmp_path, "flood")  # 50 MB on stdout and stderr
    with override_settings(SOFFICE_PATH=exe):
        pdf = docx_to_pdf(h.make_docx(["hello"]), timeout=60)
    assert is_valid_pdf(pdf)
    assert events(log)[-1]["event"] == "end"


def test_a_conversion_that_writes_too_much_is_stopped_and_cleaned_up(tmp_path, monkeypatch):
    exe, log = make_fake(tmp_path, "grow")
    monkeypatch.setattr(convert, "MAX_WORK_BYTES", 3 * 1024 * 1024)
    before = leftover_dirs()
    started = time.monotonic()
    with override_settings(SOFFICE_PATH=exe):
        with pytest.raises(convert.PdfConversionFailed) as err:
            docx_to_pdf(h.make_docx(["hello"]), timeout=60)
    assert "more data" in err.value.detail
    assert time.monotonic() - started < 40
    assert events(log)[-1]["event"] == "start"  # never reached its end
    assert leftover_dirs() == before


# --- the lock -----------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_lock_is_exclusive_across_connections_and_released():
    taken = threading.Event()
    release = threading.Event()
    outcome: dict = {}

    def holder():
        try:
            with convert._SofficeLock():
                taken.set()
                release.wait(10)
        finally:
            connection.close()

    thread = threading.Thread(target=holder)
    thread.start()
    assert taken.wait(10)
    try:
        with pytest.raises(convert.PdfConversionFailed) as err:
            with convert._SofficeLock(wait_seconds=0.4):
                outcome["entered"] = True
        assert "busy" in err.value.detail
        assert "entered" not in outcome
    finally:
        release.set()
        thread.join(10)
    with convert._SofficeLock(wait_seconds=2):  # free again once the holder let go
        pass


@pytest.mark.django_db(transaction=True)
def test_two_threads_converting_run_one_after_the_other(tmp_path):
    exe, log = make_fake(tmp_path, "slow")
    errors: list[BaseException] = []
    docx = h.make_docx()

    def work():
        try:
            with override_settings(SOFFICE_PATH=exe):
                docx_to_pdf(docx)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors, errors
    rows = events(log)
    starts = sorted(e["t"] for e in rows if e["event"] == "start")
    ends = sorted(e["t"] for e in rows if e["event"] == "end")
    assert len(starts) == len(ends) == 2
    assert starts[1] >= ends[0], "the second conversion started before the first finished"


# --- real LibreOffice ---------------------------------------------------------------------------


# A conversion takes 5-10 s on an idle machine and 1-2 minutes when many agents share this PC, so the
# real tests allow far more than the 120 s production default.
REAL_TIMEOUT = 400


@pytest.mark.libreoffice
def test_real_conversion_gives_a_valid_one_page_pdf_and_leaves_nothing_behind():
    from core.pdf import render_docx

    template = h.make_docx(
        ["Offer of employment", "Dear {{ candidate_name }}, we offer you {{ designation }}."],
        footer="Page footer",
    )
    docx = render_docx(
        template,
        {"candidate_name": "Asha Rao", "designation": "Audit Associate"},
        allowed_fields={"candidate_name", "designation"},
    )
    before = leftover_dirs()
    started = time.monotonic()
    pdf = docx_to_pdf(docx, timeout=REAL_TIMEOUT)
    seconds = time.monotonic() - started
    assert is_valid_pdf(pdf) and pdf_page_count(pdf) == 1
    text = " ".join(pdf_text(pdf))
    assert "Dear Asha Rao" in text and "Audit Associate" in text
    assert leftover_dirs() == before
    print(f"u14 real conversion took {seconds:.1f}s")  # noqa: T201
    assert docx_text(docx)


@pytest.mark.libreoffice
def test_real_timeout_stops_libreoffice():
    before = leftover_dirs()
    with pytest.raises(convert.PdfConversionFailed):
        docx_to_pdf(h.make_docx(["slow"]), timeout=1)
    assert leftover_dirs() == before
    if sys.platform == "win32":
        # Only the soffice processes of THIS test's own temp directories count: other worktrees
        # convert in parallel on this machine, and their processes are none of this test's business.
        own = {Path(p).name for p in _CREATED}
        assert own, "the test created no temp directory"
        out = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name like 'soffice%'\" | "
                "ForEach-Object { $_.CommandLine }",
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        mine = [line for line in out.splitlines() if any(name in line for name in own)]
        assert mine == []

"""Vulnerable and outdated components, supply chain (U31). Rows: WEB21-A06, WEB25-A03.

Tests here read the repository: pins, lockfiles and the vulnerable SheetJS 0.18.5 are refused. The
scanners themselves (pip-audit, npm audit, gitleaks) belong to U32; their result is read from
``security/reports/tools-summary.json`` when U32 has written it, and the test is skipped with a reason
(``pending U32``) when it has not.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]  # the worktree root
SERVER = REPO / "server"
CLIENT = REPO / "client"
SUMMARY = REPO / "security" / "reports" / "tools-summary.json"  # written by U32 in the repo
PIN = re.compile(r"^[A-Za-z0-9_.\-\[\]]+==[0-9][0-9A-Za-z.+\-]*\s*(;.*)?$")


def _requirement_lines(path: Path) -> list[str]:
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-")):
            continue
        out.append(line)
    return out


@pytest.mark.parametrize(
    "name", ["requirements.txt", "requirements-dev.txt", "requirements-beat.txt"]
)
def test_a06_python_requirements_are_exact_pins(name):
    lines = _requirement_lines(SERVER / name)
    assert lines, f"{name} has no requirements"
    loose = [line for line in lines if not PIN.match(line)]
    assert not loose, f"not an exact pin: {loose}"


def test_a06_python_lockfile_style_pins_cover_the_runtime_set():
    """Every runtime requirement line is pinned; the set is not empty and has no ranges."""
    lines = _requirement_lines(SERVER / "requirements.txt")
    assert len(lines) >= 10
    assert all(">=" not in line and "~=" not in line and "<" not in line for line in lines)


def test_a06_beat_pin_is_apart_and_its_dependencies_are_pinned_in_the_runtime_set():
    """django-celery-beat's metadata caps Django below 6.1, so it is installed with --no-deps from its
    own file (U40); the packages it needs must therefore be pinned in requirements.txt."""
    runtime = {
        line.split("==")[0].lower() for line in _requirement_lines(SERVER / "requirements.txt")
    }
    assert "django-celery-beat" not in runtime
    beat = _requirement_lines(SERVER / "requirements-beat.txt")
    assert len(beat) == 1 and beat[0].lower().startswith("django-celery-beat==")
    assert {
        "django-timezone-field",
        "python-crontab",
        "cron-descriptor",
        "tzdata",
        "celery",
    } <= runtime


def test_a06_client_lockfile_is_committed():
    assert (CLIENT / "package-lock.json").is_file(), "client/package-lock.json must be committed"


def test_a06_every_runtime_dependency_is_in_the_lockfile():
    pkg = json.loads((CLIENT / "package.json").read_text(encoding="utf-8"))
    deps = pkg.get("dependencies", {})
    assert deps, "no runtime dependencies found"
    lock = json.loads((CLIENT / "package-lock.json").read_text(encoding="utf-8"))
    locked = lock.get("packages", {})
    missing = [k for k in deps if f"node_modules/{k}" not in locked]
    assert not missing, f"runtime dependencies absent from the lockfile: {missing}"


def test_v16_tiptap_packages_are_one_exact_pin_and_mit_in_the_lockfile():
    """SEC-V16-07: the rich-text editor packages are pinned (no ^ or ~), share one version and are MIT."""
    deps = json.loads((CLIENT / "package.json").read_text(encoding="utf-8"))["dependencies"]
    direct = {k: v for k, v in deps.items() if k.startswith("@tiptap/")}
    assert direct, "no @tiptap packages in package.json"
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", v) for v in direct.values()), direct
    assert len(set(direct.values())) == 1, direct
    lock = json.loads((CLIENT / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    locked = {k: v for k, v in lock.items() if k.startswith("node_modules/@tiptap/")}
    assert set(direct.values()) == {v["version"] for v in locked.values()}
    assert {v.get("license") for v in locked.values()} == {"MIT"}


def test_a06_sheetjs_is_the_official_tarball_not_the_vulnerable_npm_release():
    """WEB21-A06 control: SheetJS 0.18.5 from npm is vulnerable; the official tarball is used."""
    text = (CLIENT / "package.json").read_text(encoding="utf-8")
    assert '"0.18.5"' not in text
    assert "cdn.sheetjs.com" in text


def _summary() -> list[dict]:
    if not SUMMARY.is_file():
        pytest.skip("pending U32: security/reports/tools-summary.json is not written yet")
    return json.loads(SUMMARY.read_text(encoding="utf-8"))


def _entries(prefix: str) -> list[dict]:
    found = [t for t in _summary() if str(t.get("tool", "")).lower().startswith(prefix)]
    if not found:
        pytest.skip(f"pending U32: no {prefix} entry in the summary")
    return found


def test_a06_pip_audit_is_clean_in_the_u32_summary():
    for entry in _entries("pip-audit"):
        assert entry["result"] == "pass", entry
        assert entry.get("high", 0) == entry.get("medium", 0) == entry.get("low", 0) == 0, entry


def test_a06_npm_audit_is_clean_in_the_u32_summary():
    """Production dependency trees: no finding at all. Full trees (dev tools): nothing above low,
    and any low is an accepted risk recorded in triage.md."""
    for entry in _entries("npm audit"):
        assert entry["result"] == "pass", entry
        assert entry.get("high", 0) == 0 and entry.get("medium", 0) == 0, entry
        if "prod" in entry["tool"]:
            assert entry.get("low", 0) == 0, entry


def test_a03_gitleaks_found_no_secret_in_the_u32_summary():
    for entry in _entries("gitleaks"):
        assert entry["result"] == "pass", entry
        assert entry.get("high", 0) == entry.get("medium", 0) == entry.get("low", 0) == 0, entry


def test_a03_dependency_versions_are_recorded_in_the_pins():
    """Django is at a supported 6.1 line in the pins (the release gate reads the same file)."""
    django = [
        line
        for line in _requirement_lines(SERVER / "requirements.txt")
        if line.lower().startswith("django==")
    ]
    assert django and django[0].split("==")[1].startswith("6.1")

"""Environment access (CONTRACTS section 4.1).

The loader reads ``HRMS_ENV_FILE`` if set, else ``<root>/.env`` where root is the parent of
``server/`` (the repo or worktree root). Real process environment variables win over the file.
"""

from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

SERVER_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = SERVER_DIR.parent

_loaded = False


def env_file_path() -> Path:
    custom = os.environ.get("HRMS_ENV_FILE")
    return Path(custom) if custom else ROOT_DIR / ".env"


def load_env() -> None:
    """Load the .env file once. A missing file is fine when variables come from the process."""
    global _loaded
    if _loaded:
        return
    path = env_file_path()
    if path.is_file():
        load_dotenv(path, override=False)
    _loaded = True


def env_required(name: str) -> str:
    load_env()
    value = os.environ.get(name, "")
    if value == "":
        raise ImproperlyConfigured(f"{name} is not set — copy .env.example")
    return value


def env_optional(name: str, default: str = "") -> str:
    load_env()
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    raw = env_optional(name, "")
    if raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    raw = env_optional(name, "")
    if raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer") from exc


def env_list(name: str, default: str = "") -> list[str]:
    raw = env_optional(name, default)
    return [part.strip() for part in raw.split(",") if part.strip()]

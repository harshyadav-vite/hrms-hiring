"""Input rules for company settings: domains, browser origins, brand tokens (C09, AS-17, AS-28)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from django.conf import settings

from core.errors import ValidationFailed

MAX_DOMAINS = 20
MAX_ORIGINS = 50

# One DNS label: letters, digits, hyphen inside; the last label (TLD) is letters (or punycode).
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
DOMAIN_RE = re.compile(rf"^(?:{_LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})$")
CODE_RE = re.compile(r"^[A-Z0-9]{2,16}$")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Fonts a company may pick for its public pages and letters (AS-17 default pair first).
ALLOWED_FONTS = (
    "Cormorant Garamond",
    "Inter",
    "Playfair Display",
    "Merriweather",
    "Lato",
    "Roboto",
    "Open Sans",
    "Source Sans 3",
    "Georgia",
    "Arial",
)
BRAND_KEYS = ("primary", "accent", "headingFont", "bodyFont")
DEV_HOSTS = ("localhost", "127.0.0.1")


def bad(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={field: [message]})


def normalize_domain(raw: str, field: str = "domains") -> str:
    """Exact domain only: no wildcard, scheme, path, port or ``@`` (plan: subdomains refused)."""
    value = (raw or "").strip().lower()
    if not value:
        raise bad(field, "A domain cannot be empty.")
    if "*" in value:
        raise bad(field, f"'{raw}': wildcards are not allowed. List each domain exactly.")
    if not DOMAIN_RE.match(value):
        raise bad(field, f"'{raw}' is not a valid domain such as vdtc.co.in.")
    return value


def normalize_domains(raw_list) -> list[str]:
    seen: list[str] = []
    for raw in raw_list or []:
        domain = normalize_domain(raw)
        if domain not in seen:
            seen.append(domain)
    if len(seen) > MAX_DOMAINS:
        raise bad("domains", f"At most {MAX_DOMAINS} domains are allowed.")
    return sorted(seen)


def normalize_origin(raw: str, field: str = "origins") -> str:
    """``https://Example.com/`` -> ``https://example.com``. https only; in dev also
    ``http://localhost[:port]``. No path, query, credentials or wildcard."""
    value = (raw or "").strip()
    if not value:
        raise bad(field, "An origin cannot be empty.")
    if "*" in value:
        raise bad(field, f"'{raw}': wildcards are not allowed.")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise bad(field, f"'{raw}' is not a valid origin such as https://vdtc.co.in.") from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        raise bad(field, f"'{raw}' is not a valid origin such as https://vdtc.co.in.")
    if (
        parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
    ):
        raise bad(field, f"'{raw}': give only the origin (scheme, host and optional port).")
    dev_host = host in DEV_HOSTS
    if scheme == "http" and (settings.IS_PROD or not dev_host):
        raise bad(
            field,
            f"'{raw}': only https origins are allowed"
            + ("." if settings.IS_PROD else " (http is accepted for localhost in development)."),
        )
    if not dev_host and not DOMAIN_RE.match(host):
        raise bad(field, f"'{raw}' does not have a valid host name.")
    default_port = 443 if scheme == "https" else 80
    shown_port = "" if port in (None, default_port) else f":{port}"
    return f"{scheme}://{host}{shown_port}"


def normalize_origins(raw_list) -> list[str]:
    seen: list[str] = []
    for raw in raw_list or []:
        origin = normalize_origin(raw)
        if origin not in seen:
            seen.append(origin)
    if len(seen) > MAX_ORIGINS:
        raise bad("origins", f"At most {MAX_ORIGINS} origins are allowed.")
    return seen


def normalize_brand_tokens(current: dict, incoming: dict) -> dict:
    """Merge ``incoming`` over ``current``; colours are ``#RRGGBB``, fonts come from the list."""
    if not isinstance(incoming, dict):
        raise bad("brandTokens", "Brand settings must be an object.")
    unknown = sorted(set(incoming) - set(BRAND_KEYS))
    if unknown:
        raise bad("brandTokens", f"Unknown brand setting(s): {', '.join(unknown)}.")
    merged = dict(current or {})
    errors: dict[str, list[str]] = {}
    for key, value in incoming.items():
        if key in ("primary", "accent"):
            if not isinstance(value, str) or not HEX_RE.match(value.strip()):
                errors[f"brandTokens.{key}"] = ["Use a colour like #1B2A4A."]
                continue
            merged[key] = value.strip().upper()
        else:
            if value not in ALLOWED_FONTS:
                errors[f"brandTokens.{key}"] = [f"Choose one of: {', '.join(ALLOWED_FONTS)}."]
                continue
            merged[key] = value
    if errors:
        raise ValidationFailed("Please correct the brand settings.", field_errors=errors)
    return merged


def normalize_code(raw: str) -> str:
    value = (raw or "").strip().upper()
    if not CODE_RE.match(value):
        raise bad("code", "Use 2 to 16 letters or digits, for example VDTC.")
    return value


# --- a new company slug and code (U41) ---

# The slug is in every URL (/c/<slug>/..., /careers/<slug>/...) and is permanent, so it must never
# collide with a route of the app itself. Letters, digits and hyphens; starts with a letter, does
# not end with a hyphen, 2 to 49 characters.
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,47}[a-z0-9]$")
NEW_CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,15}$")
RESERVED_SLUGS = frozenset(
    {
        "account",
        "admin",
        "api",
        "apply",
        "assets",
        "c",
        "careers",
        "change-password",
        "companies",
        "company",
        "dev",
        "docs",
        "forgot-password",
        "health",
        "healthz",
        "help",
        "jobs",
        "login",
        "logout",
        "me",
        "new",
        "null",
        "print",
        "public",
        "readyz",
        "reset-password",
        "schema",
        "settings",
        "static",
        "status",
        "undefined",
        "www",
    }
)


def normalize_new_slug(raw) -> str:
    value = (raw or "").strip().lower() if isinstance(raw, str) else ""
    if not SLUG_RE.match(value):
        raise bad(
            "slug",
            "Use 2 to 49 lower-case letters, digits or hyphens, starting with a letter "
            "and not ending with a hyphen, for example newco.",
        )
    if value in RESERVED_SLUGS:
        raise bad("slug", f"'{value}' is reserved by the application. Choose another web address.")
    return value


def normalize_new_code(raw) -> str:
    value = (raw or "").strip().upper() if isinstance(raw, str) else ""
    if not NEW_CODE_RE.match(value):
        raise bad(
            "code", "Use 2 to 16 letters or digits, starting with a letter, for example NEWCO."
        )
    return value

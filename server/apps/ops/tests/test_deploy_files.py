"""Static checks of the deployment files (Docker is not available on the build PC).

The compose files are parsed as YAML and checked for the rules that matter in production: one beat,
migrations only in the one-shot service, port 8000 never published, no documents volume, no secret
written into a tracked file. deploy.sh and the entrypoint are syntax-checked with Git Bash.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
PROD = ROOT / "docker-compose.prod.yml"
DEV = ROOT / "docker-compose.yml"


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def command_text(service: dict) -> str:
    cmd = service.get("command", [])
    return " ".join(cmd) if isinstance(cmd, list) else str(cmd)


@pytest.mark.parametrize("path", [PROD, DEV], ids=["prod", "dev"])
def test_compose_parses_with_required_services(path):
    services = load(path)["services"]
    required = {"db", "redis", "api", "worker", "beat"}
    assert required <= set(services)
    assert services["db"]["image"].startswith("postgres:18")


@pytest.mark.parametrize("path", [PROD, DEV], ids=["prod", "dev"])
def test_exactly_one_beat(path):
    services = load(path)["services"]
    beats = [n for n, s in services.items() if "beat" in command_text(s).split()]
    assert beats == ["beat"]
    assert "replicas" not in str(services["beat"].get("deploy", {}))
    assert "scale" not in services["beat"]


def test_prod_migrations_only_in_one_shot_service():
    services = load(PROD)["services"]
    assert "migrate" in command_text(services["migrate"])
    assert services["migrate"]["restart"] == "no"
    for name, service in services.items():
        if name != "migrate":
            assert "migrate" not in command_text(service), name
    assert services["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert services["worker"]["depends_on"]["migrate"]["condition"] == (
        "service_completed_successfully"
    )


def test_prod_worker_listens_to_all_queues():
    text = command_text(load(PROD)["services"]["worker"])
    assert "-Q default,heavy,beat" in text


def test_prod_beat_uses_database_scheduler():
    text = command_text(load(PROD)["services"]["beat"])
    assert "django_celery_beat.schedulers:DatabaseScheduler" in text


def test_prod_port_8000_is_not_published():
    services = load(PROD)["services"]
    for name, service in services.items():
        for port in service.get("ports", []):
            assert "8000" not in str(port), f"{name} publishes {port}"
    assert "8000" in [str(p) for p in services["api"]["expose"]]
    assert [str(p) for p in services["web"]["ports"]] == ["80:80", "443:443"]
    assert "ports" not in services["db"] and "ports" not in services["redis"]


def test_prod_has_no_documents_volume_and_has_backups_mount():
    data = load(PROD)
    assert set(data["volumes"]) == {"pgdata"}  # files live in PostgreSQL (L01)
    text = PROD.read_text(encoding="utf-8")
    assert "/data/documents" not in text
    assert ":/backups" in text
    assert "prometheus" not in text.lower() and "glitchtip" not in text.lower()


def test_prod_forces_prod_settings_and_container_tool_paths():
    env = load(PROD)["x-app"]["environment"]
    assert env["DJANGO_SETTINGS_MODULE"] == "config.settings.prod"
    assert env["SOFFICE_PATH"] == "/usr/bin/soffice"
    assert env["BACKUP_DIR"] == "/backups"


def test_redis_is_broker_only_and_database_gets_no_app_secrets():
    services = load(PROD)["services"]
    assert "env_file" not in services["db"] and "env_file" not in services["redis"]
    assert set(services["db"]["environment"]) == {"POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"}


@pytest.mark.parametrize("path", [PROD, DEV, ROOT / ".env.prod.example"], ids=lambda p: p.name)
def test_no_secret_values_in_tracked_deploy_files(path):
    text = path.read_text(encoding="utf-8")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        if re.search(r"(SECRET|PASSWORD|PASSPHRASE|KEY)", key) and not key.endswith(("_PATH", "_PREFIX")):
            assert value == "" or value.startswith("$"), f"{path.name}: {key} has a value"
    assert not re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY", text)


def test_env_prod_example_has_every_contract_key_and_safe_prod_values():
    keys = {}
    for line in (ROOT / ".env.prod.example").read_text(encoding="utf-8").splitlines():
        if re.match(r"^[A-Z][A-Z0-9_]*=", line):
            key, _, value = line.partition("=")
            keys[key] = re.split(r"\s+#", value, maxsplit=1)[0].strip()
    contract = (
        "ENVIRONMENT DJANGO_SECRET_KEY DEBUG ALLOWED_HOSTS PUBLIC_URL DB_HOST DB_PORT DB_NAME DB_USER "
        "DB_PASSWORD CELERY_BROKER_URL CELERY_KEY_PREFIX ENCRYPTION_KEYS HMAC_KEY JWT_SIGNING_KEY "
        "ACCESS_TOKEN_MINUTES SESSION_MAX_HOURS SESSION_IDLE_MINUTES SESSION_IDLE_WARNING_SECONDS "
        "LOGIN_MAX_FAILS LOGIN_WINDOW_MINUTES LOCKOUT_MINUTES LOG_LEVEL LOG_FORMAT LOG_FILE_DIR "
        "LOG_RETENTION_DAYS MAIL_TRANSPORT MAIL_FILE_DIR DEV_MAIL_REDIRECT_TO DEV_EXTRA_SENDER_DOMAINS "
        "SOFFICE_PATH PG_DUMP_PATH PG_RESTORE_PATH BACKUP_DIR BACKUP_RETENTION_DAYS "
        "BACKUP_ENCRYPTION_PASSPHRASE CLAMAV_ENABLED CLAMAV_HOST TECHNICAL_ADMIN_EMAIL "
        "TECHNICAL_ADMIN_NAME TECHNICAL_ADMIN_INITIAL_PASSWORD BROWSER_ORIGIN_GUARD "
        "BROWSER_GUARD_BYPASS_SECRET TRUSTED_PROXY_COUNT CORS_ALLOWED_ORIGINS AUTH_COOKIE_SECURE "
        "COOKIE_ORIGIN_CHECK ALLOW_PRIVATE_MAIL_HOSTS DJANGO_PORT VITE_PORT APP_VERSION"
    ).split()
    assert [k for k in contract if k not in keys] == []
    assert keys["ENVIRONMENT"] == "prod"
    assert keys["DEBUG"] == "false"
    assert keys["PUBLIC_URL"] == "https://hrms.vdtc.co.in"
    assert int(keys["TRUSTED_PROXY_COUNT"]) >= 1
    assert keys["MAIL_TRANSPORT"] == "smtp"
    assert keys["DB_USER"] == "postgres"
    assert keys["CELERY_BROKER_URL"].startswith("redis://redis:")
    assert keys["DEV_MAIL_REDIRECT_TO"] == "" and keys["DEV_EXTRA_SENDER_DOMAINS"] == ""
    assert keys["BACKUP_RETENTION_DAYS"] == "30"


def test_server_dockerfile_has_what_the_app_needs():
    text = (ROOT / "docker" / "Dockerfile.server").read_text(encoding="utf-8")
    assert text.count("\nFROM ") + text.startswith("FROM ") >= 3  # multi-stage
    assert "useradd -m -u 10001 app" in text and "\nUSER app" in text
    for needle in (
        "libreoffice-writer-nogui",
        "fonts-dejavu",
        "fonts-crosextra-carlito",
        "fonts-crosextra-caladea",
        "SOFFICE_PATH=/usr/bin/soffice",
        "postgresql-client-18",
        "HEALTHCHECK",
        "/healthz",
        "uvicorn.workers.UvicornWorker",
        "cormorant-garamond",
        "inter",
    ):
        assert needle in text, needle
    assert "--access-logfile" not in text.replace("No --access-logfile", "")  # query strings = PII


def test_nginx_has_tls_security_headers_and_limits():
    conf = (ROOT / "docker" / "nginx.conf").read_text(encoding="utf-8")
    headers = (ROOT / "docker" / "nginx-security-headers.conf").read_text(encoding="utf-8")
    assert "server_name hrms.vdtc.co.in" in conf
    assert "ssl_protocols TLSv1.2 TLSv1.3" in conf
    assert "client_max_body_size 12m" in conf
    assert "try_files $uri /index.html" in conf  # SPA fallback
    assert "proxy_pass http://hrms_api" in conf
    assert "$proxy_add_x_forwarded_for" in conf
    log_format = conf[conf.index("log_format hrms_json") : conf.index("access_log /dev/stdout")]
    assert "$request_uri" not in log_format and "$args" not in log_format  # no query in logs
    for needle in (
        "Strict-Transport-Security",
        "X-Frame-Options \"DENY\"",
        "X-Content-Type-Options \"nosniff\"",
        "Referrer-Policy",
        "default-src 'self'",
        "worker-src 'self' blob:",
        "img-src 'self' data: blob:",
        "style-src 'self' 'unsafe-inline'",
        "frame-ancestors 'none'",
    ):
        assert needle in headers, needle
    assert "script-src 'self';" in headers and "'unsafe-eval'" not in headers


def test_entrypoint_does_not_migrate():
    text = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "migrate" not in code
    assert "exec \"$@\"" in text


def test_deploy_sh_steps_in_order():
    text = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    order = [
        "==> Backing up",
        '"${COMPOSE[@]}" build',
        '"${COMPOSE[@]}" run --rm migrate',
        "run_manage createcachetable",
        "run_manage sync_beat_schedules",
        "run_manage seed_companies",
        "run_manage bootstrap_technical_admin",
        '"${COMPOSE[@]}" up -d --remove-orphans',
        "http://127.0.0.1:8000/readyz",
    ]
    positions = [text.index(item) for item in order]
    assert positions == sorted(positions)
    assert "TRUSTED_PROXY_COUNT" in text and "8000" in text


def _bash() -> str | None:
    for candidate in (
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


@pytest.mark.skipif(_bash() is None, reason="bash (Git Bash) not available")
@pytest.mark.parametrize(
    "rel", ["deploy.sh", "docker/entrypoint.sh", "scripts/backup.sh", "scripts/restore.sh"]
)
def test_shell_scripts_have_valid_syntax(rel):
    result = subprocess.run(
        [_bash(), "-n", str(ROOT / rel).replace("\\", "/")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr

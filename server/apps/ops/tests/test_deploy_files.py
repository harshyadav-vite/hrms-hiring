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
    assert [str(p) for p in services["web"]["ports"]] == ["80:8080", "443:8443"]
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
        "==> Preflight",
        '"${COMPOSE[@]}" build',
        '"${COMPOSE[@]}" up -d --wait db redis',
        "==> Backing up the database before migrating",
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


def test_deploy_sh_rollback_uses_existing_images_or_the_matching_checkout():
    text = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    header = text[: text.index("set -euo pipefail")]
    assert "ROLL BACK" in header and "no build" in header and "never names other code" in header
    assert 'image_exists "hrms-server:$TAG" && image_exists "hrms-client:$TAG"' in text
    assert "BUILD=0" in text and "git checkout $TAG" in text
    # a ref that is not the checked-out commit is refused, never built from the wrong code
    assert 'die "no images for' in text and 'ref_sha" != "$head_sha"' in text


def test_deploy_sh_backs_up_before_migrating_and_refuses_to_migrate_on_failure():
    text = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    backup = text.index("worker python manage.py backup_now")
    migrate = text.index('"${COMPOSE[@]}" run --rm migrate')
    assert backup < migrate
    assert "pre-migration backup failed; nothing was migrated" in text
    assert "core_jobrun" in text  # skipped only when the database holds no data yet


def test_images_are_pinned_by_digest_and_fonts_by_exact_version():
    digest = re.compile(r"@sha256:[0-9a-f]{64}")
    for rel in ("docker/Dockerfile.server", "docker/Dockerfile.client"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("FROM ") and not re.match(r"FROM (base|builder) ", line):
                assert digest.search(line), f"{rel}: {line}"
    for path in (PROD, DEV):
        for name, service in load(path)["services"].items():
            image = service.get("image", "")
            if name in ("db", "redis"):
                assert digest.search(image), f"{path.name}: {name} {image}"
    server = (ROOT / "docker" / "Dockerfile.server").read_text(encoding="utf-8")
    assert "@fontsource/inter@5.3.0" in server and "@fontsource/cormorant-garamond@5.3.0" in server
    assert "B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8" in server  # PGDG key fingerprint check


def test_beat_and_migrate_do_not_inherit_the_http_healthcheck():
    for path in (PROD, DEV):
        services = load(path)["services"]
        assert services["beat"]["healthcheck"] == {"disable": True}
        if "migrate" in services:
            assert services["migrate"]["healthcheck"] == {"disable": True}
    assert load(PROD)["services"]["worker"]["healthcheck"]["test"][1].startswith("celery")


def test_prod_services_are_hardened_with_documented_exceptions():
    services = load(PROD)["services"]
    for name, service in services.items():
        assert service["security_opt"] == ["no-new-privileges:true"], name
        assert service["cap_drop"] == ["ALL"], name
        assert service["logging"]["options"]["max-size"] == "20m", name  # incl. redis
    assert set(services["db"]["cap_add"]) == {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}
    assert "cap_add" not in services["web"]  # nginx runs unprivileged on 8080/8443 (BUG-U31-01)
    for name in ("api", "worker", "beat", "migrate", "redis"):
        assert "cap_add" not in services[name], name
    assert "Exceptions" in PROD.read_text(encoding="utf-8")


def test_backups_volume_only_in_worker_and_read_only_in_api():
    services = load(PROD)["services"]
    mounts = {n: [v for v in s.get("volumes", []) if ":/backups" in v] for n, s in services.items()}
    assert [v.endswith(":/backups") for v in mounts["worker"]] == [True]
    assert [v.endswith(":/backups:ro") for v in mounts["api"]] == [True]
    for name in ("beat", "migrate", "web", "db", "redis"):
        assert mounts[name] == [], name


def test_nginx_tls_hardening():
    conf = (ROOT / "docker" / "nginx.conf").read_text(encoding="utf-8")
    assert "ssl_reject_handshake on" in conf
    catch_all = conf[conf.index("server_name _;") : conf.index("server_name hrms.vdtc.co.in;", conf.index("server_name _;"))]
    assert "ssl_certificate" not in catch_all and "return 444" not in catch_all
    assert "ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256" in conf
    assert "ECDHE-RSA-CHACHA20-POLY1305" in conf and "ssl_prefer_server_ciphers off" in conf
    assert "ssl_stapling on" in conf and "ssl_stapling_verify on" in conf
    api_block = conf[conf.index("location /api/ {") : conf.index("location = /healthz")]
    assert "gzip off" in api_block
    assert re.search(r"CBC|RC4|3DES|MD5", conf.split("ssl_ciphers", 1)[1].split(";", 1)[0]) is None


def test_dockerignore_keeps_every_env_file_out_but_the_examples():
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "**/.env*" in lines and "!.env.example" in lines and "!.env.prod.example" in lines


def test_env_example_tells_operators_to_single_quote_secrets():
    text = (ROOT / ".env.prod.example").read_text(encoding="utf-8")
    assert "SINGLE quotes" in text and "KEY='value'" in text


def test_backup_staleness_threshold_is_the_same_in_code_and_adr():
    import datetime as dt

    from apps.ops import selectors

    assert selectors.BACKUP_STALE_AFTER == dt.timedelta(hours=26)
    adr = (ROOT.parents[1] / "hrms-docs" / "adr" / "ADR-U10-01-backup-via-celery.md")
    if adr.exists():  # the ADR lives outside the repository (ROOT\hrms-docs in the full checkout)
        assert "26 hours" in adr.read_text(encoding="utf-8")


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
    "rel",
    [
        "deploy.sh",
        "docker/entrypoint.sh",
        "scripts/backup.sh",
        "scripts/restore.sh",
        "scripts/certbot-deploy-hook.sh",
    ],
)
def test_shell_scripts_have_valid_syntax(rel):
    result = subprocess.run(
        [_bash(), "-n", str(ROOT / rel).replace("\\", "/")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_deploy_checks_that_nginx_can_read_the_private_key_and_a_certbot_hook_exists():
    """M4: nginx runs as uid 101, certbot keys are root 0600: deploy.sh checks, the hook fixes."""
    deploy = (ROOT / "deploy.sh").read_text(encoding="utf-8")
    assert "NGINX_UID=101" in deploy and "nginx_can_read" in deploy
    assert deploy.index("nginx_can_read \"$certs/privkey.pem\"") < deploy.index("==> Building images")
    assert "chgrp" in deploy and "chmod 640" in deploy
    hook = (ROOT / "scripts" / "certbot-deploy-hook.sh").read_text(encoding="utf-8")
    assert "RENEWED_LINEAGE" in hook and "-g \"$NGINX_GID\"" in hook and "0640" in hook
    assert "nginx -s reload" in hook and "NGINX_GID=101" in hook
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "certbot-deploy-hook.sh" in readme and "--deploy-hook" in readme


def test_client_image_runs_nginx_as_a_non_root_user_on_high_ports():
    """BUG-U31-01: the web image has a USER line, listens above 1024 and keeps its pid in /tmp."""
    docker = (ROOT / "docker" / "Dockerfile.client").read_text(encoding="utf-8")
    conf = (ROOT / "docker" / "nginx.conf").read_text(encoding="utf-8")
    runtime = docker.rsplit("FROM ", 1)[1]
    users = [line.split()[1] for line in runtime.splitlines() if line.startswith("USER ")]
    assert users and users[-1] == "nginx"
    assert "/tmp/nginx.pid" in runtime and "/^user /d" in runtime
    assert "http://127.0.0.1:8081/nginx-health" in runtime
    ports = [int(p) for p in re.findall(r"^\s*listen\s+(\d+)", conf, re.MULTILINE)]
    assert ports and all(p >= 1024 for p in ports), ports
    assert "absolute_redirect off;" in conf  # no container port in a redirect Location (L7)
    web = load(PROD)["services"]["web"]
    assert web["cap_drop"] == ["ALL"] and "cap_add" not in web
    assert [str(p) for p in web["ports"]] == ["80:8080", "443:8443"]

"""U32 C2: sign the demo HR admin in to the localhost dev API and print the access token on stdout.

A fresh random password is set in the hrms_u32 database for this HR admin on every run, so no
password is written to disk. Only the token is printed (the caller keeps it in an environment
variable for the ZAP replacer rule). Refuses any host other than localhost.

Usage: python -I security/zap/fetch_token.py http://localhost:8132
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import urllib.parse
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parents[2] / "server"
sys.path.insert(0, str(SERVER))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from apps.accounts.models import User  # noqa: E402

HR_EMAIL = "hr.u32@vdtc.co.in"


def main() -> None:
    base = sys.argv[1].rstrip("/")
    if urllib.parse.urlparse(base).hostname not in {"localhost", "127.0.0.1"}:
        raise SystemExit("localhost only")
    user = User.objects.get(email=HR_EMAIL)
    password = secrets.token_urlsafe(24) + "Aa1!"
    user.set_password(password)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password"])
    body = json.dumps({"email": HR_EMAIL, "password": password}).encode("utf-8")
    req = urllib.request.Request(f"{base}/api/v1/auth/login", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (localhost only)
        payload = json.loads(resp.read().decode("utf-8"))
    token = payload.get("accessToken") or payload.get("access_token")
    if not token:
        raise SystemExit("login did not return an access token")
    sys.stdout.write(token)


if __name__ == "__main__":
    main()

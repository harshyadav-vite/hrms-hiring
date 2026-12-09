"""C2 cryptographic failures (U31). Rows: WEB21-A02, WEB25-A04.

Encrypted columns are ciphertext in the database, secrets are write-only, passwords use Argon2id,
tokens and codes are stored as hashes, MultiFernet decrypts with an old key after rotation, and keyed
hashes (HMAC) are not plain SHA-256 (U25 follow-up: idempotency fingerprint is keyed).
"""

from __future__ import annotations

import base64
import hashlib
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.db import connection
from django.http import QueryDict

from core import crypto, idempotency

pytestmark = pytest.mark.django_db

SMTP_SECRET = "Smtp-Sekret-Value-4711"
SALARY = "750000"


def _raw_column(model, pk, column: str) -> bytes | str | None:
    """The stored bytes of one column, read with raw SQL (bypasses the field's decryption)."""
    table = model._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column} FROM {table} WHERE id = %s", [pk])  # noqa: S608 - table/column from model meta
        row = cursor.fetchone()
    assert row is not None
    return row[0]


def _as_bytes(value) -> bytes:
    if isinstance(value, memoryview):
        return bytes(value)
    if isinstance(value, str):
        return value.encode()
    return bytes(value or b"")


ARGON2 = "django.contrib.auth.hashers.Argon2PasswordHasher"


def _base_hashers() -> list[str]:
    """The production hasher list (base settings). The test settings use MD5 for speed only."""
    from config.settings import base

    return list(base.PASSWORD_HASHERS)


def test_a02_argon2id_is_the_first_password_hasher_in_base_settings():
    assert _base_hashers()[0] == ARGON2


def test_a02_new_password_is_stored_as_argon2id_with_the_production_hashers(settings, make_user, company):
    settings.PASSWORD_HASHERS = _base_hashers()  # setting_changed resets Django's hasher cache
    user = make_user(company=company, roles=["recruiter"])
    user.set_password("Correct-Horse-Battery-9")
    user.save()
    user.refresh_from_db()
    assert user.password.startswith("argon2"), user.password[:12]
    assert "Correct-Horse-Battery-9" not in user.password


def test_a02_smtp_password_is_ciphertext_in_the_database(company):
    from apps.companies.models import SmtpConfig

    cfg = SmtpConfig.objects.create(
        company=company,
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_security="starttls",
        imap_host="imap.example.test",
        imap_port=993,
        imap_security="ssl",
        smtp_password=SMTP_SECRET,
    )
    stored = _as_bytes(_raw_column(SmtpConfig, cfg.pk, "smtp_password"))
    assert stored, "the secret must be stored"
    assert SMTP_SECRET.encode() not in stored
    cfg.refresh_from_db()
    assert cfg.smtp_password == SMTP_SECRET  # the app still reads it back through the field


def test_a02_negotiated_salary_is_ciphertext_in_the_database(company):
    from apps.interviews.factories import NegotiatedSalaryFactory
    from apps.interviews.models import NegotiatedSalary

    row = NegotiatedSalaryFactory(amount_enc=SALARY, note_enc="Confidential note text")
    stored = _as_bytes(_raw_column(NegotiatedSalary, row.pk, "amount_enc"))
    assert SALARY.encode() not in stored
    assert b"Confidential note text" not in _as_bytes(_raw_column(NegotiatedSalary, row.pk, "note_enc"))


def test_a02_the_secret_is_never_returned_by_get(api, tech_admin, company):
    """Write-only secrets: the SMTP GET (technical admin) never echoes the password (also W1)."""
    from apps.companies.models import SmtpConfig

    SmtpConfig.objects.create(
        company=company,
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_security="starttls",
        imap_host="imap.example.test",
        imap_port=993,
        imap_security="ssl",
        smtp_password=SMTP_SECRET,
    )
    resp = api(tech_admin).get(f"/api/v1/c/{company.slug}/smtp")
    assert resp.status_code == 200, resp.status_code
    assert SMTP_SECRET not in resp.content.decode()
    assert "smtpPassword" not in resp.json()


def test_a02_multifernet_decrypts_with_the_old_key_after_rotation(settings):
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    token = Fernet(old.encode()).encrypt(b"rotated-secret")

    settings.ENCRYPTION_KEYS = [new, old]  # newest first: encrypts with new, reads old
    assert crypto.decrypt(token) == b"rotated-secret"

    settings.ENCRYPTION_KEYS = [new]  # the old key removed: the old data is unreadable
    with pytest.raises(InvalidToken):
        crypto.decrypt(token)


def test_a02_keyed_hash_depends_on_the_key_and_is_not_plain_sha256(settings):
    value = "123456"
    digest = crypto.keyed_hash(value, purpose="otp")
    assert digest != hashlib.sha256(value.encode()).hexdigest()
    assert digest != crypto.keyed_hash(value, purpose="email")  # purposes are separated
    settings.HMAC_KEY = base64.urlsafe_b64encode(b"x" * 32).decode()
    assert crypto.keyed_hash(value, purpose="otp") != digest


def test_a02_token_hash_is_not_the_raw_token():
    raw = crypto.new_token()
    hashed = crypto.token_hash(raw)
    assert hashed != raw
    assert len(hashed) == 64


def test_a02_idempotency_fingerprint_is_keyed(settings):
    """U25 follow-up: the stored fingerprint is an HMAC, so a DB reader cannot test guesses."""
    request = SimpleNamespace(
        method="POST",
        path="/api/v1/c/x/things",
        query_params=QueryDict(""),
        data={"amount": "750000"},
        FILES={},
    )
    first = idempotency.request_fingerprint(request)
    guessed = hashlib.sha256(
        b'{"body":{"amount":"750000"},"files":[],"m":"POST","p":"/api/v1/c/x/things","q":[]}'
    ).hexdigest()
    assert first != guessed
    settings.HMAC_KEY = base64.urlsafe_b64encode(b"y" * 32).decode()
    assert idempotency.request_fingerprint(request) != first


def test_a02_otp_code_is_stored_only_as_a_hash(anon_api, company, monkeypatch):
    """The OTP row holds a keyed hash of the code, never the 6-digit code itself."""
    from apps.candidates.models import EmailOtp
    from apps.forms.factories import ensure_form_version
    from apps.jobs.factories import JobPostFactory

    seen: list[str] = []
    from apps.candidates.services import otp

    real = otp.send_email

    def spy(**kwargs):
        seen.append(kwargs["context"]["code"])
        return real(**kwargs)

    monkeypatch.setattr(otp, "send_email", spy)
    job = JobPostFactory(company=company, state="published", visibility="public")
    ensure_form_version(job)
    resp = anon_api.post(
        "/api/v1/public/otp/send",
        {"purpose": "apply", "email": "otp.hash@example.test", "jobId": str(job.pk)},
        format="json",
    )
    assert resp.status_code in (200, 202), resp.status_code
    assert seen, "the code was sent"
    row = EmailOtp.objects.order_by("-id").first()
    assert row is not None
    values = [str(getattr(row, f.attname, "")) for f in row._meta.concrete_fields]
    assert seen[-1] not in values
    assert row.code_hash != seen[-1]

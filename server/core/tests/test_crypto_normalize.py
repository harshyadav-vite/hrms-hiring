import base64
import io

import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.core.management import call_command
from django.db import connection

from core import crypto
from core.crypto import keyed_hash
from core.errors import ValidationFailed
from core.masking import mask_email, mask_name, mask_phone
from core.models import JobRun
from core.normalize import email_hash, normalize_email, normalize_phone, phone_hash
from core.testing.asserts import assert_masked_email, assert_masked_phone
from core.tests.models import Secret


def test_encrypt_round_trip_and_randomised():
    token = crypto.encrypt("hello ₹")
    assert crypto.decrypt(token) == "hello ₹".encode()
    assert crypto.encrypt("hello ₹") != token  # Fernet adds a fresh IV every time
    assert b"hello" not in token
    assert crypto.decrypt_json(crypto.encrypt_json({"a": [1, 2]})) == {"a": [1, 2]}


def test_tampered_token_is_refused():
    token = bytearray(crypto.encrypt("x"))
    token[-3] ^= 1
    with pytest.raises(InvalidToken):
        crypto.decrypt(bytes(token))


def test_rotation_with_two_keys(settings):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.ENCRYPTION_KEYS = [old]
    token_old = crypto.encrypt("secret")
    settings.ENCRYPTION_KEYS = [new, old]  # newest first
    assert crypto.decrypt(token_old) == b"secret"  # old data still readable
    token_new = crypto.encrypt("secret")
    settings.ENCRYPTION_KEYS = [new]
    assert crypto.decrypt(token_new) == b"secret"
    with pytest.raises(InvalidToken):
        crypto.decrypt(token_old)  # only after rotation may the old key be dropped


@pytest.mark.django_db
def test_rotate_encrypted_columns_command(settings):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.ENCRYPTION_KEYS = [old]
    a = Secret.objects.create(label="a", text="alpha", data={"k": 1})
    b = Secret.objects.create(label="b", text=None, data=None)
    settings.ENCRYPTION_KEYS = [new, old]
    out = io.StringIO()
    call_command("rotate_encrypted_columns", stdout=out)
    call_command("rotate_encrypted_columns", stdout=out)  # runs twice: harmless
    settings.ENCRYPTION_KEYS = [new]  # the old key is no longer needed
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.text == "alpha" and a.data == {"k": 1} and b.text is None and b.data is None
    runs = JobRun.objects.filter(name="core.rotate_encrypted_columns")
    assert runs.count() == 2 and set(runs.values_list("state", flat=True)) == {"ok"}
    assert runs.first().counts["core_tests.secret.text"] == 1


@pytest.mark.django_db
def test_encrypted_fields_store_ciphertext_only():
    row = Secret.objects.create(text="plain-value", data={"salary": 1})
    with connection.cursor() as cursor:
        cursor.execute("SELECT text, data FROM core_tests_secret WHERE id = %s", [row.id])
        raw_text, raw_data = cursor.fetchone()
    assert b"plain-value" not in bytes(raw_text) and b"salary" not in bytes(raw_data)
    assert Secret.objects.get(pk=row.pk).text == "plain-value"
    assert Secret.objects.get(pk=row.pk).data == {"salary": 1}
    assert crypto.EncryptedTextField.pii == "sensitive"


def test_keyed_hash_is_stable_and_purpose_separated():
    assert crypto.keyed_hash("a@b.c", purpose="email") == crypto.keyed_hash(
        "a@b.c", purpose="email"
    )
    assert crypto.keyed_hash("x", purpose="email") != crypto.keyed_hash("x", purpose="phone")
    assert len(crypto.keyed_hash("x", purpose="token")) == 64
    assert crypto.token_hash("abc") == crypto.keyed_hash("abc", purpose="token")


def test_keyed_hash_depends_on_the_key(settings):
    first = crypto.keyed_hash("x", purpose="otp")
    settings.HMAC_KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
    assert crypto.keyed_hash("x", purpose="otp") != first


def test_new_token_is_random_and_url_safe():
    a, b = crypto.new_token(), crypto.new_token()
    assert a != b and len(a) >= 43 and all(c.isalnum() or c in "-_" for c in a)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Ravi.Kumar@Gmail.COM ", "ravikumar@gmail.com"),
        ("ravi.kumar+jobs@gmail.com", "ravikumar@gmail.com"),
        ("ravi.kumar@googlemail.com", "ravikumar@gmail.com"),
        ("Ravi.Kumar+tag@Outlook.com", "ravi.kumar@outlook.com"),  # dots kept, tag dropped
        ("a+b+c@example.org", "a@example.org"),
        ("not-an-email", "not-an-email"),
    ],
)
def test_normalize_email(raw, expected):
    assert normalize_email(raw) == expected


def test_email_hash_ignores_gmail_tricks():
    assert email_hash("r.avi+x@gmail.com") == email_hash("ravi@googlemail.com")
    assert email_hash("a@x.com") != email_hash("b@x.com")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("98765 43210", "+919876543210"),
        ("+91 98765 43210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("+1 650 253 0000", "+16502530000"),
        ("+44 20 7946 0958", "+442079460958"),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("bad", ["", "12345", "abcdef", "+91 12345"])
def test_invalid_phone(bad):
    with pytest.raises(ValidationFailed) as caught:
        normalize_phone(bad)
    assert caught.value.code == "PHONE_INVALID"


def test_phone_hash_is_format_independent():
    assert phone_hash("98765 43210") == phone_hash("+91-9876543210")


def test_masked_forms_match_the_contract_examples():
    assert mask_email("ravi.kumar@gmail.com") == "ra****@gmail.com"
    assert mask_phone("+919876543210") == "+91 ••••• 43210"
    assert mask_phone("9876543210") == "+91 ••••• 43210"
    assert mask_name("Ravi Kumar") == "R*** K****"
    assert_masked_email(mask_email("ravi@x.com"))
    assert_masked_phone(mask_phone("+16502530000"))
    with pytest.raises(AssertionError):
        assert_masked_email("ravi@x.com")


# --- NFKC and IDNA (U15 review L3) ---


def _old_normalize_email(raw: str) -> str:
    """The function as it was before NFKC/IDNA: ASCII input must still give identical results."""
    value = (raw or "").strip().lower()
    local, sep, domain = value.rpartition("@")
    if not sep or not local or not domain:
        return value
    local = local.split("+", 1)[0]
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


@pytest.mark.parametrize(
    "raw",
    [
        "ravi.kumar@gmail.com",
        "  Ravi.Kumar+x@GoogleMail.com ",
        "a+b@example.org",
        "UPPER@Example.COM",
        "x@sub.domain.co.in",
        "x@xn--bcher-kva.de",  # already punycode: left alone
        "not-an-email",
        "@x.com",
        "a@",
        "",
        "a.b-c_d@mail-server.example",
    ],
)
def test_ascii_addresses_normalise_exactly_as_before(raw):
    assert normalize_email(raw) == _old_normalize_email(raw)
    assert email_hash(raw) == keyed_hash(_old_normalize_email(raw), purpose="email")


def test_an_idn_domain_and_its_punycode_are_one_address():
    assert normalize_email("a@bücher.de") == "a@xn--bcher-kva.de"
    assert email_hash("a@bücher.de") == email_hash("a@xn--bcher-kva.de")
    assert email_hash("a@BÜCHER.de") == email_hash("a@xn--bcher-kva.de")
    assert email_hash("Ａ@bücher.de") == email_hash("a@xn--bcher-kva.de")  # full-width A (NFKC)


def test_compatibility_forms_are_folded_before_hashing():
    assert normalize_email("ｒａｖｉ@ｅｘａｍｐｌｅ.com") == "ravi@example.com"
    assert email_hash("ℌavi@example.com") == email_hash("Havi@example.com")


@pytest.mark.parametrize("bad", ["a@bü..cher.de", "a@" + "ü" * 70 + ".de", "a@.ü.de"])
def test_an_invalid_idn_is_refused(bad):
    with pytest.raises(ValidationFailed) as refused:
        normalize_email(bad)
    assert refused.value.code == "VALIDATION_ERROR"

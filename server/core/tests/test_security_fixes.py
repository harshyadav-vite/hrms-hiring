"""Regression tests for the U01 security review (C9)."""

import base64
import datetime as dt
import io
import re
import time
import zipfile

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from openpyxl import Workbook

from core import crypto, importer
from core.errors import ValidationFailed
from core.event_partitions import ensure_partitions
from core.models import Event, ImportBatch

pytestmark = pytest.mark.django_db


# --- M1: a tiny file cannot make the importer read a million rows --------------------------------------------


def xlsx_bytes(rows):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def with_declared_dimension(data: bytes, ref: str) -> bytes:
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as src,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for item in src.infolist():
            content = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = content.decode()
                assert "<dimension" in text
                content = re.sub(
                    r'<dimension ref="[^"]*"', f'<dimension ref="{ref}"', text
                ).encode()
            dst.writestr(item, content)
    return out.getvalue()


def test_a_sheet_declaring_a_million_rows_is_read_quickly_and_correctly():
    small = xlsx_bytes([["Name", "Qty"], ["Bolt", 5], ["Nut", 7]])
    bomb = with_declared_dimension(small, "A1:XFD1048576")
    assert len(bomb) < 10_000
    started = time.monotonic()
    parsed = importer.parse_upload("w.xlsx", bomb)
    assert time.monotonic() - started < 5
    assert parsed["headers"] == ["Name", "Qty"]
    assert parsed["rows"] == [{"Name": "Bolt", "Qty": 5}, {"Name": "Nut", "Qty": 7}]


def test_columns_beyond_the_cap_are_ignored():
    wide = xlsx_bytes([[f"c{i}" for i in range(300)], list(range(300))])
    parsed = importer.parse_upload("w.xlsx", wide)
    assert len(parsed["headers"]) == importer.MAX_COLS == 200
    assert len(parsed["rows"][0]) == 200


def test_row_limit_is_enforced_while_reading_not_after():
    rows = [["Name"]] + [[f"n{i}"] for i in range(importer.MAX_ROWS + 50)]
    with pytest.raises(ValidationFailed) as caught:
        importer.parse_upload("w.xlsx", xlsx_bytes(rows))
    assert caught.value.code == "TOO_MANY_ROWS"
    exactly = xlsx_bytes([["Name"]] + [[f"n{i}"] for i in range(importer.MAX_ROWS)])
    assert len(importer.parse_upload("w.xlsx", exactly)["rows"]) == importer.MAX_ROWS


def test_csv_reading_is_bounded_too():
    lines = "Name\r\n" + "\r\n".join(f"n{i}" for i in range(importer.MAX_ROWS + 200))
    with pytest.raises(ValidationFailed):
        importer.parse_upload("w.csv", lines.encode())
    wide = ",".join(f"c{i}" for i in range(500)) + "\r\n" + ",".join(["x"] * 500)
    assert len(importer.parse_upload("w.csv", wide.encode())["headers"]) == 200


def workbook_with_member(name: str, content: bytes) -> bytes:
    """A real small workbook with one extra, highly compressible member added."""
    base = xlsx_bytes([["Name"], ["x"]])
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base)) as src,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr(name, content)
    return out.getvalue()


def test_a_deflate_bomb_in_shared_strings_is_refused_before_parsing(monkeypatch):
    bomb = workbook_with_member("xl/sharedStrings.xml", b"0" * (60 * 1024 * 1024))
    assert len(bomb) < 200_000  # a few dozen KB on the wire, 60 MB unpacked
    opened = []
    monkeypatch.setattr("openpyxl.load_workbook", lambda *a, **k: opened.append(1))
    with pytest.raises(ValidationFailed) as caught:
        importer.parse_upload("w.xlsx", bomb)
    assert caught.value.code == "FILE_TOO_LARGE" and not opened  # the workbook was never opened


def test_a_member_with_an_extreme_ratio_is_refused_even_under_the_total_cap():
    bomb = workbook_with_member("xl/sharedStrings.xml", b"0" * (20 * 1024 * 1024))  # ~20 MB, 1000:1
    with pytest.raises(ValidationFailed) as caught:
        importer.parse_upload("w.xlsx", bomb)
    assert caught.value.code == "FILE_TOO_LARGE"


def test_ordinary_repetitive_workbooks_still_import():
    rows = [["Name", "Category"]] + [["Same name", "x"]] * 3000  # compresses well, but modestly
    parsed = importer.parse_upload("w.xlsx", xlsx_bytes(rows))
    assert len(parsed["rows"]) == 3000
    small_repeat = workbook_with_member(
        "xl/extra.xml", b"0" * 500_000
    )  # a big ratio but under 1 MiB
    importer.parse_upload("w.xlsx", small_repeat)


def test_zip_limits_never_trust_a_non_zip():
    importer.check_zip_limits(
        b"not a zip at all"
    )  # left to the content check, which names the problem
    with pytest.raises(ValidationFailed) as caught:
        importer.parse_upload("w.xlsx", b"PK\x03\x04 not really")
    assert caught.value.code == "FILE_CONTENT_MISMATCH"


# --- M2: TRUNCATE is refused on the event log, even for the superuser ---------------------------------------


def refused(sql):
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql)


def test_the_application_role_really_is_a_superuser():
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        assert cursor.fetchone()[0] is True  # so privileges cannot protect the log: triggers must


def test_truncate_is_refused_everywhere(company):
    Event(event_type="a.b.c").save(force_insert=True)
    ensure_partitions(dt.date(2033, 1, 10), months_ahead=1)  # new partitions get the guard too
    month = f"core_event_{dt.datetime.now(dt.UTC):%Y_%m}"
    for table in (
        "core_event",
        "core_event_default",
        month,
        "core_event_2033_01",
        "core_event_2033_02",
    ):
        refused(f"TRUNCATE {table}")
        refused(f"TRUNCATE {table} CASCADE")
    refused("TRUNCATE core_event, core_event_default")
    refused("TRUNCATE core_event RESTART IDENTITY")
    assert Event.objects.filter(event_type="a.b.c").count() == 1  # still there


def test_every_event_table_has_the_truncate_guard():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = 'core_event'::regclass"
        )
        tables = ["core_event", *[row[0] for row in cursor.fetchall()]]
        assert "core_event_default" in tables and len(tables) >= 5
        for table in tables:
            cursor.execute(
                "SELECT count(*) FROM pg_trigger WHERE tgrelid = %s::regclass "
                "AND tgname = 'core_event_no_truncate' AND NOT tgisinternal",
                [table],
            )
            assert cursor.fetchone()[0] == 1, table


def test_update_and_delete_are_still_refused():
    Event(event_type="a.b.c").save(force_insert=True)
    refused("UPDATE core_event SET actor_label = 'x'")
    refused("DELETE FROM core_event")


# --- L2: batch checksum is computed by the server and scoped to the uploader -----------------------------------


@pytest.fixture
def spec(monkeypatch):
    from core.tests.test_importer import widget_spec

    s = widget_spec()
    monkeypatch.setattr(importer, "all_specs", lambda: [s])
    return s


def post_validate(client, rows, **extra):
    return client.post(
        "/api/v1/c/vdtc/imports/widgets/validate",
        {"filename": "w.xlsx", "rows": rows, **extra},
        format="json",
    )


def sample(*names):
    return [
        {"name": n, "category": "x", "qty": "1", "bornOn": "01-02-2026", "flagged": "no"}
        for n in names
    ]


def test_client_supplied_checksum_cannot_pick_or_merge_batches(api, hr_admin, spec):
    client = api(hr_admin)
    one = post_validate(client, sample("A"), checksum="aaaaaaaa11111111").json()
    two = post_validate(client, sample("A"), checksum="bbbbbbbb22222222").json()
    other = post_validate(client, sample("B"), checksum="aaaaaaaa11111111").json()
    assert one["batchId"] == two["batchId"]  # same rows: the same batch, whatever the client says
    assert other["batchId"] != one["batchId"]  # same client checksum, other rows: a different batch
    assert one["checksum"] == two["checksum"] != other["checksum"]
    assert re.fullmatch(r"[0-9a-f]{64}", one["checksum"])
    assert ImportBatch.objects.count() == 2


def test_the_checksum_is_optional_for_clients(api, hr_admin, spec):
    assert post_validate(api(hr_admin), sample("A")).status_code == 200


def test_parse_reports_the_sha256_of_the_uploaded_bytes(api, hr_admin, spec):
    import hashlib

    data = xlsx_bytes([["Name"], ["Real"]])
    file = io.BytesIO(data)
    file.name = "w.xlsx"
    body = (
        api(hr_admin)
        .post("/api/v1/c/vdtc/imports/widgets/parse", {"file": file}, format="multipart")
        .json()
    )
    assert body["checksum"] == hashlib.sha256(data).hexdigest()


def test_batches_are_private_to_the_user_who_validated_them(
    api, hr_admin, make_user, company, spec
):
    colleague = make_user(company=company, roles=["hr_admin"])
    mine = post_validate(api(hr_admin), sample("A")).json()
    theirs = post_validate(api(colleague), sample("A")).json()
    assert mine["batchId"] != theirs["batchId"]  # identical file, two users, two batches
    assert ImportBatch.objects.count() == 2
    steal = api(colleague).post(
        "/api/v1/c/vdtc/imports/widgets/commit",
        {"batchId": mine["batchId"], "rowIndexes": [0]},
        format="json",
    )
    assert steal.status_code == 404 and steal.json()["code"] == "NOT_FOUND"
    assert (
        api(hr_admin)
        .post(
            "/api/v1/c/vdtc/imports/widgets/commit",
            {"batchId": mine["batchId"], "rowIndexes": [0]},
            format="json",
        )
        .json()["created"]
        == 1
    )


def test_old_staging_rows_are_purged_but_the_batch_record_stays(api, hr_admin, spec):
    from core.models import JobRun
    from core.tasks import purge_import_staging

    old = post_validate(api(hr_admin), sample("Old")).json()["batchId"]
    fresh = post_validate(api(hr_admin), sample("Fresh")).json()["batchId"]
    ImportBatch.objects.filter(pk=old).update(updated_at=timezone.now() - dt.timedelta(days=31))
    purge_import_staging()
    purge_import_staging()  # runs twice: nothing more to do
    stale, kept = ImportBatch.objects.get(pk=old), ImportBatch.objects.get(pk=fresh)
    assert stale.rows == [] and stale.counts["total"] == 1 and stale.filename == "w.xlsx"
    assert len(kept.rows) == 1
    counts = [r.counts for r in JobRun.objects.filter(name="core.purge_import_staging")]
    assert sorted(c["purged"] for c in counts) == [
        0,
        1,
    ]  # clock ticks are coarse: order is not used


def test_purge_is_scheduled_daily():
    from core.schedules import SCHEDULES

    assert [s.crontab for s in SCHEDULES if s.name == "core.purge_import_staging"] == ["45 3 * * *"]


# --- L3: keys and hash purposes ------------------------------------------------------------------------------


def test_hmac_key_must_be_valid_base64_of_32_bytes(settings):
    settings.HMAC_KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
    assert len(crypto.keyed_hash("x", purpose="email")) == 64
    for bad in ("not base64 !!!", base64.urlsafe_b64encode(b"short").decode(), ""):
        settings.HMAC_KEY = bad
        with pytest.raises(ImproperlyConfigured):
            crypto.keyed_hash("x", purpose="email")  # never falls back to using the raw string


def test_keyed_hash_refuses_unknown_purposes():
    for purpose in crypto.PURPOSES:
        crypto.keyed_hash("x", purpose=purpose)
    for bad in ("", "Email", "password", "invite"):
        with pytest.raises(ValueError):
            crypto.keyed_hash("x", purpose=bad)

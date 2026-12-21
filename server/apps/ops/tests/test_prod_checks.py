import pytest

from apps.ops.registrations import check_backup_configuration, check_cors_lists_do_not_overlap


def test_checks_are_silent_outside_production(settings):
    settings.IS_PROD = False
    settings.BACKUP_ENCRYPTION_PASSPHRASE = ""
    assert check_backup_configuration(None) == []


def test_production_requires_passphrase_dir_and_tools(settings):
    settings.IS_PROD = True
    settings.BACKUP_ENCRYPTION_PASSPHRASE = "short"
    settings.BACKUP_DIR = ""
    settings.PG_DUMP_PATH = ""
    settings.BACKUP_RETENTION_DAYS = 0
    assert {e.id for e in check_backup_configuration(None)} == {
        "ops.E001",
        "ops.E002",
        "ops.E003",
        "ops.E004",
    }


def test_production_with_complete_configuration_is_clean(settings):
    settings.IS_PROD = True
    settings.BACKUP_ENCRYPTION_PASSPHRASE = "a-long-enough-passphrase"
    settings.BACKUP_DIR = "/backups"
    settings.PG_DUMP_PATH = "/usr/bin/pg_dump"
    settings.PG_RESTORE_PATH = "/usr/bin/pg_restore"
    settings.BACKUP_RETENTION_DAYS = 30
    assert check_backup_configuration(None) == []


# --- CORS lists must not overlap (AS-285) ---------------------------------------------


@pytest.fixture
def spa_origins(settings):
    settings.PUBLIC_URL = "https://hrms.vdtc.co.in"
    settings.CORS_ALLOWED_ORIGINS = ["https://hrms.vdtc.co.in", "http://127.0.0.1:5173"]


@pytest.mark.django_db
def test_cors_check_is_silent_when_the_lists_are_apart(spa_origins, company):
    company.allowed_origins = ["https://vdtc.co.in"]
    company.save()
    assert check_cors_lists_do_not_overlap(None) == []


@pytest.mark.django_db
def test_cors_check_warns_outside_production(spa_origins, company, settings):
    settings.IS_PROD = False
    company.allowed_origins = ["https://vdtc.co.in", "http://127.0.0.1:5173/"]
    company.save()
    found = check_cors_lists_do_not_overlap(None)
    assert [(c.id, c.level) for c in found] == [("ops.W001", 30)]
    assert "http://127.0.0.1:5173" in found[0].msg


@pytest.mark.django_db
def test_cors_check_is_an_error_in_production(spa_origins, company, settings):
    settings.IS_PROD = True
    company.allowed_origins = ["http://127.0.0.1:5173"]
    company.save()
    assert [(c.id, c.level) for c in check_cors_lists_do_not_overlap(None)] == [("ops.E005", 40)]


@pytest.mark.django_db
def test_cors_check_ignores_the_apps_own_origin_and_inactive_companies(
    spa_origins, company, other_company, settings
):
    settings.IS_PROD = True
    company.allowed_origins = ["https://hrms.vdtc.co.in"]  # PUBLIC_URL itself: the app
    company.save()
    other_company.allowed_origins = ["http://127.0.0.1:5173"]
    other_company.status = "inactive"
    other_company.save()
    assert check_cors_lists_do_not_overlap(None) == []

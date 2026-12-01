from apps.ops.registrations import check_backup_configuration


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

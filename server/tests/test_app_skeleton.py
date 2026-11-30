from importlib import import_module

import pytest
from django.apps import apps
from django.conf import settings

EXPECTED_APPS = [
    "accounts", "companies", "masters", "notifications", "messaging", "requisitions", "jobs",
    "forms", "assessments", "candidates", "applications", "stages", "interviews", "documents",
    "offers", "blacklist", "search", "printing", "ops",
]  # fmt: skip


def test_hrms_apps_are_the_19_contract_apps_in_order():
    assert settings.HRMS_APPS == EXPECTED_APPS


@pytest.mark.parametrize("name", EXPECTED_APPS)
def test_app_is_registered_with_contract_label(name):
    config = apps.get_app_config(name)
    assert config.name == f"apps.{name}"
    assert config.label == name


@pytest.mark.parametrize("name", EXPECTED_APPS)
def test_app_has_the_four_url_lists(name):
    urls = import_module(f"apps.{name}.urls")
    for attr in (
        "company_urlpatterns",
        "global_urlpatterns",
        "public_urlpatterns",
        "dev_urlpatterns",
    ):
        assert isinstance(getattr(urls, attr), list)


@pytest.mark.parametrize("name", EXPECTED_APPS)
def test_app_has_registry_modules(name):
    perms = import_module(f"apps.{name}.permissions")
    assert isinstance(perms.PERMISSIONS, list)
    assert isinstance(perms.ROLE_GRANTS, dict)
    assert isinstance(perms.PANEL_GRANTS, set)
    assert isinstance(import_module(f"apps.{name}.schedules").SCHEDULES, list)
    assert isinstance(import_module(f"apps.{name}.imports").IMPORTS, list)
    assert isinstance(import_module(f"apps.{name}.events").LABELS, dict)
    import_module(f"apps.{name}.models")
    import_module(f"apps.{name}.tests")

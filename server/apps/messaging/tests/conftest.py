import pytest

from apps.messaging import registrations


@pytest.fixture(autouse=True)
def _messaging_resolver():
    """Other suites reset the mail registry; make sure the DB template resolver is registered."""
    registrations.register_messaging()
    yield

import pytest

from apps.messaging import registrations
from core import ids


@pytest.fixture(autouse=True)
def _messaging_resolver():
    """Other suites reset the mail registry; make sure the DB template resolver is registered."""
    registrations.register_messaging()
    yield


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    """Tests here travel in time; put ``core.ids`` back so later tests never mint ids from it."""
    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved

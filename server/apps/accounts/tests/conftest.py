"""Accounts tests travel in time (absolute session cap, dormancy). ``core.ids`` keeps the last
millisecond it handed out so ids stay increasing; put it back so a trip into the future cannot make
later tests in the same process mint ids from the future."""

import pytest

from core import ids


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved

"""Jobs tests travel in time (auto-close at 23:59 IST). ``core.ids`` keeps the last millisecond it
handed out so ids stay increasing; put it back so a trip in time cannot leak into other tests."""

import pytest

from core import ids, registries


@pytest.fixture(autouse=True)
def restore_uuid7_clock():
    saved = (ids._last_ms, ids._counter)
    yield
    ids._last_ms, ids._counter = saved


@pytest.fixture
def readiness():
    """Snapshot and restore the job_readiness registry so a test can add fake providers."""
    saved = dict(registries.job_readiness._items)
    yield registries.job_readiness
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update(saved)


@pytest.fixture
def clone_hooks():
    saved = dict(registries.job_clone_hooks._items)
    yield registries.job_clone_hooks
    registries.job_clone_hooks._items.clear()
    registries.job_clone_hooks._items.update(saved)

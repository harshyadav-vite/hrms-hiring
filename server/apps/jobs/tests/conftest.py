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


@pytest.fixture(autouse=True)
def only_jobs_readiness(request):
    """Scope the readiness registry to U12's own ``jobs`` provider, so a test is not at the mercy of
    providers other units register (forms, documents, offers: a bare draft is "not ready" for them).
    Tests that want every registered provider ask for the ``all_readiness_providers`` fixture."""
    if "all_readiness_providers" in request.fixturenames:
        yield
        return
    saved = dict(registries.job_readiness._items)
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update({k: v for k, v in saved.items() if k == "jobs"})
    yield
    registries.job_readiness._items.clear()
    registries.job_readiness._items.update(saved)


@pytest.fixture
def all_readiness_providers():
    """Marker fixture: leave every registered ``job_readiness`` provider in place."""
    return None

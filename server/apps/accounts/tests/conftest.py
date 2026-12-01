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


@pytest.fixture(autouse=True)
def forgot_password_runs_inline(monkeypatch):
    """ "Forgot password" queues its work with ``enqueue_on_commit``. A test runs inside one open
    transaction, so on-commit callbacks never fire; send the task straight to the (eager) worker
    instead, so a test sees the mail row right after the request."""
    import core.jobs

    monkeypatch.setattr(core.jobs, "enqueue_on_commit", lambda task, **kw: task.delay(**kw))

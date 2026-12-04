"""status_link_for / rotate_status_link: one stable link per application, token only encrypted."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.applications.factories import ApplicationFactory
from apps.candidates.kernel import application_for_status_token
from apps.candidates.status_links import rotate_status_link, status_link_for
from core.models import Event

pytestmark = pytest.mark.django_db


def token_of(link: str) -> str:
    assert "/status/" in link
    return link.rsplit("/status/", 1)[1]


def test_a_row_without_a_stored_token_gets_one_and_then_keeps_it():
    application = ApplicationFactory()
    first = status_link_for(application)
    assert application_for_status_token(token_of(first)).pk == application.pk
    assert status_link_for(application) == first  # same link, not rotated
    assert status_link_for(type(application).objects.get(pk=application.pk)) == first


def test_the_raw_token_is_encrypted_in_the_database():
    application = ApplicationFactory()
    raw = token_of(status_link_for(application))
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status_token_hash, status_token_enc FROM applications_application WHERE id=%s",
            [application.pk],
        )
        hashed, enc = cursor.fetchone()
    assert raw not in hashed
    assert raw.encode() not in bytes(enc)


def test_rotate_kills_the_old_link_and_writes_an_event_without_the_token():
    application = ApplicationFactory()
    old = token_of(status_link_for(application))
    new = token_of(rotate_status_link(application, reason="candidate lost the link"))
    assert new != old
    assert application_for_status_token(old) is None
    assert application_for_status_token(new).pk == application.pk
    assert status_link_for(application).endswith(new)
    event = Event.objects.get(event_type="candidates.status_link.rotated")
    assert old not in str(event.payload) and new not in str(event.payload)

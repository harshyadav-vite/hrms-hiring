"""Fixtures for the W4 integration tests (U30).

Everything goes through real HTTP: ``api(user)`` for staff, an anonymous browser for the candidate
(status token in the path plus the trusted-device cookie, as the status page holds them). LibreOffice
is replaced by a fake that writes the filled text into a small real PDF, so the PDF-text salary check
still runs; tests marked ``libreoffice`` use the real converter. Nothing here changes application code.
"""

from __future__ import annotations

import pytest

from tests.integration.w4.helpers import World, build_world, fake_convert


@pytest.fixture
def fake_soffice(monkeypatch):
    """Replace the converter of the letters and of the hiring record. Returns the list of .docx
    bytes it was given (newest last)."""
    from apps.offers import hiring_record, letters

    seen: list[bytes] = []

    def convert(data, **kwargs):
        seen.append(data)
        return fake_convert(data)

    monkeypatch.setattr(letters, "docx_to_pdf", convert)
    monkeypatch.setattr(hiring_record, "docx_to_pdf", convert)
    return seen


@pytest.fixture
def world(company, fake_soffice) -> World:
    """A published job (one opening) with two candidates in Interview on one round-1 batch, a
    test set (Set A), a document checklist, an offer template and a company sender."""
    return build_world(company)


@pytest.fixture
def other_world(other_company, fake_soffice) -> World:
    return build_world(other_company)

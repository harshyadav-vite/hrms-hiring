"""C3 unsafe consumption of third-party data (U31). Row: API-10 (OWASP API10:2023).

* the WhatsApp webhook verifies the signature and changes nothing while the channel is off;
* the payload is logged by size only (no body text in events);
* SMTP/IMAP responses are untrusted and every connection has a timeout;
* uploaded .docx parts are parsed with a safe parser (DOCTYPE and entities refused).
"""

from __future__ import annotations

import io
import time
import zipfile

import pytest
from docx import Document as DocxDocument

from apps.companies.integrations import hostguard
from apps.messaging.whatsapp import expected_signature
from core.errors import DomainError
from core.models import Event, OutboundMessage
from core.pdf.docx_tools import check_docx_safe

pytestmark = pytest.mark.django_db

WEBHOOK = "/api/v1/public/webhooks/whatsapp/meta"
SECRET = "wa-webhook-secret-for-tests-0123456789"
MARKER = "PATIENT-MARKER-7f3a9c"


@pytest.fixture
def wa_config(company):
    from apps.messaging.models import WhatsAppConfig

    return WhatsAppConfig.objects.create(
        company=company, provider_name="meta", webhook_secret=SECRET, active=False
    )


def _body() -> bytes:
    payload = '{"entry":[{"changes":[{"value":{"messages":[{"text":{"body":"' + MARKER + '"}}]}}]}]}'
    return payload.encode()


def _signed_headers(body: bytes) -> dict:
    stamp = str(int(time.time()))
    return {
        "HTTP_X_HUB_SIGNATURE_256": "sha256=" + expected_signature(SECRET, body, stamp),
        "HTTP_X_WEBHOOK_TIMESTAMP": stamp,
    }


def test_api10_webhook_without_a_signature_is_refused_and_changes_nothing(anon_api, wa_config):
    before = OutboundMessage.objects.count()
    resp = anon_api.post(WEBHOOK, data=_body(), content_type="application/json")
    assert resp.status_code in (400, 401, 403), resp.status_code
    assert OutboundMessage.objects.count() == before


def test_api10_webhook_with_a_bad_signature_is_refused(anon_api, wa_config):
    body = _body()
    headers = _signed_headers(body)
    headers["HTTP_X_HUB_SIGNATURE_256"] = "sha256=" + "0" * 64
    resp = anon_api.post(WEBHOOK, data=body, content_type="application/json", **headers)
    assert resp.status_code in (400, 401, 403), resp.status_code


def test_api10_valid_webhook_while_the_channel_is_off_changes_no_state(anon_api, wa_config, company):
    """A correctly signed call is accepted and acknowledged, but nothing is parsed or sent."""
    body = _body()
    before_msgs = OutboundMessage.objects.count()
    resp = anon_api.post(WEBHOOK, data=body, content_type="application/json", **_signed_headers(body))
    assert resp.status_code == 200, resp.status_code
    assert OutboundMessage.objects.count() == before_msgs


def test_api10_webhook_payload_text_is_never_stored_in_events(anon_api, wa_config, company):
    body = _body()
    anon_api.post(WEBHOOK, data=body, content_type="application/json", **_signed_headers(body))
    for event in Event.objects.all():
        assert MARKER not in repr(event.payload), event.event_type


def test_api10_webhook_replay_is_refused(anon_api, wa_config):
    body = _body()
    headers = _signed_headers(body)
    first = anon_api.post(WEBHOOK, data=body, content_type="application/json", **headers)
    second = anon_api.post(WEBHOOK, data=body, content_type="application/json", **headers)
    assert first.status_code == 200
    assert second.status_code in (400, 401, 403), second.status_code


def test_api10_mail_connections_have_a_timeout():
    """SMTP/IMAP responses are untrusted: every connect and read is bounded."""
    assert 0 < hostguard.CONNECT_TIMEOUT <= 30


def _docx_with_document_xml(xml: str) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("hello")
    out = io.BytesIO()
    doc.save(out)
    src = zipfile.ZipFile(io.BytesIO(out.getvalue()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = xml.encode("utf-8") if item.filename == "word/document.xml" else src.read(item.filename)
            dst.writestr(item.filename, data)
    return buf.getvalue()


def test_api10_docx_with_an_entity_declaration_is_refused():
    """XXE: a DOCTYPE with an external entity is refused before any parser sees it."""
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<!DOCTYPE w [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(DomainError) as excinfo:
        check_docx_safe(_docx_with_document_xml(xml))
    assert excinfo.value.code == "DOCX_UNSAFE"


def test_api10_docx_with_utf16_doctype_is_refused():
    """M4 (U14 review): a UTF-16 encoded DOCTYPE cannot hide from the check."""
    xml = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<!DOCTYPE w [<!ENTITY x "boom">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
    ).encode("utf-16")
    buf = io.BytesIO()
    doc = DocxDocument()
    doc.add_paragraph("hello")
    tmp = io.BytesIO()
    doc.save(tmp)
    src = zipfile.ZipFile(io.BytesIO(tmp.getvalue()))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = xml if item.filename == "word/document.xml" else src.read(item.filename)
            dst.writestr(item.filename, data)
    with pytest.raises(DomainError) as excinfo:
        check_docx_safe(buf.getvalue())
    assert excinfo.value.code == "DOCX_UNSAFE"

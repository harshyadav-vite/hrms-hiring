"""C2 server-side request forgery (U31). Rows: WEB21-A10, API-7.

The server never fetches a user-supplied URL. The only outbound connections are SMTP/IMAP to hosts the
technical admin sets (port allow-list, private ranges refused in production, AS-33), the LibreOffice
conversion of a .docx (external relationships refused before soffice runs), and the WhatsApp adapter
(disabled in this release). Nothing here touches a real host: addresses are literals and the
subprocess and sockets are replaced by mocks.
"""

from __future__ import annotations

import io
import ipaddress

import pytest
from docx import Document as DocxDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml

from apps.companies.integrations import hostguard
from apps.companies.integrations.hostguard import MailHostRefused
from core.errors import DomainError
from core.pdf import convert
from core.pdf.docx_tools import check_docx_safe

METADATA = "169.254.169.254"


@pytest.fixture
def prod_mail(settings):
    """Production rules for the mail host guard: private and link-local addresses refused."""
    settings.IS_PROD = True
    settings.ALLOW_PRIVATE_MAIL_HOSTS = False
    return settings


def _docx(build) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("Offer for {{ candidate_name }}")
    build(doc)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def test_a10_mail_ports_are_an_allow_list():
    assert hostguard.ports_for("smtp") == (25, 465, 587)
    assert hostguard.ports_for("imap") == (143, 993)
    for port in (80, 22, 8080, 3306, 6379):
        with pytest.raises(MailHostRefused):
            hostguard.check_port(port, "smtp")
        with pytest.raises(MailHostRefused):
            hostguard.check_port(port, "imap")
    hostguard.check_port(587, "smtp")
    hostguard.check_port(993, "imap")


@pytest.mark.parametrize(
    "host",
    [METADATA, "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "10.0.0.5", "192.168.1.10", "127.0.0.1", "0.0.0.0"],
)
def test_a10_metadata_loopback_and_private_hosts_are_refused_in_production(prod_mail, host):
    with pytest.raises(MailHostRefused):
        hostguard.check_host_syntax(host)


def test_a10_a_url_is_not_a_host(settings):
    for value in ("http://169.254.169.254/latest/meta-data/", "smtp.example.test/path", "user@host", "a b"):
        with pytest.raises(MailHostRefused):
            hostguard.check_host_syntax(value)


def test_a10_a_public_address_and_host_name_are_accepted_in_production(prod_mail):
    assert hostguard.check_host_syntax("smtp.example.test") == "smtp.example.test"
    assert hostguard.address_allowed(ipaddress.ip_address("8.8.8.8")) is True


def test_a10_multicast_and_unspecified_are_never_mail_servers(settings):
    settings.IS_PROD = False
    assert hostguard.address_allowed(ipaddress.ip_address("224.0.0.1")) is False
    assert hostguard.address_allowed(ipaddress.ip_address("0.0.0.0")) is False


def test_a10_docx_with_an_external_hyperlink_is_refused_before_conversion(monkeypatch):
    def hyperlink(doc):
        rid = doc.part.relate_to(f"http://{METADATA}/latest/", RT.HYPERLINK, is_external=True)
        doc.add_paragraph()._p.append(
            parse_xml(
                '<w:hyperlink xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{rid}"/>'
            )
        )

    docx = _docx(hyperlink)
    spawned: list = []
    monkeypatch.setattr(convert.subprocess, "Popen", lambda *a, **k: spawned.append(a) or None)
    with pytest.raises(DomainError) as excinfo:
        convert.docx_to_pdf(docx)
    assert excinfo.value.code == "DOCX_UNSAFE"
    assert spawned == [], "LibreOffice must not start for an unsafe document"


def test_a10_docx_include_picture_field_to_a_url_is_refused(monkeypatch):
    def include(doc):
        p = doc.add_paragraph()
        p._p.append(
            parse_xml(
                '<w:fldSimple xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                f'w:instr=\'INCLUDEPICTURE "http://{METADATA}/x.png"\'/>'
            )
        )

    with pytest.raises(DomainError) as excinfo:
        check_docx_safe(_docx(include))
    assert excinfo.value.code == "DOCX_UNSAFE"


def test_a10_docx_external_target_with_a_scheme_trick_is_refused():
    """Relationship targets with odd schemes or protocol-relative hosts are refused too."""

    def odd(doc):
        doc.part.relate_to("//169.254.169.254/share", RT.HYPERLINK, is_external=True)

    with pytest.raises(DomainError) as excinfo:
        check_docx_safe(_docx(odd))
    assert excinfo.value.code == "DOCX_UNSAFE"


def test_a10_whatsapp_channel_makes_no_outbound_call(monkeypatch):
    """The provider is the disabled one: send answers 'channel off' and opens no connection."""
    import socket

    from apps.messaging.whatsapp import get_provider

    def no_network(*_a, **_k):
        raise AssertionError("no outbound connection while the channel is off")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    provider = get_provider()
    assert type(provider).__name__ == "DisabledWhatsAppProvider"
    result = provider.send(object())
    assert result is not None

import socket

import pytest

from apps.companies.integrations import hostguard, imap, smtp


def fake_resolver(monkeypatch, *addresses):
    def getaddrinfo(host, port, type=0, **kw):  # noqa: A002
        return [
            (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
            for a in addresses
        ]

    monkeypatch.setattr(hostguard.socket, "getaddrinfo", getaddrinfo)


@pytest.mark.parametrize("port", [22, 80, 2525, 995, 0])
def test_ports_outside_the_allow_list_refused(port):
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_port(port, "smtp")


def test_port_allow_lists():
    for port in (25, 465, 587):
        hostguard.check_port(port, "smtp")
    for port in (143, 993):
        hostguard.check_port(port, "imap")
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_port(993, "smtp")
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_port(587, "imap")


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.9", "169.254.169.254", "::1",
     "fd00::1", "::ffff:127.0.0.1", "100.64.0.1", "0.0.0.0"],
)  # fmt: skip
def test_prod_refuses_internal_addresses(settings, monkeypatch, address):
    settings.IS_PROD = True
    settings.ALLOW_PRIVATE_MAIL_HOSTS = False
    fake_resolver(monkeypatch, address)
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.resolve_checked("mail.example.com", 587)


def test_prod_refuses_when_any_resolved_address_is_internal(settings, monkeypatch):
    settings.IS_PROD = True
    fake_resolver(monkeypatch, "93.184.216.34", "10.1.1.1")
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.resolve_checked("mail.example.com", 587)


def test_prod_allows_public_and_the_explicit_override(settings, monkeypatch):
    settings.IS_PROD = True
    fake_resolver(monkeypatch, "93.184.216.34")
    assert hostguard.resolve_checked("mail.example.com", 587)
    fake_resolver(monkeypatch, "10.0.0.5")
    settings.ALLOW_PRIVATE_MAIL_HOSTS = True
    assert hostguard.resolve_checked("mail.internal", 587)


def test_dev_allows_localhost_but_never_multicast(settings, monkeypatch):
    settings.IS_PROD = False
    fake_resolver(monkeypatch, "127.0.0.1")
    assert hostguard.resolve_checked("localhost", 587)
    fake_resolver(monkeypatch, "224.0.0.1")
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.resolve_checked("x.example.com", 587)


@pytest.mark.parametrize(
    "host", ["", "http://x.com", "a b.com", "x.com/path", "-bad.com", "a..com", "x.com:25"]
)
def test_host_syntax(host):
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_host_syntax(host)


def test_host_syntax_accepts_names_and_public_literals(settings):
    assert hostguard.check_host_syntax(" SMTP.Example.com ") == "smtp.example.com"
    settings.IS_PROD = True
    with pytest.raises(hostguard.MailHostRefused):
        hostguard.check_host_syntax("169.254.169.254")
    assert hostguard.check_host_syntax("93.184.216.34") == "93.184.216.34"


def test_guarded_smtp_never_opens_a_socket_to_an_internal_host(settings, monkeypatch):
    settings.IS_PROD = True
    fake_resolver(monkeypatch, "127.0.0.1")
    opened = []
    monkeypatch.setattr(socket.socket, "connect", lambda self, addr: opened.append(addr))
    with pytest.raises(hostguard.MailHostRefused):
        smtp._GuardedSMTP("mail.example.com", 587, timeout=2)
    with pytest.raises(hostguard.MailHostRefused):
        smtp._GuardedSMTPSSL("mail.example.com", 465, timeout=2)
    with pytest.raises(hostguard.MailHostRefused):
        imap._GuardedIMAP("mail.example.com", 143, timeout=2)
    with pytest.raises(hostguard.MailHostRefused):
        imap._GuardedIMAPSSL("mail.example.com", 993, timeout=2)
    assert opened == []


def test_open_functions_refuse_bad_ports_before_connecting():
    with pytest.raises(hostguard.MailHostRefused):
        smtp.open_smtp(host="x.example.com", port=22, security="ssl", username="", password="")
    with pytest.raises(hostguard.MailHostRefused):
        imap.open_imap(host="x.example.com", port=22, security="ssl", username="u", password="p")


def test_imap_folder_names_cannot_inject_commands():
    assert imap.quote_folder("[Gmail]/Sent Mail") == '"[Gmail]/Sent Mail"'
    for bad in ('Sent" LOGOUT', "Sent\r\nA1 LOGOUT", ""):
        with pytest.raises(ValueError):
            imap.quote_folder(bad)

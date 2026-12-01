"""SSRF guard for mail hosts (AS-33, CONTRACTS 12.1, OWASP API7/A10).

The technical admin types the SMTP and IMAP host names, so they are untrusted input for the server
that connects to them:

* ports are limited to 25, 465, 587 (SMTP) and 143, 993 (IMAP);
* in production a host may not resolve to a loopback, link-local, private, reserved or otherwise
  non-public address unless ``ALLOW_PRIVATE_MAIL_HOSTS`` is true (development may use localhost);
* every resolved address is checked, and the connection is made to an address that was checked
  (so a name that re-resolves between check and connect cannot reach an internal host), while TLS
  still verifies the certificate against the original host name.
"""

from __future__ import annotations

import ipaddress
import re
import socket

from django.conf import settings

SMTP_PORTS = (25, 465, 587)
IMAP_PORTS = (143, 993)
CONNECT_TIMEOUT = 10  # seconds, for connect and every read

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:(?!-)[A-Za-z0-9-]{1,63}(?<!-)\.)*(?!-)[A-Za-z0-9-]{1,63}(?<!-)$"
)


class MailHostRefused(Exception):
    """The host or port is not allowed. The message is safe to show to the administrator."""


def ports_for(kind: str) -> tuple[int, ...]:
    return SMTP_PORTS if kind == "smtp" else IMAP_PORTS


def check_port(port: int, kind: str) -> None:
    if port not in ports_for(kind):
        allowed = ", ".join(str(p) for p in ports_for(kind))
        raise MailHostRefused(f"Port {port} is not allowed for {kind.upper()}. Use {allowed}.")


def _as_ip(host: str):
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")


def _embedded_ipv4(ip):
    """The IPv4 address hidden inside an IPv6 one: IPv4-mapped (::ffff:a.b.c.d), NAT64
    (64:ff9b::a.b.c.d) and 6to4 (2002:aabb:ccdd::), else None."""
    if not isinstance(ip, ipaddress.IPv6Address):
        return None
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _SIX_TO_FOUR:
        return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def address_allowed(ip) -> bool:
    """Public unicast addresses only (IPv4 hidden in IPv6 is unwrapped and checked)."""
    embedded = _embedded_ipv4(ip)
    if embedded is not None:  # the address that traffic really reaches
        return address_allowed(embedded)
    if ip.is_multicast or ip.is_unspecified:
        return False  # never a mail server, in any environment
    if settings.IS_PROD and not settings.ALLOW_PRIVATE_MAIL_HOSTS:
        return ip.is_global
    return True


def check_host_syntax(host: str) -> str:
    """Trim and validate the text of a host name or IP literal; refuses URLs and odd characters."""
    value = (host or "").strip().lower()
    if not value or not (_HOST_RE.match(value) or _as_ip(value) is not None):
        raise MailHostRefused("Enter the mail server as a host name such as smtp.example.com.")
    literal = _as_ip(value)
    if literal is not None and not address_allowed(literal):
        raise MailHostRefused("That mail server address is not allowed.")
    return value


def resolve_checked(host: str, port: int) -> list[tuple]:
    """``getaddrinfo`` results that pass the guard; refuses if none (or any) are disallowed."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise MailHostRefused("The mail server name could not be found.") from None
    if not infos:
        raise MailHostRefused("The mail server name could not be found.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not address_allowed(ip):
            raise MailHostRefused(
                "The mail server address is not allowed (private or reserved address)."
            )
    return infos


def connect(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> socket.socket:
    """A connected socket to a checked address of ``host``."""
    infos = resolve_checked(host, port)
    last_error: OSError | None = None
    for family, socktype, proto, _name, sockaddr in infos:
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(timeout)
        try:
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            sock.close()
            last_error = exc
    raise last_error or OSError("could not connect")

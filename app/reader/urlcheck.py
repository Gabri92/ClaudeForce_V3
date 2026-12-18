"""Basic checks on an address before reading it: web only, never local or internal."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit

INTERNAL_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home", ".corp")


_NUMERIC_HOST = re.compile(r"^(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*$", re.IGNORECASE)


def literal_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The IP a host name spells out (also 0x7f000001, 2130706433, 127.1), else None."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is None and _NUMERIC_HOST.match(host):
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return ipaddress.IPv4Address(0)  # numeric but malformed: refuse as internal
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return ip.ipv4_mapped
    return ip


def is_internal(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not ip.is_global


def strip_userinfo(url: str) -> str:
    """The address without a ``user:password@`` part, so credentials are never stored."""
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    return parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]).geturl()


def check_url(url: str) -> tuple[str, str] | str:
    """Return (host, "") if the address may be read, or the reason it may not."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return "not a valid address"
    if parts.scheme not in ("http", "https"):
        return "only http and https addresses are read"
    if not host:
        return "address without a host"
    if host == "localhost" or host.endswith(INTERNAL_SUFFIXES):
        return "local or internal address"
    ip = literal_ip(host)
    if ip is None:
        return (host, "")
    if not ip.is_global:
        return "local or internal address"
    return (host, "")

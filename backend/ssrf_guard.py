"""SSRF protection: reject URLs that resolve to private/loopback/link-local or
cloud-metadata addresses before the server fetches them. Used by the scraper,
page/HTML import, and the live remote browser."""
import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeURLError(ValueError):
    pass


_BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "localhost"}


def _ip_is_blocked(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_reserved or addr.is_multicast or addr.is_unspecified
            or str(addr) == "169.254.169.254")


def assert_public_url(url: str) -> str:
    """Raise UnsafeURLError unless `url` is http(s) to a public host/IP."""
    u = (url or "").strip()
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError("Only http(s) URLs are allowed.")
    host = parsed.hostname
    if not host:
        raise UnsafeURLError("URL has no host.")
    if host.lower() in _BLOCKED_HOSTS:
        raise UnsafeURLError("This host is not allowed.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise UnsafeURLError("Could not resolve host.")
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip):
            raise UnsafeURLError("URL resolves to a blocked internal address.")
    return u


def is_public_url(url: str) -> bool:
    try:
        assert_public_url(url)
        return True
    except UnsafeURLError:
        return False

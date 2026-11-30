"""SSRF guard for outbound target URLs (OWASP A01:2025, docs/SECURITY.md).

A URL is allowed only if
  1. its scheme://host:port matches an allowlist entry (EVAL_TARGET_ALLOWLIST, comma-separated,
     e.g. "https://rag.example.com, http://127.0.0.1:8001"; "*" host wildcards like
     "https://*.onrender.com" allowed), and
  2. in prod (EVAL_ENV=prod) the scheme is https, and
  3. every address the host resolves to is public: loopback, private, link-local (incl. the
     169.254.169.254 metadata service), CGNAT, multicast, reserved and unspecified ranges are
     refused, for IPv4, IPv6 and IPv4-mapped IPv6. Outside prod, an EXPLICITLY allowlisted
     loopback/private host (local development) is accepted; metadata/link-local never is.
Redirects: callers use httpx with follow_redirects=False (its default); a 3xx is an error.
DNS rebinding: resolution is checked at validation time; the residual window between this
check and the connect is recorded in docs/SECURITY.md."""

import ipaddress
import os
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

DEFAULT_PORTS = {"http": 80, "https": 443}
Resolver = Callable[[str, int], list[str]]


class TargetNotAllowed(ValueError):
    """The URL may not be called (reason in the message; never includes resolved IPs)."""


def is_prod() -> bool:
    return os.environ.get("EVAL_ENV", "dev").lower() in ("prod", "production")


def _resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(i[4][0]) for i in infos})


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SITE_LOCAL = ipaddress.ip_network("fec0::/10")


def _embedded_v4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 one carries (mapped, NAT64, 6to4), which is where it goes."""
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.sixtofour:
        return ip.sixtofour
    return None


def _forbidden(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if isinstance(ip, ipaddress.IPv6Address):
        if (v4 := _embedded_v4(ip)) is not None:
            return _forbidden(v4)
        if ip in _SITE_LOCAL:
            return "private"
    if ip.is_link_local:
        return "link-local / metadata"
    if ip.is_loopback:
        return "loopback"
    if ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10"):
        return "private"
    if ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return "reserved"
    return None


def parse_allowlist(raw: str | None) -> list[tuple[str, str, int]]:
    out = []
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        p = urlsplit(item)
        if p.scheme not in DEFAULT_PORTS or not p.hostname:
            raise ValueError(f"bad allowlist entry {item!r}: need scheme://host[:port]")
        host = p.hostname.lower()
        labels = host.split(".")
        if "*" in host and (labels[0] != "*" or "*" in ".".join(labels[1:]) or len(labels) < 3):
            raise ValueError(
                f"bad allowlist entry {item!r}: '*' may only be the leftmost label of a name "
                "with at least two more labels (e.g. https://*.example.com)"
            )
        out.append((p.scheme, host, p.port or DEFAULT_PORTS[p.scheme]))
    return out


def _host_matches(host: str, rule: str) -> bool:
    """Exact match, or '*.' + suffix where '*' is exactly ONE label (never crosses a dot)."""
    if rule.startswith("*."):
        suffix = rule[1:]  # ".example.com"
        head = host[: -len(suffix)] if host.endswith(suffix) else ""
        return bool(head) and "." not in head
    return host == rule


def check_url(
    url: str,
    allowlist: list[tuple[str, str, int]] | None = None,
    *,
    prod: bool | None = None,
    resolve: Resolver | None = None,
) -> str:
    """Return the URL if it may be called, else raise TargetNotAllowed."""
    prod = is_prod() if prod is None else prod
    rules = (
        parse_allowlist(os.environ.get("EVAL_TARGET_ALLOWLIST")) if allowlist is None else allowlist
    )
    try:
        p = urlsplit(url)
        port_in_url = p.port  # raises ValueError for ":99999" or ":abc"
    except ValueError as exc:
        raise TargetNotAllowed(f"malformed target URL: {exc}") from exc
    if p.scheme not in DEFAULT_PORTS or not p.hostname:
        raise TargetNotAllowed("target must be an http(s) URL with a host")
    if p.username or p.password:
        raise TargetNotAllowed("credentials in the target URL are not allowed")
    if prod and p.scheme != "https":
        raise TargetNotAllowed("targets must use https in prod")
    host, port = p.hostname.lower(), port_in_url or DEFAULT_PORTS[p.scheme]
    matched = [h for sc, h, pt in rules if sc == p.scheme and pt == port and _host_matches(host, h)]
    if not matched:
        raise TargetNotAllowed(f"target {p.scheme}://{host}:{port} is not in the allowlist")
    exact = host in matched  # a wildcard never vouches for a loopback/private address
    try:
        addrs = [ipaddress.ip_address(a.split("%")[0]) for a in (resolve or _resolve)(host, port)]
    except (OSError, ValueError) as exc:
        raise TargetNotAllowed(f"target host {host} does not resolve") from exc
    if not addrs:
        raise TargetNotAllowed(f"target host {host} does not resolve")
    for ip in addrs:
        why = _forbidden(ip)
        if why is None:
            continue
        if why == "link-local / metadata" or prod or not exact:  # metadata is never reachable
            raise TargetNotAllowed(f"target host {host} resolves to a {why} address")
        # dev: a loopback/private host is fine only because it was allowlisted by exact name
    return url

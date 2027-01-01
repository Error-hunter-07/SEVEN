"""Shared DNS pinning for static reads and intercepted Chromium requests."""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import urllib3


def public_host(url):
    """Check syntax before prompting. Resolve DNS only after approval."""
    u = urlsplit(url)
    if (not url.startswith("https://") or not url.isprintable() or not u.hostname
            or u.username is not None or u.port not in (443, None) or "\\" in url):
        raise ValueError("Public HTTPS required")
    host = u.hostname.encode("idna").decode("ascii").lower()
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        raise ValueError("Invalid host")
    return host


def resolve(host):
    # Only the verified address is passed to the connection pool. Never ask
    # the HTTP client to resolve the name again after the public-IP check.
    ip = ipaddress.ip_address(socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0])
    if not ip.is_global or ip.is_multicast:
        raise ValueError("Public hosts only")
    return str(ip)


def get(url, host, ip, *, limit=1_000_000, strict=False):
    """Issue a credential-free GET, retaining the hostname for TLS verification."""
    u = urlsplit(url)
    if public_host(url) != host:
        raise ValueError("Unexpected origin")
    with urllib3.HTTPSConnectionPool(
        ip, server_hostname=host, assert_hostname=host, cert_reqs="CERT_REQUIRED"
    ) as pool:
        response = pool.urlopen(
            "GET", (u.path or "/") + ("?" + u.query if u.query else ""),
            headers={"Host": host, "User-Agent": "SEVEN/1.0", "Accept-Encoding": "identity"},
            redirect=False, retries=False, timeout=6, preload_content=False,
        )
        try:
            if response.status != 200:
                raise ValueError(f"Provider returned HTTP {response.status}")
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Unsupported response encoding")
            # A truncated program must never be executed by the renderer.
            body = response.read(limit + int(strict), decode_content=False)
            if len(body) > limit:
                raise ValueError("Response exceeds browser budget")
            return body, response.headers
        finally:
            response.close()

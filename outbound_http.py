"""Direct outbound HTTP with checked, pinned destinations (SEC-06).

Only this module's connections are changed; no global socket/opener patches.
Local/private endpoints remain supported. Proxies are deliberately disabled:
otherwise their resolver/CONNECT behavior escapes the destination checks.
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse, urlsplit


# Metadata services outside the link-local ranges. Keep the exceptions narrow
# so ordinary private/CGNAT services still work.
# https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instancedata-data-retrieval.html
# https://www.alibabacloud.com/help/en/ecs/user-guide/view-instance-metadata/
_METADATA = frozenset(map(ipaddress.ip_address, ("100.100.100.200", "fd00:ec2::254")))


def validate_api_url(value: str, *, allow_remote_http: bool = False) -> str:
    """Save-time syntax guard; open_request also enforces connection policy."""
    error = ("API address must be an HTTP(S) URL without credentials, query or fragment." if allow_remote_http else
             "Enter an HTTPS base URL, or an HTTP URL on localhost, without credentials or a query.")
    if not isinstance(value, str) or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
        raise ValueError(error)
    url = value.strip().rstrip("/")
    try:
        u = urlparse(url)
        host = u.hostname
        _ = u.port  # validate malformed and out-of-range ports
        if (not host or u.username is not None or u.password is not None
                or "?" in url or "#" in url or "\\" in url
                or any(c.isspace() for c in url)
                or u.scheme not in ("http", "https")
                or (u.scheme == "http" and not allow_remote_http and host not in ("localhost", "127.0.0.1"))):
            raise ValueError(error)
        # A colon after the authority must have a port, not an empty suffix.
        if (u.netloc.endswith(":") or (u.netloc.startswith("[")
                and not re.fullmatch(r"\[[^]]+\](?::[0-9]+)?", u.netloc))):
            raise ValueError(error)
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            mapped = getattr(address, "ipv4_mapped", None)
            if address.is_link_local or (mapped is not None and mapped.is_link_local):
                raise ValueError("API addresses cannot use link-local or ambiguous numeric hosts.")
        else:
            # DNS labels may use IDNA, but numeric endings can be interpreted as
            # legacy IPv4 by network stacks (integer, octal, hex, shortened, dot).
            labels = host.rstrip(".").encode("idna").decode("ascii").split(".")
            if re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", labels[-1], re.I):
                raise ValueError("API addresses cannot use link-local or ambiguous numeric hosts.")
            if len(host) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label, re.I)
                                      for label in labels):
                raise ValueError(error)
        # Brackets are reserved for IPv6; urlparse also accepts IPvFuture names.
        if u.netloc.startswith("[") and not isinstance(address, ipaddress.IPv6Address):
            raise ValueError(error)
    except (ValueError, UnicodeError) as exc:
        if str(exc) == "API addresses cannot use link-local or ambiguous numeric hosts.":
            raise ValueError(str(exc)) from None
        raise ValueError(error) from None
    return url


def _origin(url):
    """Validate every requested URL, including queries used by real APIs."""
    try:
        if not isinstance(url, str) or any(ord(c) <= 32 or 127 <= ord(c) <= 159 for c in url):
            raise ValueError("Invalid outbound HTTP address.")
        parts = urlsplit(url)
        if parts.fragment or "#" in url or "\\" in url:
            raise ValueError("Invalid outbound HTTP address.")
        validate_api_url(parts._replace(query="", fragment="").geturl(), allow_remote_http=True)
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        return parts.scheme, parts.hostname.lower(), port
    except ValueError as exc:
        raise urllib.error.URLError(str(exc)) from None


def _check_address(host):
    address = ipaddress.ip_address(host)
    address = getattr(address, "ipv4_mapped", None) or address
    if address in _METADATA:
        raise OSError("Outbound HTTP cannot connect to cloud metadata addresses.")
    if (address.is_link_local or address.is_unspecified or address.is_multicast
            or address == ipaddress.ip_address("255.255.255.255")):
        raise OSError("Outbound HTTP cannot connect to link-local, unspecified, multicast or broadcast addresses.")


def _connect(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """Resolve once, check the entire answer, connect to those exact sockaddrs.

    Keep the original connection hostname for Host, TLS SNI and verification.
    Never pass a hostname to socket.connect or perform a second DNS lookup.
    """
    host, port = address
    answers = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not answers:
        raise OSError("Outbound HTTP destination has no addresses.")
    for family, socktype, proto, canonname, sockaddr in answers:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise OSError("Invalid outbound HTTP address family.")
        _check_address(sockaddr[0])
    error = None
    for family, socktype, proto, canonname, sockaddr in answers:
        sock = None
        try:
            sock = socket.socket(family, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            error = exc
            if sock is not None:
                sock.close()
    raise error


class _HTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        _origin(req.full_url)
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        _origin(req.full_url)
        return self.do_open(_HTTPSConnection, req, context=self._context)


class _RedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, protected):
        self.protected = protected

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = _origin(req.full_url), _origin(newurl)
        if old[0] == "https" and new[0] != "https":
            raise urllib.error.URLError("Outbound HTTPS redirects cannot downgrade to HTTP.")
        if old != new and (self.protected or req.data is not None):
            raise urllib.error.URLError("Authenticated or body-bearing HTTP requests cannot redirect to another origin.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_request(request, *, timeout=60, protected=False, context=None):
    """Open one direct request; public cross-origin redirects remain supported.

    `protected` covers every caller-supplied header, including provider-specific
    API key headers. Body-bearing cross-origin redirects are also refused.
    `context` exists for verified synthetic-CA fixtures; production uses defaults.
    """
    _origin(request.full_url)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _HTTPHandler(), _HTTPSHandler(context=context),
        _RedirectHandler(protected))
    return opener.open(request, timeout=timeout)

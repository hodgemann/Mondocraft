"""Explicit request authority, independent of address ownership and proxy claims."""
import ipaddress
from urllib.parse import urlsplit


def loopback(peer):
    try:
        address = ipaddress.ip_address(peer)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return address.is_loopback
    except ValueError:
        return False


def configure(server, role, scheme, hosts):
    server.listener_role = role
    server.listener_scheme = scheme
    server.listener_hosts = frozenset(hosts)
    return server


def local(server, peer):
    return getattr(server, 'listener_role', None) == 'local' and loopback(peer)


def authority(value, scheme):
    if not value or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError('Invalid authority')
    parsed = urlsplit(scheme + '://' + value)
    if (parsed.username is not None or parsed.password is not None or parsed.path
            or parsed.query or parsed.fragment or not parsed.hostname
            or '?' in value or '#' in value or '%' in value or '\\' in value or value.endswith(':')):
        raise ValueError('Invalid authority')
    host = parsed.hostname.lower()
    if host != 'localhost':
        host = str(ipaddress.ip_address(host))
    port = parsed.port
    if port == 0:
        raise ValueError('Invalid port')
    return host, port if port is not None else (443 if scheme == 'https' else 80)


def origin_ok(server, peer, headers):
    role = getattr(server, 'listener_role', None)
    scheme = getattr(server, 'listener_scheme', None)
    if (role, scheme) not in (('local', 'http'), ('lan', 'https')):
        return False
    if role == 'local' and not loopback(peer):
        return False
    if any(k.lower() in ('forwarded', 'x-real-ip') or k.lower().startswith('x-forwarded-') for k in headers):
        return False
    if headers.get('Sec-Fetch-Site') not in (None, 'none', 'same-origin'):
        return False
    hosts = headers.get_all('Host') or []
    origins = headers.get_all('Origin') or []
    if len(hosts) != 1 or len(origins) > 1:
        return False
    try:
        expected = authority(hosts[0], scheme)
        if expected not in {(h, server.server_port) for h in server.listener_hosts}:
            return False
        if origins:
            origin = origins[0]
            prefix = scheme + '://'
            if not origin.startswith(prefix) or authority(origin[len(prefix):], scheme) != expected:
                return False
        return True
    except (ValueError, AttributeError):
        return False

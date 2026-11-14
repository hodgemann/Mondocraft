"""Pure listener authority tests. No sockets, private files or provider calls."""
from email.message import Message
from types import SimpleNamespace
import unittest

import network_boundary as boundary


class AuthorityTests(unittest.TestCase):
    def server(self, role='local', scheme='http', port=8765, hosts=None):
        return boundary.configure(SimpleNamespace(server_port=port), role, scheme,
                                  hosts or {'127.0.0.1', 'localhost'})

    def headers(self, host='127.0.0.1:8765', **extra):
        msg = Message()
        msg['Host'] = host
        for key, value in extra.items():
            msg[key] = value
        return msg

    def test_local_authority_requires_role_and_parsed_loopback(self):
        for peer in ('127.0.0.1', '127.2.3.4', '::1', '::ffff:127.0.0.1'):
            self.assertTrue(boundary.local(self.server(), peer))
            self.assertFalse(boundary.local(self.server('lan', 'https'), peer))
            self.assertFalse(boundary.local(SimpleNamespace(), peer))
        for peer in ('192.168.1.2', '172.18.0.1', '127.attacker', '127.0.0.1.evil', '::ffff:192.168.1.2'):
            self.assertFalse(boundary.local(self.server(), peer))
            self.assertFalse(boundary.origin_ok(self.server(), peer, self.headers()))

    def test_exact_scheme_host_and_effective_port(self):
        srv = self.server()
        self.assertTrue(boundary.origin_ok(srv, '127.0.0.1', self.headers()))
        for host in ('evil.example:8765', '192.168.1.2:8765', '127.0.0.1:80',
                     '127.0.0.1:0', '127.0.0.1:', 'user@127.0.0.1:8765',
                     '127.0.0.1:8765/', '127.0.0.1:8765?', '127.0.0.1:8765#',
                     '127.0.0.1:8765/path', '127.0.0.1:8765\\bad', '127.0.0.1:65536'):
            with self.subTest(host=host):
                self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', self.headers(host)))
        for origin in ('null', 'https://127.0.0.1:8765', 'http://127.0.0.1:80',
                       'http://user@127.0.0.1:8765', 'http://127.0.0.1:8765/',
                       'http://127.0.0.1:8765?x', 'http://127.0.0.1:8765#x',
                       'http://localhost:8765'):
            with self.subTest(origin=origin):
                self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', self.headers(Origin=origin)))
        self.assertTrue(boundary.origin_ok(srv, '127.0.0.1', self.headers(Origin='http://127.0.0.1:8765')))
        srv = self.server('lan', 'https', 443, {'192.168.1.2'})
        self.assertTrue(boundary.origin_ok(srv, '127.0.0.1', self.headers('192.168.1.2', Origin='https://192.168.1.2:443')))
        self.assertFalse(boundary.origin_ok(self.server('lan', 'http'), '127.0.0.1', self.headers()))

    def test_duplicate_headers_proxy_evidence_and_fetch_source(self):
        srv = self.server()
        for name in ('Host', 'Origin'):
            headers = self.headers(Origin='http://127.0.0.1:8765')
            headers[name] = headers[name]
            self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', headers))
        for name in ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Forwarded-Proto', 'X-Real-IP'):
            headers = self.headers(**{name: '127.0.0.1'})
            self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', headers))
        for source in ('cross-site', 'same-site'):
            self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', self.headers(**{'Sec-Fetch-Site': source})))
        self.assertFalse(boundary.origin_ok(SimpleNamespace(), '127.0.0.1', self.headers()))
        self.assertFalse(boundary.origin_ok(srv, '127.0.0.1', Message()))


if __name__ == '__main__':
    unittest.main()

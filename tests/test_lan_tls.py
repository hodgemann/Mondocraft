"""Synthetic TLS identities and real verified loopback requests. No provider generation calls.

Run in an isolated copy: .venv/bin/python -m unittest discover -s tests -p test_lan_tls.py
"""
from datetime import datetime, timedelta, timezone
import http.client
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization
import lan_tls
import network_boundary
from test_remix import Base


class CertificateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.identity = lan_tls.create({'127.0.0.1', '192.0.2.10'})

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name) / 'secrets'

    def install(self, identity=None):
        import private_files
        private_files.atomic_write(self.directory / lan_tls.IDENTITY,
                                   (identity or self.identity).encode(), self.directory)

    def test_rsa_constraints_sans_and_public_export(self):
        i = lan_tls.Identity.decode(self.identity.encode())
        i.validate(hosts={'127.0.0.1', '192.0.2.10'}, leaf_time=True)
        self.assertEqual(i.ca_key.key_size, 3072)
        self.assertNotEqual(i.ca_key.private_numbers(), i.key.private_numbers())
        self.assertEqual((lan_tls._date(i.leaf, "not_valid_after") - lan_tls._date(i.leaf, "not_valid_before")).days, 90)
        self.assertEqual((lan_tls._date(i.ca, "not_valid_after") - lan_tls._date(i.ca, "not_valid_before")).days, 3650)
        self.assertEqual(i.fingerprint, self.identity.fingerprint)
        self.assertNotIn(b'PRIVATE KEY', i.ca_pem)
        with self.assertRaises(ValueError):
            i.validate(hosts={'192.0.2.11'})

    def test_restarts_do_not_rewrite_identity(self):
        self.install()
        path = self.directory / lan_tls.IDENTITY
        before = path.stat().st_mtime_ns
        i = lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.10'})
        self.assertEqual(i.encode(), self.identity.encode())
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)

    def test_public_copy_is_automatic_stable_and_recreated(self):
        self.install()
        public = self.directory.parent / lan_tls.PUBLIC_CA
        identity = lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.10'})
        self.assertEqual(public.read_bytes(), identity.ca_pem)
        self.assertNotIn(b'PRIVATE KEY', public.read_bytes())
        stamp = public.stat().st_mtime_ns
        lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.11'})
        self.assertEqual(public.stat().st_mtime_ns, stamp)
        public.unlink()
        lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.11'})
        self.assertEqual(public.read_bytes(), identity.ca_pem)

    def test_public_export_replaces_symlink_without_touching_target(self):
        target = self.directory.parent / 'outside'
        target.write_bytes(b'untouched')
        public = self.directory.parent / lan_tls.PUBLIC_CA
        public.symlink_to(target)
        lan_tls.export_ca(self.directory, self.identity)
        self.assertFalse(public.is_symlink())
        self.assertEqual(public.read_bytes(), self.identity.ca_pem)
        self.assertEqual(target.read_bytes(), b'untouched')

    def test_address_change_renews_leaf_with_same_ca(self):
        self.install()
        i = lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.11'})
        self.assertEqual(i.ca_pem, self.identity.ca_pem)
        self.assertNotEqual(i.leaf.serial_number, self.identity.leaf.serial_number)
        i.validate(hosts={'127.0.0.1', '192.0.2.11'}, leaf_time=True)
        self.assertEqual(lan_tls.read(self.directory).encode(), i.encode())
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()), [lan_tls.IDENTITY])

    def test_due_leaf_renews_without_changing_ca(self):
        i = lan_tls.create({'127.0.0.1'}, lan_tls._now() - timedelta(days=65))
        self.install(i)
        renewed = lan_tls.prepare(self.directory, {'127.0.0.1'})
        self.assertNotEqual(renewed.leaf.serial_number, i.leaf.serial_number)
        self.assertEqual(renewed.ca_pem, i.ca_pem)

    def test_partial_malformed_or_mismatched_identity_fails_closed(self):
        self.directory.mkdir()
        (self.directory / 'tls-ca.key').write_bytes(b'partial')
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            lan_tls.prepare(self.directory, {'127.0.0.1'})
        (self.directory / 'tls-ca.key').unlink()
        (self.directory / lan_tls.IDENTITY).write_bytes(b'broken')
        with self.assertRaises(ValueError):
            lan_tls.prepare(self.directory, {'127.0.0.1'})
        wrong = lan_tls.Identity(self.identity.key, self.identity.ca, self.identity.key, self.identity.leaf)
        with self.assertRaises(ValueError):
            lan_tls.Identity.decode(wrong.encode())

    def test_failed_stage_preserves_old_identity_and_removes_stages(self):
        self.install()
        before = (self.directory / lan_tls.IDENTITY).read_bytes()
        with patch('lan_tls.private_files.atomic_write', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                lan_tls.prepare(self.directory, {'127.0.0.1', '192.0.2.12'})
        self.assertEqual((self.directory / lan_tls.IDENTITY).read_bytes(), before)
        self.assertEqual([p.name for p in self.directory.iterdir()], [lan_tls.IDENTITY])

    def test_symlink_is_never_followed(self):
        self.directory.mkdir()
        target = Path(self.tmp.name) / 'outside'
        target.write_bytes(b'untouched')
        (self.directory / lan_tls.IDENTITY).symlink_to(target)
        with self.assertRaises(PermissionError):
            lan_tls.prepare(self.directory, {'127.0.0.1'})
        self.assertEqual(target.read_bytes(), b'untouched')

    def test_expired_ca_requires_explicit_reset(self):
        with self.assertRaisesRegex(ValueError, 'CA is expired'):
            self.identity.validate(now=lan_tls._now() + timedelta(days=3651))
        self.install()
        old = self.identity.fingerprint
        new = lan_tls.prepare(self.directory, {'127.0.0.1'}, reset=True)
        self.assertNotEqual(new.fingerprint, old)
        self.assertEqual(lan_tls.read(self.directory).fingerprint, new.fingerprint)
        self.assertEqual((self.directory.parent / lan_tls.PUBLIC_CA).read_bytes(), new.ca_pem)

    def test_leaf_near_ca_expiry_stays_bounded_without_repeated_writes(self):
        self.install()
        near_end = lan_tls._date(self.identity.ca, 'not_valid_after') - timedelta(days=10)
        with patch.object(lan_tls, '_now', side_effect=lambda value=None: value or near_end):
            renewed = lan_tls.prepare(self.directory, {'127.0.0.1'})
            self.assertEqual(lan_tls._date(renewed.leaf, 'not_valid_after'), lan_tls._date(renewed.ca, 'not_valid_after'))
            stamp = (self.directory / lan_tls.IDENTITY).stat().st_mtime_ns
            self.assertEqual(lan_tls.prepare(self.directory, {'127.0.0.1'}).encode(), renewed.encode())
            self.assertEqual((self.directory / lan_tls.IDENTITY).stat().st_mtime_ns, stamp)


class TransportTests(Base):
    def setUp(self):
        super().setUp()
        self.resources = []
        self.patches = [patch.object(self.s, '_secrets_dir', return_value=self.tmp / 'tls-secrets'),
                        patch.object(self.s, 'windows_setup_state', return_value=None),
                        patch.object(self.s, 'lan_address', return_value='192.0.2.10'),
                        patch.dict(self.s.LISTENER, {'srv': None, 'tls': None, 'thread': None, 'identity': None,
                                                   'error': '', 'hosts': frozenset(), 'lan_port': None}, clear=True)]
        for p in self.patches:
            p.start()
        self.local = self.s.local_server(('127.0.0.1', 0), self.s.Handler)
        self.s.LISTENER['srv'] = self.local
        worker = threading.Thread(target=self.local.serve_forever, daemon=True)
        worker.start()
        self.resources.append((self.local, worker))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self.port = sock.getsockname()[1]
        self.s.save_config({'download_dir': str(self.tmp / 'dl'), 'lan_access': True,
                            'lan_https_port': self.port})
        self.s.refresh_lan()
        self.assertEqual(self.s.LISTENER['error'], '')
        self.ca = self.tmp / 'trusted-ca.crt'
        self.ca.write_bytes(self.s.LISTENER['identity'].ca_pem)
        self.context = ssl.create_default_context(cafile=str(self.ca))

    def tearDown(self):
        with self.s._tls_lock:
            self.s._stop_tls()
        for srv, worker in self.resources:
            srv.shutdown()
            srv.server_close()
            worker.join(timeout=10)
        for p in reversed(self.patches):
            p.stop()

    def request(self, path='/api/state', body=None, local=False, headers=None, context=None):
        import json
        conn = (http.client.HTTPConnection('127.0.0.1', self.local.server_port, timeout=5) if local else
                http.client.HTTPSConnection('127.0.0.1', self.port, timeout=5, context=context or self.context))
        try:
            conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers or {})
            r = conn.getresponse()
            return r.status, r.read(), r.headers
        finally:
            conn.close()

    def paired_cookie(self):
        status, _, headers = self.request('/api/pair', {'code': self.s.pairing_code()})
        self.assertEqual(status, 200)
        return headers['Set-Cookie']

    def test_trusted_tls_unpaired_pair_secure_cookie_revoke(self):
        self.assertEqual(self.request()[0], 401)  # LAN-role loopback has no local authority
        cookie = self.paired_cookie()
        for flag in ('__Host-mondocraft_device=', 'Secure', 'HttpOnly', 'SameSite=Strict', 'Path=/'):
            self.assertIn(flag, cookie)
        self.assertNotIn('Domain', cookie)
        token = cookie.split(';')[0]
        status, data, _ = self.request(headers={'Cookie': token})
        self.assertEqual(status, 200)
        self.assertIn(b'"local": false', data)
        self.assertEqual(self.request(headers={'Cookie': token.replace('__Host-', '')})[0], 401)
        for route, body in (('/api/network', None), ('/api/network/certificate', None),
                            ('/api/network', {'on': False}), ('/api/browse-folder', {}),
                            ('/api/network/certificate/reset', {})):
            self.assertEqual(self.request(route, body, headers={'Cookie': token})[0], 403)
        # Chosen trust model retains paired-device folder browsing and administrative settings.
        self.assertEqual(self.request('/api/folders', headers={'Cookie': token})[0], 200)
        self.assertEqual(self.request('/api/options', {'max_generations': 8}, headers={'Cookie': token})[0], 200)
        self.s.remove_device(self.s.load_config()['lan_devices'][0]['id'])
        self.assertEqual(self.request(headers={'Cookie': token})[0], 401)

    def test_local_http_control_and_public_ca_only(self):
        self.assertEqual(self.request(local=True)[0], 200)
        self.assertEqual(self.request('/api/pair', {'code': self.s.pairing_code()}, local=True)[0], 403)
        status, data, headers = self.request('/api/network/certificate', local=True)
        self.assertEqual(status, 200)
        self.assertEqual(data, self.ca.read_bytes())
        self.assertNotIn(b'PRIVATE KEY', data)
        self.assertIn('mondocraft-ca.crt', headers['Content-Disposition'])
        self.assertEqual(self.request('/api/network', local=True)[0], 200)
        self.assertEqual(self.local.server_address[0], '127.0.0.1')
        with self.assertRaises(ValueError):
            self.s.local_server(('0.0.0.0', 0), self.s.Handler)

    def test_verified_tls_refuses_untrusted_wrong_ip_old_protocol_and_plaintext(self):
        with self.assertRaises(ssl.SSLError):
            self.request(context=ssl.create_default_context())
        with socket.create_connection(('127.0.0.1', self.port), timeout=5) as raw:
            with self.assertRaises(ssl.SSLError):
                self.context.wrap_socket(raw, server_hostname='192.0.2.99')
        import warnings
        old = ssl.create_default_context(cafile=str(self.ca))
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            old.minimum_version = ssl.TLSVersion.TLSv1_1
            old.maximum_version = ssl.TLSVersion.TLSv1_1
        old.set_ciphers('DEFAULT:@SECLEVEL=0')  # allow this client to actually send a TLS 1.1 handshake
        with self.assertRaises(ssl.SSLError) as rejected:
            self.request(context=old)
        self.assertNotIn(rejected.exception.reason, ('NO_CIPHERS_AVAILABLE', 'NO_PROTOCOLS_AVAILABLE'))
        self.assertEqual(self.s.LISTENER['tls'].context.minimum_version, ssl.TLSVersion.TLSv1_2)
        with socket.create_connection(('127.0.0.1', self.port), timeout=7) as raw:
            raw.sendall(b'GET /api/state HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
            try:
                self.assertEqual(raw.recv(1024), b'')
            except ConnectionResetError:
                pass

    def test_verified_client_rejects_expired_leaf(self):
        import private_files
        expired = lan_tls.create({'127.0.0.1'}, lan_tls._now() - timedelta(days=91))
        directory = self.tmp / 'expired-tls'
        path = directory / lan_tls.IDENTITY
        private_files.atomic_write(path, expired.encode(), directory)
        # Production context creation refuses expiry. This synthetic adversarial server
        # deliberately bypasses that guard to verify the client's certificate check too.
        with self.assertRaisesRegex(ValueError, 'server certificate is expired'):
            lan_tls.context_from_identity(directory, expired)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(path))
        srv = network_boundary.configure(lan_tls.TLSServer(('127.0.0.1', 0), self.s.Handler, context),
                                          'lan', 'https', {'127.0.0.1'})
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        self.resources.append((srv, worker))
        ca = self.tmp / 'expired-fixture-ca.crt'
        ca.write_bytes(expired.ca_pem)
        client = ssl.create_default_context(cafile=str(ca))
        conn = http.client.HTTPSConnection('127.0.0.1', srv.server_port, timeout=5, context=client)
        try:
            with self.assertRaises(ssl.SSLCertVerificationError) as rejected:
                conn.request('GET', '/')
            self.assertEqual(rejected.exception.verify_code, 10)  # X509_V_ERR_CERT_HAS_EXPIRED
        finally:
            conn.close()

    def test_stalled_handshake_does_not_block_other_clients_or_local(self):
        with socket.create_connection(('127.0.0.1', self.port), timeout=5):
            self.assertEqual(self.request('/')[0], 200)
            self.assertEqual(self.request(local=True)[0], 200)

    def test_bad_authority_and_proxy_headers_are_rejected_on_get_and_post(self):
        for local in (False, True):
            port = self.local.server_port if local else self.port
            scheme = 'http' if local else 'https'
            for headers in ({'X-Forwarded-For': '127.0.0.1'}, {'Forwarded': 'for=127.0.0.1'},
                            {'X-Real-IP': '127.0.0.1'}, {'X-Forwarded-Proto': 'https'},
                            {'Host': f'192.0.2.99:{port}'}, {'Host': f'127.0.0.1:{port + 1}'},
                            {'Origin': f'{"https" if local else "http"}://127.0.0.1:{port}'},
                            {'Origin': f'{scheme}://127.0.0.1:{port}/path'},
                            {'Origin': 'null'}, {'Sec-Fetch-Site': 'cross-site'}):
                for body in (None, {}):
                    self.assertEqual(self.request('/api/state' if body is None else '/api/pair', body,
                                                  local=local, headers=headers)[0], 403, (local, headers))

    def test_toggle_retains_pairs_ca_and_port_failure_keeps_local_alive(self):
        cookie = self.paired_cookie().split(';')[0]
        ca = self.ca.read_bytes()
        self.s.set_lan_access(False)
        self.assertIsNone(self.s.LISTENER['tls'])
        self.assertEqual(self.request(local=True)[0], 200)
        self.s.set_lan_access(True)
        self.assertEqual(self.s.LISTENER['identity'].ca_pem, ca)
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)
        self.s.set_lan_access(False)
        with socket.socket() as busy:
            busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            busy.bind(('0.0.0.0', self.port))
            busy.listen()
            self.s.set_lan_access(True)
            self.assertIsNone(self.s.LISTENER['tls'])
            self.assertIn('Network access could not start', self.s.network_state()['error'])
            self.assertEqual(self.request(local=True)[0], 200)
        self.s.refresh_lan()
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)

    def test_migration_once_and_reset_invalidates_pairs(self):
        cookie = self.paired_cookie().split(';')[0]
        devices = self.s.load_config()['lan_devices']
        code = self.s.pairing_code()
        self.s.migrate_https_pairing()
        self.assertEqual(self.s.pairing_code(), code)
        self.assertEqual(self.s.load_config()['lan_devices'], devices)
        cfg = self.s.load_config()
        cfg.pop('lan_https_migrated')
        self.s.save_config(cfg)
        self.s.migrate_https_pairing()
        self.assertEqual(self.s.load_config()['lan_devices'], [])
        self.assertNotEqual(self.s.pairing_code(), code)
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 401)
        cookie = self.paired_cookie().split(';')[0]
        old_ca = self.ca.read_bytes()
        self.s.reset_lan_certificate()
        self.assertNotEqual(self.s.LISTENER['identity'].ca_pem, old_ca)
        with self.assertRaises(ssl.SSLError):
            self.request()
        self.ca.write_bytes(self.s.LISTENER['identity'].ca_pem)
        self.context = ssl.create_default_context(cafile=str(self.ca))
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 401)

    def test_failed_reset_keeps_identity_listener_and_pair(self):
        cookie = self.paired_cookie().split(';')[0]
        before = (self.tmp / 'tls-secrets' / lan_tls.IDENTITY).read_bytes()
        with patch.object(self.s, '_apply_plan', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                self.s.reset_lan_certificate()
        self.assertEqual((self.tmp / 'tls-secrets' / lan_tls.IDENTITY).read_bytes(), before)
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)

    def test_reset_off_exposes_public_fingerprint_and_download(self):
        import json
        self.s.set_lan_access(False)
        self.s.reset_lan_certificate()
        net = self.s.network_state()
        self.assertFalse(net['on'])
        self.assertTrue(net['certificate']['fingerprint'])
        status, public, _ = self.request('/api/network/certificate', local=True)
        self.assertEqual(status, 200)
        self.assertNotIn(b'PRIVATE KEY', public)
        self.assertEqual(net['certificate']['fingerprint'], lan_tls.read(self.s._secrets_dir()).fingerprint)
        self.assertEqual((self.s._secrets_dir().parent / lan_tls.PUBLIC_CA).read_bytes(), public)

    def test_handler_missing_metadata_nonlocal_peer_and_duplicate_headers(self):
        role = self.local.listener_role
        del self.local.listener_role
        try:
            self.assertEqual(self.request(local=True)[0], 403)
        finally:
            self.local.listener_role = role
        def remote_peer(request, address):
            self.s.Handler(request, ('192.0.2.88', address[1]), self.local)
        with patch.object(self.local, 'finish_request', side_effect=remote_peer):
            self.assertEqual(self.request(local=True)[0], 403)
        for extra in ('Host: 127.0.0.1:%s' % self.port,
                      'Origin: https://127.0.0.1:%s\r\nOrigin: https://127.0.0.1:%s' % (self.port, self.port)):
            with self.context.wrap_socket(socket.socket(), server_hostname='127.0.0.1') as conn:
                conn.connect(('127.0.0.1', self.port))
                conn.sendall(('GET /api/state HTTP/1.1\r\nHost: 127.0.0.1:%s\r\n%s\r\nConnection: close\r\n\r\n' % (self.port, extra)).encode())
                self.assertIn(b' 403 ', conn.recv(1024).split(b'\r\n')[0])

    def test_lan_role_own_and_wsl_peer_never_gain_local_authority(self):
        srv = self.s.LISTENER['tls']
        for peer in ('127.0.0.1', '192.0.2.10', '172.18.0.1'):
            def forwarded(request, address):
                self.s.Handler(request, (peer, address[1]), srv)
            with patch.object(srv, 'finish_request', side_effect=forwarded):
                self.assertEqual(self.request()[0], 401)
        cookie = self.paired_cookie()
        for peer in ('192.0.2.10', '172.18.0.1'):
            def forwarded(request, address):
                self.s.Handler(request, (peer, address[1]), srv)
            with patch.object(srv, 'finish_request', side_effect=forwarded):
                status, data, _ = self.request(headers={'Cookie': cookie})
                import json
                self.assertEqual(status, 200)
                self.assertFalse(json.loads(data)['client']['local'])
                self.assertEqual(self.request('/api/network/certificate', headers={'Cookie':cookie})[0],403)
                self.assertEqual(self.request('/api/network', {'on':False}, headers={'Cookie':cookie})[0],403)

    def test_renewal_address_change_and_shutdown_retain_pairs(self):
        aged = lan_tls.create({'127.0.0.1', '192.0.2.10'}, datetime.now(timezone.utc) - timedelta(days=70))
        self.s._write_private(self.s._secrets_dir() / lan_tls.IDENTITY, aged.encode())
        self.s.refresh_lan()
        self.ca.write_bytes(aged.ca_pem)
        self.context = ssl.create_default_context(cafile=str(self.ca))
        cookie = self.paired_cookie()
        old = self.s.LISTENER['identity']
        due = old.renew({'127.0.0.1', '192.0.2.10'}, datetime.now(timezone.utc) - timedelta(days=70))
        self.s._write_private(self.s._secrets_dir() / lan_tls.IDENTITY, due.encode())
        self.s.refresh_lan()
        self.assertNotEqual(due.leaf.serial_number, self.s.LISTENER['identity'].leaf.serial_number)
        with patch.object(self.s, 'lan_address', return_value='192.0.2.11'):
            self.s.refresh_lan()
            self.s.LISTENER['identity'].validate(hosts={'127.0.0.1', '192.0.2.11'}, leaf_time=True)
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)
        worker, srv = self.s.LISTENER['thread'], self.s.LISTENER['tls']
        self.s._stop_tls()
        self.assertFalse(worker.is_alive())
        self.assertEqual(srv.fileno(), -1)
        self.s.refresh_lan()
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)

    def test_live_restore_activation_and_failure_rollback(self):
        import backup
        import json
        old = self.s.LISTENER['identity']
        cookie = self.paired_cookie()
        old_config = self.s.CONFIG.read_bytes()
        identity_path = self.s._secrets_dir() / lan_tls.IDENTITY
        new = lan_tls.create({'127.0.0.1', '192.0.2.10'})
        files = {'secrets/' + lan_tls.IDENTITY: new.encode()}
        plan = [(identity_path, new.encode()), (self.s.CONFIG, old_config)]
        # Exercise the real transaction and live context. Workspace relocation/reload
        # are covered separately and cannot point this transport fixture at app files.
        with patch.object(self.s, '_restore_plan', side_effect=lambda _files: list(plan)), \
                patch.object(self.s, '_relocate_workspaces', side_effect=lambda p:p), \
                patch.object(self.s, '_reload_after_restore'):
            before_context = self.s.LISTENER['tls'].context
            with patch.object(lan_tls, 'context_from_identity', side_effect=PermissionError('activation failed')):
                with self.assertRaises(PermissionError):
                    self.s.restore_backup(backup.write_zip(files))
            self.assertEqual(identity_path.read_bytes(), old.encode())
            self.assertEqual((identity_path.parent.parent / lan_tls.PUBLIC_CA).read_bytes(), old.ca_pem)
            self.assertEqual(self.s.CONFIG.read_bytes(), old_config)
            self.assertIs(self.s.LISTENER['tls'].context, before_context)
            self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)
            self.s.restore_backup(backup.write_zip(files))
        self.assertEqual(identity_path.read_bytes(), new.encode())
        self.assertEqual((identity_path.parent.parent / lan_tls.PUBLIC_CA).read_bytes(), new.ca_pem)
        self.ca.write_bytes(new.ca_pem)
        trusted = ssl.create_default_context(cafile=str(self.ca))
        self.assertEqual(self.request(headers={'Cookie': cookie}, context=trusted)[0], 200)
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.request(headers={'Cookie': cookie})
        self.assertFalse(list(identity_path.parent.glob('*.restore-*')))

    def test_reset_activation_failure_preserves_identity_pairs_and_context(self):
        cookie = self.paired_cookie()
        old = self.s.LISTENER['identity']
        # Context preparation succeeds, then live activation fails.
        original = lan_tls.context_from_identity
        calls = []
        def fail_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise PermissionError('activation failed')
            return original(*args, **kwargs)
        with patch.object(lan_tls, 'context_from_identity', side_effect=fail_second):
            with self.assertRaises(PermissionError):
                self.s.reset_lan_certificate()
        self.assertEqual(lan_tls.read(self.s._secrets_dir()).encode(), old.encode())
        self.assertEqual((self.s._secrets_dir().parent / lan_tls.PUBLIC_CA).read_bytes(), old.ca_pem)
        self.assertEqual(self.request(headers={'Cookie': cookie})[0], 200)

    def test_ports_validate_against_actual_local_listener(self):
        for value in (True, '9443', 0, 65536, self.local.server_port):
            with self.assertRaises(ValueError):
                self.s.https_port({'listen_port': 8765, 'lan_https_port': value})
            self.assertEqual(self.request('/api/options', {'advanced': {'lan_https_port': value}}, local=True)[0], 400)
        self.assertEqual(self.request('/api/options', {'advanced': {'lan_https_port': 9443}}, local=True)[0], 200)
        self.assertEqual(self.s.LISTENER['tls'].server_port, self.port)  # saved ports apply at restart


if __name__ == '__main__':
    unittest.main()

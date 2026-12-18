"""SEC-06: synthetic DNS, sockets and local HTTP/TLS only; no provider calls.

Run in an isolated tree: .venv/bin/python -m unittest discover -s tests -p test_outbound_http.py
"""
import io
import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.request import Request

import outbound_http as net


def answer(host, port=80):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    addr = (host, port, 0, 0) if family == socket.AF_INET6 else (host, port)
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", addr)


class DestinationTests(unittest.TestCase):
    def test_dns_aliases_mixed_answers_and_mapped_addresses_block_before_socket(self):
        blocked = ("169.254.169.254", "169.254.1.1", "fe80::1", "::ffff:169.254.169.254",
                   "0.0.0.0", "::", "::ffff:0.0.0.0", "224.0.0.1", "ff02::1",
                   "255.255.255.255", "100.100.100.200", "fd00:ec2::254",
                   "::ffff:100.100.100.200")
        for host in blocked:
            for answers in ([answer(host)], [answer("192.0.2.1"), answer(host)]):
                with self.subTest(host=host, mixed=len(answers) > 1), \
                        patch.object(net.socket, "getaddrinfo", return_value=answers), \
                        patch.object(net.socket, "socket") as create:
                    with self.assertRaises(OSError):
                        net._connect(("alias.example", 80), 3)
                    create.assert_not_called()

    def test_dns_rebinding_cannot_change_the_connect_address(self):
        with patch.object(net.socket, "getaddrinfo", side_effect=[
                [answer("192.0.2.20")], [answer("169.254.169.254")]]) as dns, \
                patch.object(net.socket, "socket") as create:
            sock = net._connect(("changes.example", 80), 7)
            dns.assert_called_once_with("changes.example", 80, 0, socket.SOCK_STREAM)
            create.return_value.connect.assert_called_once_with(("192.0.2.20", 80))
            sock.settimeout.assert_called_once_with(7)
            # A later request resolves again and refuses the changed answer.
            with self.assertRaises(OSError):
                net._connect(("changes.example", 80), 7)
            self.assertEqual(create.call_count, 1)

    def test_allowed_local_private_and_public_destinations(self):
        for host in ("127.0.0.1", "::1", "10.0.0.1", "172.16.0.1", "192.168.1.1",
                     "fd00::1", "100.100.100.201", "192.0.2.1", "::ffff:192.168.1.1"):
            with self.subTest(host=host), patch.object(net.socket, "getaddrinfo", return_value=[answer(host)]), \
                    patch.object(net.socket, "socket") as create:
                net._connect(("allowed.example", 80), 2)
                create.return_value.connect.assert_called_once_with(answer(host)[4])

    def test_failed_socket_closes_and_fallback_uses_only_checked_answers(self):
        first, second = Mock(), Mock()
        first.connect.side_effect = OSError("unreachable")
        with patch.object(net.socket, "getaddrinfo", return_value=[answer("::1"), answer("127.0.0.1")]) as dns, \
                patch.object(net.socket, "socket", side_effect=[first, second]):
            self.assertIs(net._connect(("local.example", 80), 2), second)
            dns.assert_called_once()
            first.close.assert_called_once()
            second.connect.assert_called_once_with(("127.0.0.1", 80))

    def test_invalid_urls_never_resolve_or_open_files(self):
        urls = ("file:///etc/passwd", "ftp://example.com/x", "data:text/plain,secret",
                "http://user:pass@example.com", "http://example.com:bad", "http://example.com:",
                "http://2852039166", "http://0xa9fea9fe", "http://127.1", "http://[v1.local]",
                "http://example.com\\@169.254.169.254", "http://example.com/\x00",
                "http://example.com/#fragment", "http://[::ffff:169.254.169.254]/")
        with patch.object(net.socket, "getaddrinfo") as dns:
            for url in urls:
                with self.subTest(url=url), self.assertRaises((URLError, ValueError)):
                    net.open_request(Request(url))
            dns.assert_not_called()

    def test_no_addresses_and_all_connection_failures(self):
        with patch.object(net.socket, "getaddrinfo", return_value=[]), self.assertRaises(OSError):
            net._connect(("empty.example", 80))
        sock = Mock()
        sock.connect.side_effect = OSError("unreachable")
        with patch.object(net.socket, "getaddrinfo", return_value=[answer("192.0.2.1")]), \
                patch.object(net.socket, "socket", return_value=sock):
            with self.assertRaisesRegex(OSError, "unreachable"):
                net._connect(("failed.example", 80))
            sock.close.assert_called_once()

    def test_origins_use_scheme_host_and_effective_port(self):
        self.assertEqual(net._origin("https://EXAMPLE.com/a?q=yes"), net._origin("https://example.com:443/b"))
        self.assertNotEqual(net._origin("https://example.com:0/a"), net._origin("https://example.com/a"))
        redirect = net._RedirectHandler(True)
        for destination in ("https://example.com:444/b", "https://other.example/b"):
            with self.subTest(destination=destination), self.assertRaisesRegex(URLError, "another origin"):
                redirect.redirect_request(Request("https://example.com/a"), None, 302, "", {}, destination)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers)))
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", self.server.target)
            self.end_headers()
            return
        data = b"exact\x00provider\xffbytes"
        self.send_response(418 if self.path == "/error" else 200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        self.first = self.start_server()
        self.second = self.start_server()
        self.url = f"http://127.0.0.1:{self.first.server_port}"
        self.other = f"http://127.0.0.1:{self.second.server_port}"

    def start_server(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.seen = []
        srv.target = "/result"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv

    def test_proxy_environment_and_system_settings_are_not_used(self):
        with patch.dict(os.environ, {"http_proxy": self.other, "https_proxy": self.other,
                                     "all_proxy": self.other, "no_proxy": ""}), \
                patch.object(net.urllib.request, "getproxies", side_effect=AssertionError("proxy discovery")):
            with net.open_request(Request(self.url + "/result?query=yes")) as response:
                self.assertEqual(response.read(), b"exact\x00provider\xffbytes")
        self.assertEqual(len(self.first.seen), 1)
        self.assertEqual(self.second.seen, [])

    def test_same_origin_credentials_survive_and_public_cdn_redirects_work(self):
        with net.open_request(Request(self.url + "/redirect", headers={"X-Key": "synthetic"}), protected=True) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual(self.first.seen[-1][1]["X-Key"], "synthetic")
        self.first.target = self.other + "/result"
        with net.open_request(Request(self.url + "/redirect")) as r:
            self.assertEqual(r.read(), b"exact\x00provider\xffbytes")
        self.assertEqual(len(self.second.seen), 1)

    def test_cross_origin_secrets_and_bodies_never_reach_second_server(self):
        self.first.target = self.other + "/result"
        for kwargs in ({"headers": {"Authorization": "Bearer synthetic"}},
                       {"headers": {"x-key": "synthetic"}},
                       {"headers": {"Custom-Secret": "synthetic"}}, {"data": b"private"}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(URLError, "another origin"):
                net.open_request(Request(self.url + "/redirect", **kwargs), protected=bool(kwargs.get("headers")))
        self.assertEqual(self.second.seen, [])

    def test_redirect_to_dns_metadata_alias_is_checked_before_connect(self):
        self.first.target = "http://metadata.example/latest"
        real_dns = socket.getaddrinfo
        def resolve(host, port, *args):
            return [answer("169.254.169.254", port)] if host == "metadata.example" else real_dns(host, port, *args)
        with patch.object(net.socket, "getaddrinfo", side_effect=resolve), \
                self.assertRaisesRegex(URLError, "link-local"):
            net.open_request(Request(self.url + "/redirect"))
        self.assertEqual(len(self.first.seen), 1)

    def test_redirect_literal_metadata_and_unsupported_schemes_are_refused(self):
        for target in ("http://169.254.169.254/latest", "http://[fd00:ec2::254]/latest",
                       "file:///etc/passwd", "ftp://example.com/data"):
            self.first.target = target
            with self.subTest(target=target), self.assertRaises(URLError):
                net.open_request(Request(self.url + "/redirect"))


class TLSLoopbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import lan_tls
        cls.identity = lan_tls.create({"127.0.0.1"})

    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        pem = Path(self.tmp.name) / "identity.pem"
        pem.write_bytes(self.identity.leaf.public_bytes(serialization.Encoding.PEM) +
                        self.identity.key.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(pem)
        self.sni = []
        ctx.set_servername_callback(lambda sock, name, context: self.sni.append(name))
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.seen = []
        self.srv.target = "/result"
        self.srv.socket = ctx.wrap_socket(self.srv.socket, server_side=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.client = ssl.create_default_context(cadata=self.identity.ca_pem.decode())
        self.url = f"https://127.0.0.1:{self.srv.server_port}"

    def test_real_verified_tls_and_same_origin_redirect(self):
        with net.open_request(Request(self.url + "/redirect"), context=self.client) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual(self.srv.seen[-1][1]["Host"], f"127.0.0.1:{self.srv.server_port}")

    def test_original_hostname_is_verified_after_pinned_dns(self):
        real_dns = socket.getaddrinfo
        def resolve(host, port, *args):
            return real_dns("127.0.0.1" if host == "wrong.example" else host, port, *args)
        with patch.object(net.socket, "getaddrinfo", side_effect=resolve), \
                self.assertRaisesRegex(URLError, "ertificate"):
            net.open_request(Request(self.url.replace("127.0.0.1", "wrong.example")), context=self.client)
        self.assertEqual(self.sni, ["wrong.example"])

    def test_untrusted_ca_is_refused(self):
        with self.assertRaisesRegex(URLError, "ertificate"):
            net.open_request(Request(self.url))

    def test_https_downgrade_is_refused(self):
        self.srv.target = "http://127.0.0.1:1/leak"
        with self.assertRaisesRegex(URLError, "downgrade"):
            net.open_request(Request(self.url + "/redirect"), context=self.client)


# Import Base only after standalone tests; server paths are redirected by Base,
# and this entire suite runs inside the prepared neutral repository copy.
from test_remix import Base


class ServerHTTPTests(Base):
    def test_server_helper_protects_all_provider_header_styles(self):
        for kwargs in ({"key": "synthetic"}, {"headers": {"x-key": "synthetic"}},
                       {"headers": {"Authorization": "Key synthetic"}}, {}):
            with self.subTest(kwargs=kwargs), patch.object(net, "open_request") as opened:
                opened.return_value.__enter__.return_value.status = 200
                opened.return_value.__enter__.return_value.read.return_value = b"unchanged"
                self.assertEqual(self.s.http("GET", "https://example.com/result", **kwargs), (200, b"unchanged"))
                self.assertEqual(opened.call_args.kwargs["protected"], bool(kwargs))

    def test_loaded_or_environment_urls_cannot_bypass_connection_checks(self):
        # http receives URLs after settings/env/restore selection, without save.
        with patch.object(net.socket, "getaddrinfo", return_value=[answer("169.254.169.254")]), \
                patch.object(net.socket, "socket") as create:
            with self.assertRaisesRegex(self.s.WSError, "link-local"):
                self.s.http("GET", "https://alias.example/balance", key="synthetic")
            create.assert_not_called()

    def test_http_errors_keep_existing_status_and_raw_bytes_contract(self):
        from urllib.error import HTTPError
        err = HTTPError("https://example.com", 429, "limited", {}, io.BytesIO(b"unchanged\x00error"))
        with patch.object(net, "open_request", side_effect=err):
            self.assertEqual(self.s.http("GET", "https://example.com"), (429, b"unchanged\x00error"))

    def test_response_headers_are_reported_only_when_asked_for(self):
        from email.message import Message
        from urllib.error import HTTPError
        reply = Message()
        reply["X-Result-Blocked"] = "true"
        with patch.object(net, "open_request") as opened:
            opened.return_value.__enter__.return_value.status = 200
            opened.return_value.__enter__.return_value.read.return_value = b"image"
            opened.return_value.__enter__.return_value.headers = reply
            headers = {}
            self.assertEqual(self.s.http("POST", "https://example.com/generate", response_headers=headers),
                             (200, b"image"))
            self.assertEqual(headers, {"x-result-blocked": "true"})
            self.assertEqual(self.s.http("POST", "https://example.com/generate"), (200, b"image"))
        err = HTTPError("https://example.com", 422, "refused", reply, io.BytesIO(b"refused"))
        with patch.object(net, "open_request", side_effect=err):
            headers = {}
            self.assertEqual(self.s.http("POST", "https://example.com/edit", response_headers=headers), (422, b"refused"))
            self.assertEqual(headers, {"x-result-blocked": "true"})

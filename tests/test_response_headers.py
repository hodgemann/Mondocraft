"""Security headers on every answer: JSON, HTML, script, file, byte-range and error responses.

Framing is limited to the app's own origin (the 3D viewer is an iframe of the page), never refused outright."""
import http.client
import threading
import struct
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from test_remix import Base

EXPECTED = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "SAMEORIGIN",
    "Content-Security-Policy": "frame-ancestors 'self'",
}


class ResponseHeaders(Base):
    def setUp(self):
        super().setUp()
        self.srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def get(self, path, headers=None, method="GET", body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            r = conn.getresponse()
            data = r.read()
            return r, data
        finally:
            conn.close()

    def assertSecure(self, r):
        for k, v in EXPECTED.items():
            self.assertEqual(r.getheader(k), v, k)
        self.assertEqual(len(r.headers.get_all("X-Content-Type-Options")), 1)  # sent once, not doubled
        for v in r.headers.get_all("X-Frame-Options") + r.headers.get_all("Content-Security-Policy"):
            self.assertNotIn("DENY", v)
            self.assertNotIn("'none'", v)

    def test_json(self):
        r, _ = self.get("/api/upcoming")
        self.assertEqual(r.status, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("application/json"))
        self.assertSecure(r)

    def test_json_error(self):
        r, _ = self.get("/no-such-page")
        self.assertEqual(r.status, 404)
        self.assertSecure(r)

    def test_page_viewer_and_script(self):
        for path, ctype in (("/", "text/html"), ("/viewer3d.html", "text/html"), ("/ui_core.js", "text/javascript"), ("/tooltips.js", "text/javascript"), ("/themes.js", "text/javascript"), ("/themes.css", "text/css")):
            with self.subTest(path=path):
                r, _ = self.get(path)
                self.assertEqual(r.status, 200)
                self.assertTrue(r.getheader("Content-Type").startswith(ctype))
                self.assertSecure(r)

    def test_favicon_is_available_before_pairing_with_all_tab_sizes(self):
        # Like the page itself, its icon loads on a remote device's pairing screen.
        import ssl
        import lan_tls
        import network_boundary
        directory = self.tmp / 'favicon-tls'
        identity = lan_tls.prepare(directory, {'127.0.0.1'})
        ca = self.tmp / 'favicon-ca.crt'
        ca.write_bytes(identity.ca_pem)
        srv = network_boundary.configure(lan_tls.TLSServer(('127.0.0.1', 0), self.s.Handler,
            lan_tls.context_from_identity(directory, identity)), 'lan', 'https', {'127.0.0.1'})
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        conn = http.client.HTTPSConnection('127.0.0.1', srv.server_port,
                                           context=ssl.create_default_context(cafile=str(ca)), timeout=10)
        try:
            with patch.object(self.s, 'lan_enabled', return_value=True), \
                    patch.object(self.s, 'device_paired', return_value=False):
                conn.request('GET', '/favicon.ico')
                r = conn.getresponse()
                data = r.read()
        finally:
            conn.close()
            srv.shutdown()
            srv.server_close()
            worker.join(timeout=10)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "image/vnd.microsoft.icon")
        self.assertEqual(data, (self.s.APP / "favicon.ico").read_bytes())
        self.assertEqual(struct.unpack_from("<HHH", data), (0, 1, 3))
        self.assertEqual({tuple(data[6 + 16 * i:8 + 16 * i]) for i in range(3)},
                         {(16, 16), (32, 32), (48, 48)})
        self.assertSecure(r)

    def test_post_and_refused_post(self):
        r, _ = self.get("/api/discounts/dismiss", {"Content-Type": "application/json"}, "POST", b"{}")
        self.assertEqual(r.status, 200)
        self.assertSecure(r)
        r, _ = self.get("/api/discounts/dismiss", {"Transfer-Encoding": "chunked"}, "POST", b"0\r\n\r\n")
        self.assertEqual(r.status, 501)
        self.assertSecure(r)

    def _register(self, name, data):
        f = self.tmp / name
        f.write_bytes(data)
        self.s.ALLOWED_FILES.add(str(f))
        self.addCleanup(self.s.ALLOWED_FILES.discard, str(f))
        return str(f)

    def test_file_whole_and_range_keep_their_types(self):
        from urllib.parse import quote
        cases = {"a.png": "image/png", "a.jpg": "image/jpeg", "a.webp": "image/webp", "a.mp4": "video/mp4",
                 "a.webm": "video/webm", "a.glb": "model/gltf-binary", "a.gltf": "model/gltf+json"}
        for name, mime in cases.items():
            p = quote(self._register(name, b"0123456789"))
            with self.subTest(name=name):
                r, data = self.get("/file?p=" + p)
                self.assertEqual((r.status, r.getheader("Content-Type"), data), (200, mime, b"0123456789"))
                self.assertSecure(r)
                r, data = self.get("/file?p=" + p, {"Range": "bytes=2-4"})
                self.assertEqual((r.status, r.getheader("Content-Type"), data), (206, mime, b"234"))
                self.assertEqual(r.getheader("Content-Range"), "bytes 2-4/10")
                self.assertSecure(r)
                r, _ = self.get("/file?p=" + p, {"Range": "bytes=50-"})
                self.assertEqual(r.status, 416)
                self.assertSecure(r)

    def test_file_url_named_after_the_file_keeps_the_name(self):
        from urllib.parse import quote
        p = quote(self._register("Cat ünd dog.png", b"0123456789"))
        r, data = self.get("/file/" + quote("Cat ünd dog.png") + "?p=" + p)
        self.assertEqual((r.status, r.getheader("Content-Type"), data), (200, "image/png", b"0123456789"))
        self.assertEqual(r.getheader("Content-Disposition"), "inline; filename*=UTF-8''Cat%20%C3%BCnd%20dog.png")

    def test_svg_result_is_sandboxed(self):
        # Nano Banana 3 SVG Layering saves an SVG; opened on its own it must not run script in this origin.
        p = self._register("layers.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>")
        r, _ = self.get("/file?p=" + p)
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "image/svg+xml"))
        self.assertEqual(r.headers.get_all("Content-Security-Policy"), ["sandbox", "frame-ancestors 'self'"])
        r, _ = self.get("/file?p=" + self._register("plain.png", b"0123456789"))
        self.assertEqual(r.headers.get_all("Content-Security-Policy"), ["frame-ancestors 'self'"])


if __name__ == "__main__":
    import unittest
    unittest.main()

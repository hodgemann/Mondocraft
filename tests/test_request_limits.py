"""Incoming request bodies: Content-Length checks, size limits, incomplete and stalled uploads.

Every case talks to a local Handler over a real socket and sends only a few bytes: the limits are checked
against the announced Content-Length, so no large body is ever built."""
import json
import socket
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from test_remix import Base


class RequestLimits(Base):
    def setUp(self):
        super().setUp()
        self.srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def raw(self, path, headers, body=b"", close_write=True, timeout=10):
        """Send a hand-made POST and return (status, json body)."""
        port = self.srv.server_port
        head = f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n"
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
            c.sendall(head.encode() + body)
            if close_write:
                c.shutdown(socket.SHUT_WR)
            data = b""
            while b"\r\n\r\n" not in data or len(data.split(b"\r\n\r\n", 1)[1]) < self._length(data):
                chunk = c.recv(65536)
                if not chunk:
                    break
                data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(rest or b"{}")

    @staticmethod
    def _length(data):
        for line in data.split(b"\r\n\r\n", 1)[0].split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                return int(line.split(b":")[1])
        return 1 << 30

    def test_normal_json_post_still_works_and_keeps_the_connection(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        try:
            for _ in range(2):  # the same connection answers twice
                conn.request("POST", "/api/discounts/dismiss", body=b"{}", headers={"Content-Type": "application/json"})
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 200)
        finally:
            conn.close()

    def test_archive_upload_above_one_gib_is_streamed_without_size_rejection(self):
        for path in ('/api/backup/restore', '/api/workspaces/import'):
            # Announce 2 GiB, send only a tiny prefix. Acceptance followed by the
            # incomplete-upload error proves there is no size rejection or large allocation.
            status, body = self.raw(path, [('Content-Length', str(2 << 30))], b'PK')
            self.assertEqual(status, 400)
            self.assertIn('incomplete', body['error'])
            with self.s.archive_operation():
                pass  # failed upload released the shared gate

    def test_archive_gate_refuses_before_upload_and_releases(self):
        for path in ('/api/backup/restore', '/api/workspaces/import'):
            with self.s.archive_operation():
                status, body = self.raw(path, [('Content-Length', '1000000')], close_write=False)
            self.assertEqual(status, 409)
            self.assertIn('Another archive', body['error'])
            status, body = self.raw(path, [('Content-Length', '1000')], b'x')
            self.assertEqual(status, 400)
            self.assertIn('incomplete', body['error'])

    def test_archive_upload_uses_file_and_cleans_up(self):
        for path, method in (('/api/backup/restore', '_restore_result'), ('/api/workspaces/import', '_import_workspace_result')):
            captured = []
            def receive(handler, stream):
                captured.append(Path(stream.name))
                self.assertEqual(stream.read(), b'synthetic archive')
                return {'ok': True}, 200
            with patch.object(self.s.Handler, method, receive), patch.object(self.s, 'read_body', side_effect=AssertionError('buffered')):
                status, body = self.raw(path, [('Content-Length', '17')], b'synthetic archive')
            self.assertEqual(status, 200)
            self.assertTrue(body['ok'])
            for _ in range(100):
                if not captured[0].parent.exists():
                    break
                time.sleep(0.01)
            self.assertFalse(captured[0].parent.exists())

    def test_missing_content_length_reads_an_empty_body(self):
        status, _ = self.raw("/api/discounts/dismiss", [])
        self.assertEqual(status, 200)

    def test_malformed_content_length_is_refused(self):
        for bad in ("abc", "-5", "+5", "5_0", "1e3", " ", "12345678901234567890"):
            with self.subTest(bad=bad):
                status, body = self.raw("/api/discounts/dismiss", [("Content-Length", bad)])
                self.assertEqual(status, 400)
                self.assertIn("Content-Length", body["error"])

    def test_conflicting_content_lengths_are_refused(self):
        status, _ = self.raw("/api/discounts/dismiss", [("Content-Length", "2"), ("Content-Length", "3")], b"{}")
        self.assertEqual(status, 400)

    def test_transfer_encoding_is_refused(self):
        status, body = self.raw("/api/discounts/dismiss", [("Transfer-Encoding", "chunked")], b"2\r\n{}\r\n0\r\n\r\n")
        self.assertEqual(status, 501)
        self.assertIn("Content-Length", body["error"])

    def test_oversized_bodies_get_413_before_anything_is_read(self):
        cases = [("/api/discounts/dismiss", self.s.JSON_BODY_LIMIT + 1),
                 ("/api/generate", self.s.GENERATE_BODY_LIMIT + 1),
                 ("/api/frame-source", self.s.FRAME_SOURCE_LIMIT + 1)]
        folder = Path(tempfile.gettempdir()) / "mondocraft-frames"
        before = set(folder.iterdir()) if folder.exists() else set()
        for path, size in cases:
            with self.subTest(path=path):
                # the socket stays open for writing: the answer must come without waiting for the body
                status, body = self.raw(path, [("Content-Length", str(size))], close_write=False)
                self.assertEqual(status, 413)
                self.assertIn("too large", body["error"])
        self.assertEqual(set(folder.iterdir()) if folder.exists() else set(), before)

    def test_model_source_keeps_its_400_mb_allowance(self):
        mb = 1024 * 1024
        status, body = self.raw("/api/model-source", [("Content-Length", str(300 * mb)), ("X-File-Name", "a.glb")], b"glTF")
        self.assertEqual(status, 400)  # accepted size, then found incomplete
        self.assertIn("incomplete", body["error"])
        status, body = self.raw("/api/model-source", [("Content-Length", str(400 * mb + 1)), ("X-File-Name", "a.glb")],
                                close_write=False)
        self.assertEqual(status, 413)

    def test_generate_accepts_bodies_above_the_plain_json_limit(self):
        status, body = self.raw("/api/generate", [("Content-Length", str(self.s.JSON_BODY_LIMIT * 5))], b"{")
        self.assertEqual(status, 400)
        self.assertIn("incomplete", body["error"])

    def test_incomplete_json_body_is_refused(self):
        status, body = self.raw("/api/discounts/dismiss", [("Content-Length", "50")], b"{}")
        self.assertEqual(status, 400)
        self.assertIn("incomplete", body["error"])

    def test_incomplete_video_upload_leaves_no_file(self):
        folder = Path(tempfile.gettempdir()) / "mondocraft-frames"
        before = set(folder.iterdir()) if folder.exists() else set()
        keys = set(self.s.FRAME_SOURCES)
        status, body = self.raw("/api/frame-source", [("Content-Length", "1000")], b"x" * 10)
        self.assertEqual(status, 400)
        self.assertIn("incomplete", body["error"])
        self.assertEqual(set(folder.iterdir()), before)
        self.assertEqual(set(self.s.FRAME_SOURCES), keys)

    def test_empty_video_upload_is_refused(self):
        status, _ = self.raw("/api/frame-source", [("Content-Length", "0")])
        self.assertEqual(status, 400)

    def test_complete_video_upload_is_stored_byte_for_byte(self):
        status, body = self.raw("/api/frame-source", [("Content-Length", "5")], b"\x00\x01vid")
        self.assertEqual(status, 200)
        self.assertEqual(self.s.FRAME_SOURCES[body["src"]].read_bytes(), b"\x00\x01vid")

    def test_stalled_upload_times_out_and_leaves_no_file(self):
        folder = Path(tempfile.gettempdir()) / "mondocraft-frames"
        before = set(folder.iterdir()) if folder.exists() else set()
        with patch.object(self.s.Handler, "timeout", 0.3):
            status, body = self.raw("/api/frame-source", [("Content-Length", "1000")], b"x" * 10, close_write=False)
            self.assertEqual(status, 408)
            self.assertIn("stopped", body["error"])
            status, _ = self.raw("/api/discounts/dismiss", [("Content-Length", "100")], b"{", close_write=False)
            self.assertEqual(status, 408)
        self.assertEqual(set(folder.iterdir()), before)


class ReadHelpers(Base):
    def test_copy_body_reads_in_bounded_pieces(self):
        import io
        server = self.s
        reads = []

        class Stream(io.BytesIO):
            def read(self, n=-1):
                reads.append(n)
                return super().read(n)
        out = io.BytesIO()
        server.copy_body(Stream(b"a" * (3 << 20)), 3 << 20, out)
        self.assertEqual(out.getvalue(), b"a" * (3 << 20))
        self.assertTrue(all(0 < n <= 1 << 20 for n in reads))


if __name__ == "__main__":
    unittest.main()

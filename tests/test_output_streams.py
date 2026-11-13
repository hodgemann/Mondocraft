"""Startup output checks. Run: python -m unittest discover -s tests -p test_output_streams.py"""
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server


class OutputStreamTests(unittest.TestCase):
    def test_redirected_streams_write_utf8_and_replace_surrogates(self):
        buffers = [io.BytesIO(), io.BytesIO()]
        streams = [io.TextIOWrapper(b, encoding="ascii", newline="\n") for b in buffers]
        try:
            with patch.object(sys, "stdout", streams[0]), patch.object(sys, "stderr", streams[1]):
                server.configure_output_streams()
                for stream in streams:
                    print("downloads → café 日本 \ud800", file=stream, flush=True)
            for buffer in buffers:
                self.assertEqual(buffer.getvalue(), "downloads → café 日本 ?\n".encode("utf-8"))
        finally:
            for stream in streams:
                stream.close()

    def test_absent_and_substituted_streams(self):
        for substitute in (None, io.StringIO(), object(), type("Stream", (), {"reconfigure": None})()):
            with self.subTest(stream=type(substitute).__name__):
                working = Mock()
                with patch.object(sys, "stdout", substitute), patch.object(sys, "stderr", working):
                    server.configure_output_streams()
                working.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")

    def test_rejected_reconfiguration_does_not_skip_other_stream(self):
        for error in (OSError, ValueError, TypeError, AttributeError):
            failing, working = Mock(), Mock()
            failing.reconfigure.side_effect = error("unavailable")
            with patch.object(sys, "stdout", failing), patch.object(sys, "stderr", working):
                server.configure_output_streams()
            working.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")

    def test_main_configures_output_before_parsing_arguments(self):
        events = []
        def stop_before_startup():
            events.append("arguments")
            raise SystemExit(0)
        with patch.object(server, "configure_output_streams", side_effect=lambda: events.append("output")), \
                patch.object(server.argparse.ArgumentParser, "parse_args", side_effect=stop_before_startup):
            with self.assertRaises(SystemExit):
                server.main()
        self.assertEqual(events, ["output", "arguments"])

    def test_import_preserves_host_streams_and_redirected_output_is_utf8(self):
        result = subprocess.run(
            [sys.executable, "-c", "import sys; before = [(s.encoding, s.errors) for s in (sys.stdout, sys.stderr)]; "
             "import server; assert before == [(s.encoding, s.errors) for s in (sys.stdout, sys.stderr)]; "
             "server.configure_output_streams(); "
             "print('downloads \\u2192 caf\\u00e9'); print('error \\u2192 \\u65e5', file=sys.stderr)"],
            cwd=server.APP, env={**os.environ, "PYTHONIOENCODING": "ascii:strict", "PYTHONUTF8": "0"},
            capture_output=True, timeout=30, check=True)
        self.assertEqual(result.stdout.decode("utf-8").splitlines(), ["downloads → café"])
        self.assertEqual(result.stderr.decode("utf-8").splitlines(), ["error → 日"])


if __name__ == "__main__":
    unittest.main()

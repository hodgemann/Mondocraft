"""Version label tests (no network). Run: python3 -m unittest tests.test_version"""
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_version_file_is_semver_and_heads_the_changelog(self):
        version = server.app_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        first = re.search(r"^- \*\*(\d+\.\d+\.\d+)\*\*", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(first.group(1), version)

    def test_page_shows_the_version_in_its_label(self):
        page = server.page_html().decode("utf-8")
        self.assertIn(f'<small id="version" class="offline-ok" data-tooltip="Mondocraft version">'
                      f'<a href="https://github.com/hodgemann/Mondocraft" target="_blank" '
                      f'rel="noopener noreferrer">Mondocraft v{server.app_version()}</a></small>', page)
        self.assertEqual(page.count('id="version"'), 1)

    def test_no_version_file_leaves_the_label_empty(self):
        with patch.object(server, "app_version", return_value=""):
            self.assertIn('<small id="version" class="offline-ok"></small>', server.page_html().decode("utf-8"))

    def test_theme_startup_id_is_stable_until_server_restarts(self):
        marker = f'data-startup="{server.STARTUP_ID}"'
        self.assertIn(marker, server.page_html().decode())
        self.assertIn(marker, server.page_html().decode())
        with patch.object(server, "STARTUP_ID", "next-start"):
            page = server.page_html().decode()
            self.assertIn('<script src="/themes.js" data-startup="next-start"></script>', page)
            self.assertNotIn(marker, page)

    def test_polling_response_carries_the_current_startup_id(self):
        handler = object.__new__(server.Handler)
        with patch.object(handler, "_send") as send:
            handler._json([])
            self.assertEqual(send.call_args.kwargs["extra"]["X-Mondocraft-Startup"], server.STARTUP_ID)
            with patch.object(server, "STARTUP_ID", "restarted"):
                handler._json([])
            self.assertEqual(send.call_args.kwargs["extra"]["X-Mondocraft-Startup"], "restarted")


if __name__ == "__main__":
    unittest.main()

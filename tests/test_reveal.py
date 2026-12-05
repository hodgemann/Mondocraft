"""The folder button's reveal command (no network, no private files): each platform's command shape, the generated-output
registration check in reveal_file, and the local-only gate on /api/reveal. Run: python3 -m unittest tests.test_reveal"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


def wsl_run(stdout):
    def fake(args, **kwargs):
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=stdout, stderr="")
    return fake


class RevealCommandTests(unittest.TestCase):
    def test_windows_selects_through_the_encoded_powershell_script(self):
        cmd, shell = server.reveal_command("/x/a.png", system="windows")
        self.assertFalse(shell)
        self.assertEqual(cmd[0], "powershell.exe")
        self.assertIn("-EncodedCommand", cmd)
        script = base64.b64decode(cmd[-1]).decode("utf-16-le")
        self.assertIn("$p = '/x/a.png'", script)
        self.assertIn("explorer.exe", script)

    def test_mac_reveals_with_open(self):
        cmd, shell = server.reveal_command("/x/a.png", system="mac")
        self.assertEqual((cmd, shell), (["open", "-R", "/x/a.png"], False))

    def test_wsl_encodes_the_explorer_select_script(self):
        with patch("subprocess.run", side_effect=wsl_run("E:\\down\\a.png\n")) as run:
            cmd, shell = server.reveal_command("/mnt/e/down/a.png", system="wsl")
        run.assert_called_once_with(["wslpath", "-w", "/mnt/e/down/a.png"],
                                    capture_output=True, text=True, check=True)
        self.assertFalse(shell)
        self.assertEqual(cmd[0], "powershell.exe")
        self.assertIn("-EncodedCommand", cmd)
        script = base64.b64decode(cmd[-1]).decode("utf-16-le")
        self.assertIn("$p = 'E:\\down\\a.png'", script)
        self.assertIn("explorer.exe", script)
        self.assertIn("'/select,\"{0}\"' -f $p", script)

    def test_wsl_keeps_awkward_characters_inside_the_quoted_path(self):
        awkward = "/x/a b'c%d.png"
        with patch("subprocess.run", side_effect=wsl_run("E:\\down\\a b'c%d.png\n")):
            cmd, _ = server.reveal_command(awkward, system="wsl")
        script = base64.b64decode(cmd[-1]).decode("utf-16-le")
        self.assertIn("$p = 'E:\\down\\a b''c%d.png'", script)   # _ps_quote doubles the apostrophe
        self.assertIn("'/select,\"{0}\"' -f $p", script)

    def test_wsl_is_the_detected_default_here(self):
        with patch.object(server, "_is_wsl", return_value=True), \
                patch("subprocess.run", side_effect=wsl_run("E:\\down\\a.png\n")):
            cmd, shell = server.reveal_command("/mnt/e/down/a.png")
        self.assertEqual(cmd[0], "powershell.exe")
        self.assertFalse(shell)

    def test_linux_prefers_the_managers_with_a_select_flag(self):
        cmd, shell = server.reveal_command("/x/a.png", system="linux", has=lambda n: n == "nautilus")
        self.assertEqual((cmd, shell), (["nautilus", "--select", "/x/a.png"], False))
        cmd, shell = server.reveal_command("/x/a.png", system="linux", has=lambda n: n == "dolphin")
        self.assertEqual((cmd, shell), (["dolphin", "--select", "/x/a.png"], False))
        cmd, shell = server.reveal_command("/x/a.png", system="linux", has=lambda n: n == "caja")
        self.assertEqual(cmd, ["caja", "--select", Path("/x/a.png").as_uri()])   # caja selects from a file URI
        self.assertEqual(cmd[1:], ["--select", "file:///x/a.png"])
        cmd, _ = server.reveal_command("/x/a.png", system="linux", has=lambda n: n in ("dolphin", "nautilus", "caja"))
        self.assertEqual(cmd[0], "nautilus")   # nautilus is tried first

    def test_linux_falls_back_to_opening_the_folder(self):
        for exe in ("thunar", "nemo", "pcmanfm", "xdg-open"):
            cmd, shell = server.reveal_command("/x/a.png", system="linux", has=lambda n: n == exe)
            self.assertEqual((cmd, shell), ([exe, "/x"], False))   # the parent folder; none of them selects a file
        cmd, _ = server.reveal_command("/x/a.png", system="linux", has=lambda n: n in ("thunar", "xdg-open"))
        self.assertEqual(cmd[0], "thunar")   # thunar is tried before xdg-open

    def test_linux_without_any_folder_window_returns_none(self):
        self.assertIsNone(server.reveal_command("/x/a.png", system="linux", has=lambda n: False))


class RevealFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        fd, self.file = tempfile.mkstemp(dir=self.tmp.name, suffix=".png")
        os.close(fd)
        self.jobs = patch.object(server, "JOBS", {"j": {"files": [self.file]}})
        self.jobs.start()
        self.addCleanup(self.jobs.stop)

    def test_an_unregistered_path_is_refused(self):
        with patch.object(server, "ALLOWED_FILES", set()):
            with self.assertRaises(ValueError) as caught:
                server.reveal_file(self.file)
        self.assertEqual(str(caught.exception), "That file is not one of the generated images or videos.")

    def test_a_registered_file_outside_every_job_is_refused(self):
        with patch.object(server, "JOBS", {"j": {"files": ["/x/other.png"]}}), \
                patch.object(server, "ALLOWED_FILES", {self.file}):
            with self.assertRaises(ValueError):
                server.reveal_file(self.file)

    def test_a_registered_file_opens_in_the_folder_window(self):
        with patch.object(server, "ALLOWED_FILES", {self.file}), \
                patch.object(server, "reveal_command", return_value=(["xdg-open", self.tmp.name], False)) as rc, \
                patch("subprocess.Popen") as popen:
            popen.return_value.wait.return_value = 0
            server.reveal_file(self.file)
        rc.assert_called_once_with(self.file)
        popen.assert_called_once_with(["xdg-open", self.tmp.name], shell=False,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        popen.return_value.wait.assert_called_once_with()

    def test_a_failed_helper_is_reported(self):
        with patch.object(server, "ALLOWED_FILES", {self.file}), \
                patch.object(server, "reveal_command", return_value=(["xdg-open", self.tmp.name], False)), \
                patch("subprocess.Popen") as popen:
            popen.return_value.wait.return_value = 1
            with self.assertRaises(ValueError) as caught:
                server.reveal_file(self.file)
        self.assertEqual(str(caught.exception), "The folder window did not open on this computer.")

    def test_no_folder_window_is_refused(self):
        with patch.object(server, "ALLOWED_FILES", {self.file}), \
                patch.object(server, "reveal_command", return_value=None):
            with self.assertRaises(ValueError) as caught:
                server.reveal_file(self.file)
        self.assertEqual(str(caught.exception), "This computer has no folder window to open.")

    def test_reveal_works_on_the_mondocraft_computer_only(self):
        srv = server.local_server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def post():
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/reveal",
                                         data=json.dumps({"file": self.file}).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e)

        # a paired device from another computer: _allowed passes, the local gate must still refuse
        with patch.object(server.Handler, "_local", lambda self: False), \
                patch.object(server.Handler, "_allowed", lambda self, path: True):
            code, payload = post()
        self.assertEqual(code, 403)
        self.assertEqual(payload["error"], "This works on the Mondocraft computer only.")


if __name__ == "__main__":
    unittest.main()
"""Backup and restore (Options → Backup): what the zip holds, password protection, and a restore that changes
nothing unless it completes. Uses a temporary program folder and config. No network.
Run: python3 -m unittest tests.test_backup"""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import backup  # noqa: E402
import server  # noqa: E402


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.app = Path(tempfile.mkdtemp())
        sec = self.app / "secrets"
        sec.mkdir()
        self.patches = [
            patch.object(server, "APP", self.app), patch.object(server, "CONFIG", self.app / "config.json"),
            patch.object(server, "WORKSPACES_DIR", self.app / "workspaces"),
            patch.object(server, "PROMPT_KEY", sec / "prompts.key"),
            patch.object(server, "KEYFILE", sec / "wavespeed.enc"), patch.object(server, "AUTOFILE", sec / "wavespeed.auto"),
            patch.object(server, "MACHINE_KEY", sec / "machine.key"),
            patch.object(server, "API_CONNECTIONS", sec / "apis.enc"),
            patch.object(server, "API_CONNECTION_KEY", sec / "apis.key"),
            patch.object(server, "REFURLS", self.app / "refurls.json"),
            patch.object(server, "MODEL_UPDATES_FILE", self.app / "model_updates.json"),
            patch.object(server, "REF_CACHE", self.app / "ref_cache"),
            patch.object(server, "BATCHES", {}), patch.object(server, "JOBS", {}),
            patch.object(server, "PROMPT_SUCCESSES", {}), patch.object(server, "IMAGE_PROMPT_USES", {}),
            patch.object(server, "RECORDED_JOBS", set()), patch.object(server, "ALLOWED_FILES", set()),
            patch.object(server, "_session_key", None), patch.object(server, "warm_remix", lambda: None)]
        for p in self.patches:
            p.start()
        for name in ("PROMPTS", "HISTORY", "REMIX_REJECTIONS", "PROMPT_REJECTIONS", "ACTIVE_WORKSPACE", "BASE", "SITE"):
            self.addCleanup(setattr, server, name, getattr(server, name))
        self.downloads = self.app / "downloads"
        server.save_config({"download_dir": str(self.downloads)})
        server.use_workspace()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def fill(self):
        """A main workspace and a second one with prompts, history, keys and generated files."""
        server.save_prompt("a fox in the snow at dawn", "gpt2")
        server.add_api_connection("Example", "https://api.example.com", "key-123")
        server.remember_key("ws-key")
        (self.app / "refurls.json").write_text("{}")
        self.downloads.mkdir(exist_ok=True)
        (self.downloads / "made.png").write_bytes(b"png")
        ws = server.new_workspace("Second")["list"][1]
        server.save_prompt("a lighthouse in fog", "gpt2")
        server.HISTORY.write_text(json.dumps({"job": "j1", "model": "gpt2", "prompt": "a lighthouse in fog",
                                              "path": str(self.app / "gone.png")}) + "\n")
        (Path(ws["folder"]) / "made.png").write_bytes(b"png")
        server.update_workspace(ws["id"], {"theme": "sage"})
        server.select_workspace("main")
        return ws

    def snapshot(self):
        return {str(p.relative_to(self.app)): p.read_bytes() for p in sorted(self.app.rglob("*"))
                if p.is_file() and not p.name.endswith(".zip")}

    def zip_names(self, path, password=None):
        return set(backup.read_zip(Path(path).read_bytes(), password))

    def test_backup_holds_own_files_but_no_generations(self):
        ws = self.fill()
        path = Path(server.make_backup()["path"])
        self.assertEqual(path.parent, self.downloads)
        self.assertTrue(path.name.startswith("mondocraft-backup-"))
        names = self.zip_names(path)
        self.assertEqual(names, {"mondocraft-backup.json", "config.json", "prompts.json", "refurls.json",
                                 "secrets/apis.enc", "secrets/apis.key", "secrets/machine.key", "secrets/wavespeed.auto",
                                 f"workspace-files/{ws['id']}/prompts.json", f"workspace-files/{ws['id']}/history.jsonl"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_backup_goes_to_program_folder_when_download_folder_fails(self):
        (self.app / "afile").write_text("x")
        server.save_config({"download_dir": str(self.app / "afile" / "sub")})
        self.assertEqual(Path(server.make_backup()["path"]).parent, self.app)

    def test_password_round_trip_restores_every_file(self):
        self.fill()
        before = self.snapshot()
        path = server.make_backup("pässwörd")["path"]
        with self.assertRaises(backup.PasswordNeeded):
            backup.read_zip(Path(path).read_bytes())
        with self.assertRaises(backup.WrongPassword):
            backup.read_zip(Path(path).read_bytes(), "wrong")
        theme_before = [w["theme"] for w in server.workspaces()]
        server.update_workspace(server.workspaces()[1]["id"], {"theme": "cardinal"})
        server.save_prompt("a later prompt", "gpt2")
        (self.app / "secrets" / "extra.key").write_text("later")
        (self.app / "prompts.json").unlink()
        server.select_workspace(server.workspaces()[1]["id"])
        result = server.restore_backup(Path(path).read_bytes(), "pässwörd")
        self.assertEqual(result["unreadable"], [])
        after = self.snapshot()
        self.assertEqual(after, before)   # the extra key is gone, the deleted prompts are back, nothing left over
        self.assertEqual(server.ACTIVE_WORKSPACE, "main")   # the restored config's workspace is in use
        self.assertEqual([p["text"] for p in server.list_prompts()], ["a fox in the snow at dawn"])
        self.assertEqual(server.key_status(), "ready")
        self.assertEqual([w["theme"] for w in server.workspaces()], theme_before)
        self.assertEqual(theme_before, ["", "sage"])   # colour themes come back too

    def test_foreign_or_bad_zip_changes_nothing(self):
        self.fill()
        before = self.snapshot()
        good = backup.read_zip(Path(server.make_backup()["path"]).read_bytes())
        for files in ({**good, "../evil.txt": b"x"}, {**good, "secrets/sub/x": b"x"}, {"a.txt": b"x"},
                      {k: v for k, v in good.items() if k != "mondocraft-backup.json"}):
            with self.assertRaises(ValueError):
                server.restore_backup(backup.write_zip(files))
        with self.assertRaises(ValueError):
            server.restore_backup(b"not a zip")
        self.assertEqual(self.snapshot(), before)

    def test_failed_swap_puts_old_files_back(self):
        self.fill()
        data = Path(server.make_backup()["path"]).read_bytes()
        server.save_prompt("a later prompt", "gpt2")
        before = self.snapshot()
        real, calls = Path.replace, []

        def flaky(p, target):
            calls.append(p)
            if len(calls) == 5:
                raise OSError("disk full")
            return real(p, target)
        with patch.object(Path, "replace", flaky), self.assertRaises(OSError):
            server.restore_backup(data)
        self.assertEqual(self.snapshot(), before)

    def test_missing_workspace_folder_moves_into_program_folder(self):
        (self.app / "afile").write_text("x")
        ws = server.new_workspace("Away", str(self.app / "elsewhere"))["list"][1]
        server.save_prompt("a quiet harbour", "gpt2")
        files = backup.read_zip(Path(server.make_backup()["path"]).read_bytes())
        cfg = json.loads(files["config.json"])
        cfg["workspaces"][0]["folder"] = str(self.app / "afile" / "gone")   # a folder that cannot be made here
        files["config.json"] = json.dumps(cfg).encode()
        server.restore_backup(backup.write_zip(files))
        moved = self.app / "workspaces" / ws["id"]
        self.assertEqual(server.workspaces()[1]["folder"], str(moved))
        self.assertIn("a quiet harbour", (moved / "prompts.json").read_text())

    def test_unreadable_keys_are_named(self):
        self.fill()
        files = backup.read_zip(Path(server.make_backup()["path"]).read_bytes())
        del files["secrets/apis.key"], files["secrets/machine.key"]
        result = server.restore_backup(backup.write_zip(files))
        self.assertEqual(result["unreadable"], ["WaveSpeed", "API connections"])

    def test_plain_zip_is_standard(self):
        self.fill()
        with zipfile.ZipFile(io.BytesIO(Path(server.make_backup()["path"]).read_bytes())) as z:
            self.assertIsNone(z.testzip())


class ZipFormatTests(unittest.TestCase):
    def test_aes_round_trip_and_tamper(self):
        files = {"a.json": b'{"x": 1}', "b/empty": b"", "c.bin": bytes(range(256)) * 3000}
        data = backup.write_zip(files, "pw")
        self.assertEqual(backup.read_zip(data, "pw"), files)
        bad = bytearray(data)
        bad[len(data) // 2] ^= 1
        with self.assertRaises(ValueError):
            backup.read_zip(bytes(bad), "pw")


if __name__ == "__main__":
    unittest.main()

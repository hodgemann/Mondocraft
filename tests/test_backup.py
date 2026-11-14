"""Backup and restore (Options → Backup): what the zip holds, password protection, and a restore that changes
nothing unless it completes. Uses a temporary program folder and config. No network.
Run: python3 -m unittest tests.test_backup"""
import io
import json
import struct
import zlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, MagicMock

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

    def test_restore_accepts_files_above_16_mib_and_total_above_64_mib(self):
        # Generate neutral, valid text; never read a real catalog. Whitespace lets
        # this test exercise byte sizes without generating millions of objects.
        padding = b' ' * (17 << 20)
        files = server.backup_files()
        large = {'prompts.json': padding + b'[]',
                 'remix_rejections.json': padding + b'[]',
                 'prompt_rejections.json': padding + b'{}',
                 'history.jsonl': padding + b'\n'}
        files.update(large)
        archive = backup.write_zip(files)
        server.restore_backup(archive)
        for name, expected in large.items():
            path = self.app / name
            self.assertEqual(path.stat().st_size, len(expected))
            self.assertEqual(path.read_bytes(), expected)

    def test_tls_identity_plain_and_encrypted_backup_restore(self):
        import lan_tls
        identity = lan_tls.create({'127.0.0.1', '192.0.2.10'})
        path = self.app / 'secrets' / lan_tls.IDENTITY
        for password in (None, 'neutral-backup-password'):
            with self.subTest(encrypted=bool(password)):
                server._write_private(path, identity.encode())
                files = server.backup_files()
                self.assertEqual(files['secrets/' + lan_tls.IDENTITY], identity.encode())
                archive = backup.write_zip(files, password)
                path.write_bytes(b'replaced synthetic identity')
                server.restore_backup(archive, password)
                self.assertEqual(lan_tls.read(path.parent).encode(), identity.encode())

    def test_activation_failure_rolls_back_and_cleanup_failure_keeps_committed_files(self):
        path = self.app / 'secrets' / 'tls-identity.pem'
        server._write_private(path, b'old synthetic identity')
        def fail():
            raise PermissionError('synthetic activation failure')
        with self.assertRaises(PermissionError):
            server._apply_plan([(path, b'new synthetic identity')], activate=fail)
        self.assertEqual(path.read_bytes(), b'old synthetic identity')
        original = Path.unlink
        def fail_cleanup(source, *a, **k):
            if source.name.endswith('.restore-old'):
                raise PermissionError('synthetic cleanup failure')
            return original(source, *a, **k)
        with patch.object(Path, 'unlink', fail_cleanup):
            server._apply_plan([(path, b'new synthetic identity')])
        self.assertEqual(path.read_bytes(), b'new synthetic identity')
        with self.assertRaises(FileExistsError):
            server._apply_plan([(path, b'next synthetic identity')])
        self.assertEqual(path.read_bytes(), b'new synthetic identity')

    def test_malformed_tls_restore_changes_nothing(self):
        import lan_tls
        files = server.backup_files()
        files['secrets/' + lan_tls.IDENTITY] = b'broken TLS identity'
        before = self.snapshot()
        with self.assertRaises(ValueError):
            server.restore_backup(backup.write_zip(files))
        self.assertEqual(self.snapshot(), before)

    def test_tls_identity_rollback_keeps_old_bytes(self):
        import lan_tls
        old = lan_tls.create({'127.0.0.1'})
        path = self.app / 'secrets' / lan_tls.IDENTITY
        server._write_private(path, old.encode())
        before = self.snapshot()
        original = Path.replace
        def fail_new_config(source, target):
            if source.name == 'config.json.restore-new':
                raise PermissionError('synthetic commit failure')
            return original(source, target)
        with patch.object(Path, 'replace', fail_new_config):
            with self.assertRaises(PermissionError):
                server._apply_plan([(path, b'synthetic replacement'), (server.CONFIG, b'{}')])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(lan_tls.read(path.parent).encode(), old.encode())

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

    def test_expansion_error_changes_nothing(self):
        self.fill()
        data = bytearray(Path(server.make_backup()["path"]).read_bytes())
        central = data.index(b'PK\x01\x02')
        data[central + 16] ^= 1  # bad CRC, even though the declared size is valid
        before = self.snapshot()
        with self.assertRaises(ValueError):
            server.restore_backup(bytes(data))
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

    def test_secret_stages_and_originals_are_private_before_swap(self):
        secret = self.app / "secrets" / "synthetic.key"
        secret.write_bytes(b"old")
        secret.chmod(0o644)
        real = Path.replace
        observed = []
        def inspect(path, target):
            if path.name.endswith(".restore-new"):
                old = secret.with_name(secret.name + ".restore-old")
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(old.stat().st_mode & 0o777, 0o600)
                self.assertEqual(secret.parent.stat().st_mode & 0o777, 0o700)
                observed.append(True)
            return real(path, target)
        with patch.object(Path, "replace", inspect):
            server._apply_plan([(secret, b"new")])
        self.assertEqual(secret.read_bytes(), b"new")
        self.assertEqual(observed, [True])

    def test_secret_permission_failure_discards_all_stages(self):
        a, b = (self.app / "secrets" / name for name in ("first.key", "second.key"))
        a.write_bytes(b"first")
        b.write_bytes(b"second")
        real = server.private_files.protect_existing
        def fail(path, directory):
            if path == b:
                raise PermissionError("ACL denied")
            real(path, directory)
        with patch.object(server.private_files, "protect_existing", fail), self.assertRaises(PermissionError):
            server._apply_plan([(a, b"new first"), (b, b"new second")])
        self.assertEqual(a.read_bytes(), b"first")
        self.assertEqual(b.read_bytes(), b"second")
        self.assertFalse(list(a.parent.glob("*.restore-*")))

    def test_secret_stage_failure_after_partial_write_removes_attempt(self):
        secret = self.app / "secrets" / "synthetic.key"
        secret.write_bytes(b"old")
        with patch.object(server.private_files.os, "fdopen", side_effect=PermissionError("write denied")):
            with self.assertRaises(PermissionError):
                server._apply_plan([(secret, b"new")])
        self.assertEqual(secret.read_bytes(), b"old")
        self.assertFalse(list(secret.parent.glob("*.restore-*")))

    def test_secret_restore_rejects_link_without_touching_target(self):
        secret = self.app / "secrets" / "synthetic.key"
        target = self.app / "external.key"
        target.write_bytes(b"outside")
        secret.symlink_to(target)
        with self.assertRaises(PermissionError):
            server._apply_plan([(secret, b"new")])
        self.assertEqual(target.read_bytes(), b"outside")
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)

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
    def test_sizes_and_passwords(self):
        for password in (None, "pw"):
            with self.subTest(password=password), patch.object(backup, "CHUNK", 32):
                files = {"a": b"1234", "b": b"5678", "empty": b""}
                data = backup.write_zip(files, password)
                self.assertEqual(backup.read_zip(data, password), files)
                for files in ({"a": b"123456789"}, {"a": b"1234", "b": b"56789"}):
                    self.assertEqual(backup.read_zip(backup.write_zip(files, password), password), files)
                if password:
                    with self.assertRaises(backup.PasswordNeeded):
                        backup.read_zip(data)
                    with self.assertRaises(backup.WrongPassword):
                        backup.read_zip(data, "wrong")

    def test_aes_size_and_completion(self):
        packed = zlib.compress(b'hello')[2:-4]
        original = backup._ctr
        # Authenticate malformed inner streams, so size/completion checks are
        # exercised after a valid HMAC instead of only testing authentication.
        for method, malformed, size in ((zipfile.ZIP_DEFLATED, packed[:-1], 5),
                                        (zipfile.ZIP_STORED, b'hi', 1)):
            def encrypt(key, _data):
                return original(key, malformed)
            with patch.object(backup, '_ctr', encrypt):
                data = backup.write_zip({'a': b'x' * size}, 'pw')
            with patch.object(backup, '_aes_method', return_value=method), self.assertRaises(ValueError):
                backup.read_zip(data, 'pw')
        self.assertEqual(backup.read_zip(backup.write_zip({'empty': b''}, 'pw'), 'pw'), {'empty': b''})

    def test_forged_deflate_has_bounded_internal_calls(self):
        data = bytearray(backup.write_zip({"a": b"A" * (1 << 20)}))
        central = data.index(b"PK\x01\x02")
        for offset, value in ((22, 1), (central + 24, 1),
                              (14, zlib.crc32(b"A")), (central + 16, zlib.crc32(b"A"))):
            struct.pack_into("<I", data, offset, value)
        original = zlib.decompressobj
        limits = []
        class Bounded:
            def __init__(self, *args):
                self.inner = original(*args)
            def decompress(self, data, max_length=0):
                limits.append(max_length)
                self_test.assertGreater(max_length, 0)
                self_test.assertLessEqual(max_length, max(4096, 17))
                return self.inner.decompress(data, max_length)
            def __getattr__(self, name):
                return getattr(self.inner, name)
        self_test = self
        with patch.object(backup, "CHUNK", 17), patch.object(zlib, "decompressobj", Bounded):
            self.assertEqual(backup.read_zip(bytes(data)), {"a": b"A"})
        self.assertTrue(limits)

    def test_unsupported_methods_before_open(self):
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", method) as z:
                z.writestr("a", b"hello")
            with patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("opened")):
                with self.assertRaisesRegex(ValueError, "compression method"):
                    backup.read_zip(buf.getvalue())

    def test_legacy_crypto_reads_bounded_and_closes(self):
        info = zipfile.ZipInfo('a')
        info.flag_bits, info.file_size = 1, 8
        archive = MagicMock()
        member = archive.open.return_value.__enter__.return_value
        for content, succeeds in ((b'12345678', True), (b'123456789', False)):
            source, out, sizes = io.BytesIO(content), io.BytesIO(), []
            def read(n):
                sizes.append(n)
                self.assertGreater(n, 0)
                self.assertLessEqual(n, 3)
                return source.read(n)
            member.read.side_effect = read
            with patch.object(backup, 'CHUNK', 3):
                if succeeds:
                    self.assertEqual(backup._stage_member(archive, info, None, 'pw', out, 8), 8)
                    self.assertEqual(out.getvalue(), content)
                else:
                    with self.assertRaises(ValueError):
                        backup._stage_member(archive, info, None, 'pw', out, 8)
            self.assertTrue(sizes)
            archive.open.assert_called_with(info, pwd=b'pw')
            archive.open.return_value.__exit__.assert_called()

    def test_duplicate_names_are_all_validated(self):
        buf = io.BytesIO()
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for _ in range(3):
                    z.writestr("same", b"ab")
        original = backup._stage_member
        budgets = []
        def read(z, info, source, password, out, budget):
            budgets.append(budget)
            return original(z, info, source, password, out, budget)
        with patch.object(backup, "_stage_member", read):
            self.assertEqual(backup.read_zip(buf.getvalue()), {"same": b"ab"})
        self.assertEqual(budgets, [2, 2, 2])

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

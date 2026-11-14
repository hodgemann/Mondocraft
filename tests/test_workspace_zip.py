"""Workspace ZIP export and import: one workspace and its saved prompts, never keys or secrets, plain-text prompt files even from
an encrypted workspace, outputs byte for byte only when asked, no absolute local paths. Uses a temporary program
folder and config, small generated fixtures. No network. Run: python3 -m unittest tests.test_workspace_zip"""
import http.client
import io
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


class WorkspaceExportTests(unittest.TestCase):
    def setUp(self):
        self.app = Path(tempfile.mkdtemp())
        (self.app / "secrets").mkdir()
        self.patches = [
            patch.object(server, "APP", self.app), patch.object(server, "CONFIG", self.app / "config.json"),
            patch.object(server, "WORKSPACES_DIR", self.app / "workspaces"),
            patch.object(server, "PROMPT_KEY", self.app / "secrets" / "prompts.key"),
            patch.object(server, "REF_CACHE", self.app / "ref_cache"),
            patch.object(server, "BATCHES", {}), patch.object(server, "JOBS", {}),
            patch.object(server, "PROMPT_SUCCESSES", {}), patch.object(server, "IMAGE_PROMPT_USES", {}),
            patch.object(server, "RECORDED_JOBS", set()), patch.object(server, "ALLOWED_FILES", set()),
            patch.object(server, "warm_remix", lambda: None)]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        for name in ("PROMPTS", "HISTORY", "REMIX_REJECTIONS", "PROMPT_REJECTIONS", "ACTIVE_WORKSPACE"):
            self.addCleanup(setattr, server, name, getattr(server, name))
        server.use_workspace()
        (self.app / "secrets" / "tls-identity.pem").write_bytes(b"synthetic-TLS-signing-key")
        (self.app / "secrets" / "wavespeed.enc").write_bytes(b"MGL1-secret-key-bytes")
        self.wid = server.new_workspace("Shared set")["active"]
        server.update_workspace(self.wid, {"theme": server.theme_choices()[0]})
        server.save_prompt("a quiet busy harbor, no text", "gpt2")
        self.out_dir = self.app / "renders"
        self.out_dir.mkdir()
        self.image = self.out_dir / "harbor.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4)
        other = self.app / "elsewhere"
        other.mkdir()
        self.image2 = other / "harbor.png"   # same name in another folder: kept apart in the zip
        self.image2.write_bytes(b"\x89PNG second")
        for i, img in enumerate((self.image, self.image2)):
            server._record_history(dict(path=str(img), batch=f"b{i}", job=f"j{i}", model="gpt2",
                                        prompt="a quiet busy harbor, no text", created=1,
                                        draft={"refs": [str(self.image), "https://example.com/r.png"]}))

    def export(self, downloads=False):
        path = Path(server.export_workspace(self.wid, downloads)["path"])
        self.assertEqual(path.parent, Path(server.load_config()["download_dir"]))
        with zipfile.ZipFile(path) as z:
            return path, {i.filename: i for i in z.infolist()}, {n: z.read(n) for n in z.namelist()}

    def test_contents_without_downloads(self):
        path, infos, files = self.export()
        self.assertTrue(path.name.startswith("mondocraft-workspace-Shared-set-"))
        manifest = json.loads(files["mondocraft-workspace.json"])
        self.assertEqual(manifest["kind"], "workspace")
        self.assertEqual(manifest["format"], 1)
        self.assertEqual(manifest["workspace"], {"name": "Shared set", "theme": server.theme_choices()[0]})
        self.assertFalse(manifest["downloads"])
        self.assertEqual(list(files)[0], "mondocraft-workspace.json")
        self.assertEqual(set(files), {"mondocraft-workspace.json", "prompts.json", "history.jsonl"})
        self.assertEqual([p["text"] for p in json.loads(files["prompts.json"])], ["a quiet busy harbor, no text"])
        entries = [json.loads(line) for line in files["history.jsonl"].decode().splitlines()]
        # without the outputs, each path stays relative to its root (here the program folder)
        self.assertEqual([e["path"] for e in entries], ["{app}/renders/harbor.png", "{app}/elsewhere/harbor.png"])
        self.assertEqual(entries[0]["draft"]["refs"], ["{app}/renders/harbor.png", "https://example.com/r.png"])
        self.assertFalse(any("roots" in e for e in entries))
        self.assertEqual(manifest["paths"], {})

    def test_no_secrets_settings_or_absolute_paths(self):
        _, _, files = self.export(True)
        blob = b"".join(files.values())
        self.assertNotIn(b"MGL1-secret-key-bytes", blob)
        self.assertNotIn(b"synthetic-TLS-signing-key", blob)
        self.assertFalse(any("tls-" in name for name in files))
        self.assertNotIn(str(self.app).encode(), blob)
        self.assertFalse(any(n.startswith(("secrets/", "/", "..")) or n == "config.json" for n in files))
        self.assertNotIn(b"download_dir", blob)

    def test_downloads_only_when_ticked_and_byte_for_byte(self):
        _, infos, files = self.export(False)
        self.assertFalse(any(n.startswith("downloads/") for n in files))
        _, infos, files = self.export(True)
        self.assertEqual(files["downloads/harbor.png"], self.image.read_bytes())
        self.assertEqual(files["downloads/harbor (2).png"], self.image2.read_bytes())
        self.assertEqual(infos["downloads/harbor.png"].compress_type, zipfile.ZIP_STORED)
        manifest = json.loads(files["mondocraft-workspace.json"])
        self.assertTrue(manifest["downloads"])
        self.assertEqual(manifest["paths"], {"downloads/harbor.png": "{app}/renders/harbor.png",
                                             "downloads/harbor (2).png": "{app}/elsewhere/harbor.png"})
        entries = [json.loads(line) for line in files["history.jsonl"].decode().splitlines()]
        self.assertEqual([e["path"] for e in entries], ["downloads/harbor.png", "downloads/harbor (2).png"])

    def test_missing_output_is_left_out(self):
        self.image2.unlink()
        _, _, files = self.export(True)
        self.assertIn("downloads/harbor.png", files)
        self.assertNotIn("downloads/harbor (2).png", files)

    def test_encrypted_workspace_exports_plain_text(self):
        server.set_prompt_encryption(True)
        self.assertTrue(server.PROMPTS.read_bytes().startswith(server.PROMPT_MAGIC))
        _, _, files = self.export()
        self.assertEqual(json.loads(files["prompts.json"])[0]["text"], "a quiet busy harbor, no text")
        self.assertEqual(json.loads(files["history.jsonl"].decode().splitlines()[0])["batch"], "b0")
        self.assertNotIn(server.PROMPT_MAGIC, b"".join(files.values()))
        self.assertTrue(server.PROMPTS.read_bytes().startswith(server.PROMPT_MAGIC))   # the workspace stays encrypted

    def test_other_workspace_and_unknown_keys(self):
        server.select_workspace("main")
        server.write_prompt_file(server.workspace_paths(server.workspaces()[1])["prompts"], json.dumps(
            [dict(id="a", text="a rotating ceramic bowl", kind="video", model="seedance25", harvest={"origin": "x"})]))
        server.save_prompt("main prompt stays home", "gpt2")
        _, _, files = self.export()
        self.assertEqual(json.loads(files["prompts.json"])[0]["harvest"], {"origin": "x"})
        self.assertNotIn(b"main prompt stays home", b"".join(files.values()))
        self.assertIn("history.jsonl", files)

    def test_unknown_workspace(self):
        with self.assertRaisesRegex(ValueError, "No such workspace"):
            server.export_workspace("gone")

    def test_http_route(self):
        srv = server.local_server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/workspaces/export", body=json.dumps({"id": self.wid, "downloads": True}))
        response = conn.getresponse()
        body = json.loads(response.read())
        self.assertEqual(response.status, 200)
        with zipfile.ZipFile(body["path"]) as z:
            self.assertIn("downloads/harbor.png", z.namelist())


def _program(app: Path) -> list:
    """Patches that make `app` the program folder of a fresh Mondocraft, as on another computer."""
    (app / "secrets").mkdir(parents=True, exist_ok=True)
    return [patch.object(server, "APP", app), patch.object(server, "CONFIG", app / "config.json"),
            patch.object(server, "WORKSPACES_DIR", app / "workspaces"),
            patch.object(server, "PROMPT_KEY", app / "secrets" / "prompts.key"),
            patch.object(server, "REF_CACHE", app / "ref_cache"),
            patch.object(server, "BATCHES", {}), patch.object(server, "JOBS", {}),
            patch.object(server, "PROMPT_SUCCESSES", {}), patch.object(server, "IMAGE_PROMPT_USES", {}),
            patch.object(server, "RECORDED_JOBS", set()), patch.object(server, "ALLOWED_FILES", set()),
            patch.object(server, "warm_remix", lambda: None)]


class _TwoComputers(unittest.TestCase):
    """Export on one computer (program folder A); the tests import on another (program folder B)."""
    def setUp(self):
        for name in ("PROMPTS", "HISTORY", "REMIX_REJECTIONS", "PROMPT_REJECTIONS", "ACTIVE_WORKSPACE"):
            self.addCleanup(setattr, server, name, getattr(server, name))
        self.a, self.b = Path(tempfile.mkdtemp()) / "pc-a", Path(tempfile.mkdtemp()) / "pc-b"
        self.start(self.a)
        self.wid = server.new_workspace("Shared set")["active"]
        self.theme = server.theme_choices()[0]
        server.update_workspace(self.wid, {"theme": self.theme})
        server.save_prompt("a quiet busy harbor, no text", "gpt2")
        server.write_prompt_file(server.PROMPTS, json.dumps(json.loads(server.read_prompt_file(server.PROMPTS)) + [
            dict(id="h1", text="a rotating ceramic bowl", kind="video", model="seedance25", harvest={"origin": "x"})]))
        server.write_prompt_file(server.REMIX_REJECTIONS, json.dumps([{"text": "a rejected remix"}]))
        server._write_private(server.PROMPT_REJECTIONS, json.dumps({"abc": 2}).encode())
        out = self.a / "renders"
        out.mkdir()
        self.image = out / "harbor.png"
        self.image.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4)
        server._record_history(dict(path=str(self.image), batch="b0", job="j0", model="gpt2",
                                    prompt="a quiet busy harbor, no text", created=1,
                                    draft={"refs": ["file:" + str(self.image), "https://example.com/r.png"]}))
        self.zips = {d: Path(server.export_workspace(self.wid, d)["path"]).read_bytes() for d in (False, True)}
        self.stop()
        self.start(self.b)

    def start(self, app):
        self.patches = _program(app)
        for p in self.patches:
            p.start()
        server.use_workspace()

    def stop(self):
        for p in reversed(self.patches):
            p.stop()

    def tearDown(self):
        self.stop()

    def imported(self, state):
        ws = next(w for w in state["list"] if w["id"] == state["active"])
        return ws, server.workspace_paths(ws)


class WorkspaceImportTests(_TwoComputers):
    """Import as a new workspace."""

    def test_round_trip_without_downloads(self):
        state = server.import_workspace(self.zips[False])
        ws, paths = self.imported(state)
        self.assertEqual((ws["name"], ws["theme"], ws["save_dir"]), ("Shared set", self.theme, ""))
        self.assertEqual(Path(ws["folder"]), self.b / "workspaces" / "shared-set")
        self.assertEqual(state["imported"], {"name": "Shared set", "prompts": 2, "outputs": 0, "mode": "new"})
        prompts = json.loads(server.read_prompt_file(paths["prompts"]))
        self.assertEqual([p["text"] for p in prompts], ["a quiet busy harbor, no text", "a rotating ceramic bowl"])
        self.assertEqual(prompts[1]["harvest"], {"origin": "x"})
        self.assertEqual(json.loads(server.read_prompt_file(paths["remix_rejections"])), [{"text": "a rejected remix"}])
        self.assertEqual(json.loads(paths["prompt_rejections"].read_text()), {"abc": 2})
        entry = server.history_entries(paths["history"])[0]
        # no output in the zip: it points where it sits relative to its root, here B's program folder
        self.assertEqual(entry["path"], str(self.b / "renders" / "harbor.png"))
        raw = json.loads(server.read_history_lines(path=paths["history"])[0])
        self.assertEqual(raw["path"], "{app}/renders/harbor.png")
        self.assertFalse((Path(ws["folder"]) / "downloads").exists())
        self.assertEqual(server.ACTIVE_WORKSPACE, ws["id"])
        self.assertNotIn(str(self.a), json.dumps(server.load_config()))

    def test_round_trip_with_downloads(self):
        state = server.import_workspace(self.zips[True])
        ws, paths = self.imported(state)
        copied = Path(ws["folder"]) / "downloads" / "harbor.png"
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        self.assertEqual(state["imported"]["outputs"], 1)
        entry = server.history_entries(paths["history"])[0]
        self.assertEqual(entry["path"], str(copied))
        self.assertEqual(entry["draft"]["refs"], ["file:" + str(copied), "https://example.com/r.png"])
        self.assertIn(str(copied), server.ALLOWED_FILES)   # the switch loaded its results
        self.assertEqual(server.BATCHES["b0"]["jobs"], ["j0"])

    def test_chosen_folder_and_taken_name_and_folder(self):
        server.new_workspace("Shared set")
        mine = self.b / "elsewhere" / "team"
        mine.mkdir(parents=True)
        (mine / "prompts.json").write_text("[]")   # holds a workspace's files already: left alone
        state = server.import_workspace(self.zips[True], "new", str(mine))
        ws, paths = self.imported(state)
        self.assertEqual(ws["name"], "Shared set (2)")
        self.assertEqual(Path(ws["folder"]), self.b / "elsewhere" / "team-2")
        self.assertEqual((mine / "prompts.json").read_text(), "[]")
        again = server.import_workspace(self.zips[True], "new", str(mine))
        ws2, _ = self.imported(again)
        self.assertEqual((ws2["name"], Path(ws2["folder"]).name), ("Shared set (3)", "team-3"))

    def test_existing_output_is_never_overwritten(self):
        folder = self.b / "fresh"
        (folder / "downloads").mkdir(parents=True)
        (folder / "downloads" / "harbor.png").write_bytes(b"mine")
        ws, paths = self.imported(server.import_workspace(self.zips[True], "new", str(folder)))
        self.assertEqual((folder / "downloads" / "harbor.png").read_bytes(), b"mine")
        self.assertEqual((folder / "downloads" / "harbor (2).png").read_bytes(), self.image.read_bytes())
        entry = server.history_entries(paths["history"])[0]
        self.assertEqual(entry["path"], str(folder / "downloads" / "harbor (2).png"))

    def test_encrypted_target_encrypts_imported_files(self):
        server.set_prompt_encryption(True)
        ws, paths = self.imported(server.import_workspace(self.zips[False]))
        self.assertTrue(paths["prompts"].read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertTrue(paths["history"].read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertEqual(json.loads(server.read_prompt_file(paths["prompts"]))[0]["text"], "a quiet busy harbor, no text")

    def test_other_workspaces_keys_and_settings_unchanged(self):
        server.save_prompt("main prompt stays home", "gpt2")
        (self.b / "secrets" / "wavespeed.enc").write_bytes(b"key")
        before_main = server.PROMPTS.read_bytes()
        cfg = server.load_config()
        server.import_workspace(self.zips[True])
        after = server.load_config()
        self.assertEqual(server.workspace_paths(server.workspaces()[0])["prompts"].read_bytes(), before_main)
        self.assertEqual((self.b / "secrets" / "wavespeed.enc").read_bytes(), b"key")
        self.assertEqual({k: v for k, v in after.items() if k not in ("workspaces", "workspace")},
                         {k: v for k, v in cfg.items() if k not in ("workspaces", "workspace")})

    def bad(self, files: dict, msg: str):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, d in files.items():
                z.writestr(n, d)
        before = sorted(p for p in self.b.rglob("*"))
        cfg = server.load_config()
        with self.assertRaisesRegex(ValueError, msg):
            server.import_workspace(buf.getvalue())
        self.assertEqual(sorted(p for p in self.b.rglob("*")), before)
        self.assertEqual(server.load_config(), cfg)

    def test_expansion_error_changes_nothing(self):
        import backup
        before = {str(p): p.read_bytes() for p in self.b.rglob("*") if p.is_file()}
        cfg = server.load_config()
        damaged = bytearray(self.zips[False])
        damaged[damaged.index(b'PK\x01\x02') + 16] ^= 1
        with self.assertRaises(ValueError):
            server.import_workspace(bytes(damaged))
        self.assertEqual(server.load_config(), cfg)
        self.assertEqual({str(p): p.read_bytes() for p in self.b.rglob("*") if p.is_file()}, before)

    def test_encrypted_update_streams_added_prompts_and_rejections(self):
        import backup
        server.set_prompt_encryption(True)
        state = server.import_workspace(self.zips[False])
        target = state['active']
        files = backup.read_zip(self.zips[False])
        prompts = json.loads(files['prompts.json'])
        prompts.append(dict(id='neutral-added', text='a bright dark garden, no text', kind='image', model='gpt2',
                            harvest={'origin': 'neutral fixture'}))
        files['prompts.json'] = json.dumps(prompts).encode()
        files['remix_rejections.json'] = json.dumps([{'text': 'a second neutral rejection'}]).encode()
        updated = server.import_workspace(backup.write_zip(files), 'update', target=target)
        self.assertEqual(updated['imported']['added'], 1)
        self.assertEqual(updated['imported']['skipped'], 2)
        ws, paths = self.imported(updated)
        for name in ('prompts', 'remix_rejections'):
            self.assertTrue(paths[name].read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertEqual(json.loads(server.read_prompt_file(paths['prompts']))[-1]['harvest'], {'origin': 'neutral fixture'})
        self.assertEqual(len(json.loads(server.read_prompt_file(paths['remix_rejections']))), 2)

    def test_large_encrypted_catalog_all_import_modes_have_bounded_working_memory(self):
        import backup
        import tracemalloc
        server.set_prompt_encryption(True)
        count = 12000
        entries = [dict(id=str(i), text=f'neutral item {i}: ' + 'a quiet busy harbor, no text. ' * 54,
                        kind='image', model='gpt2', harvest={'origin': 'neutral fixture'}) for i in range(count)]
        files = backup.read_zip(self.zips[False])
        files['prompts.json'] = json.dumps(entries).encode()
        self.assertGreater(len(files['prompts.json']), 16 << 20)
        archive = backup.write_zip(files)
        del entries, files
        target = None
        for mode in ('new', 'replace', 'update'):
            tracemalloc.start()
            try:
                state = server.import_workspace(archive, mode, target=target)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertLess(peak, 12 << 20, mode)
            if mode == 'new':
                target = state['active']
            if mode == 'update':
                self.assertEqual(state['imported']['added'], 0)
                self.assertEqual(state['imported']['skipped'], count)
            else:
                self.assertEqual(state['imported']['prompts'], count)
        ws, paths = self.imported(state)
        self.assertTrue(paths['prompts'].read_bytes().startswith(server.PROMPT_MAGIC))
        # Verify interoperability and unknown-key preservation after the measured operation.
        actual = json.loads(server.read_prompt_file(paths['prompts']))
        self.assertEqual(len(actual), count)
        self.assertEqual(actual[-1]['harvest'], {'origin': 'neutral fixture'})

    def test_import_accepts_catalog_above_16_mib(self):
        import backup
        files = backup.read_zip(self.zips[False])
        files['prompts.json'] = b' ' * (17 << 20) + files['prompts.json']
        state = server.import_workspace(backup.write_zip(files))
        ws, paths = self.imported(state)
        self.assertEqual(state['imported']['prompts'], 2)
        self.assertEqual(paths['prompts'].read_bytes(), files['prompts.json'])

    def test_whole_zip_checked_before_any_change(self):
        manifest = json.dumps({"app": "Mondocraft", "kind": "workspace", "format": 1, "workspace": {"name": "X"}})
        self.bad({"prompts.json": "[]"}, "not a Mondocraft workspace zip")
        self.bad({"mondocraft-workspace.json": manifest.replace('"workspace", "format"', '"backup", "format"')},
                 "not a Mondocraft workspace zip")
        self.bad({"mondocraft-workspace.json": manifest.replace('"format": 1', '"format": 9')}, "newer Mondocraft")
        for name in ("../evil.json", "downloads/../x.png", "downloads/a/b.png", "secrets/wavespeed.enc", "config.json",
                     "/abs.png", "downloads/..", "downloads/ x.png", "downloads/a\\b.png"):
            self.bad({"mondocraft-workspace.json": manifest, "prompts.json": "[]", name: "x"}, "does not import")
        self.bad({"mondocraft-workspace.json": manifest, "prompts.json": "{broken"}, "cannot be read")
        self.bad({"mondocraft-workspace.json": manifest, "prompts.json": "{}"}, "cannot be read")
        self.bad({"mondocraft-workspace.json": manifest, "history.jsonl": "[1]\n"}, "cannot be read")
        self.bad({"mondocraft-workspace.json": manifest, "prompts.json": server.PROMPT_MAGIC + b"x"}, "cannot be read")
        with self.assertRaisesRegex(ValueError, "not a zip"):
            server.import_workspace(b"not a zip at all")
        with self.assertRaisesRegex(ValueError, "how to import"):
            server.import_workspace(self.zips[False], "merge")

    def test_http_route(self):
        srv = server.local_server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        self.addCleanup(conn.close)
        folder = self.b / "picked folder"
        conn.request("POST", "/api/workspaces/import?mode=new&folder=" + quote(str(folder)), body=self.zips[True])
        response = conn.getresponse()
        body = json.loads(response.read())
        self.assertEqual(response.status, 200, body)
        self.assertEqual(body["imported"], {"name": "Shared set", "prompts": 2, "outputs": 1, "mode": "new"})
        self.assertTrue((folder / "downloads" / "harbor.png").is_file())
        conn.request("POST", "/api/workspaces/import?mode=new", body=b"junk")
        response = conn.getresponse()
        self.assertEqual(response.status, 400)
        self.assertIn("not a zip", json.loads(response.read())["error"])


class _WithTeam(_TwoComputers):
    """Computer B has the main workspace, a "Team" workspace with its own files, and an "Other" one."""
    def setUp(self):
        super().setUp()
        server.save_prompt("main prompt stays home", "gpt2")
        self.team = server.new_workspace("Team")["active"]
        server.update_workspace(self.team, {"theme": server.theme_choices()[-1], "save_dir": str(self.b / "team-out")})
        server.save_prompt("old team prompt", "gpt2")
        server.write_prompt_file(server.REMIX_REJECTIONS, json.dumps([{"text": "old rejection"}]))
        server._record_history(dict(path=str(self.b / "old.png"), batch="old", job="jo", model="gpt2",
                                    prompt="old team prompt", created=1))
        self.other = server.new_workspace("Other")["active"]
        server.save_prompt("other prompt stays", "gpt2")
        server.select_workspace("main")
        (self.b / "secrets" / "wavespeed.enc").write_bytes(b"key")

    def ws(self, wid):
        ws = next(w for w in server.workspaces() if w["id"] == wid)
        return ws, server.workspace_paths(ws)

    def snapshot(self, *wids):
        return {wid: {k: p.read_bytes() for k, p in self.ws(wid)[1].items() if p.is_file()} for wid in wids}


class WorkspaceReplaceTests(_WithTeam):
    """Import in place of an existing workspace: its files are replaced, everything else stays as it was."""

    def test_replace_other_workspace(self):
        before_ws, _ = self.ws(self.team)
        untouched = self.snapshot("main", self.other)
        cfg = server.load_config()
        state = server.import_workspace(self.zips[True], "replace", target=self.team)
        self.assertEqual(state["imported"], {"name": "Team", "prompts": 2, "outputs": 1, "mode": "replace"})
        self.assertEqual(state["active"], "main")
        ws, paths = self.ws(self.team)
        self.assertEqual(ws, before_ws)   # name, theme, folder and save location kept
        self.assertEqual(server.load_config(), cfg)
        prompts = json.loads(server.read_prompt_file(paths["prompts"]))
        self.assertEqual([p["text"] for p in prompts], ["a quiet busy harbor, no text", "a rotating ceramic bowl"])
        self.assertEqual(prompts[1]["harvest"], {"origin": "x"})
        self.assertEqual(json.loads(server.read_prompt_file(paths["remix_rejections"])), [{"text": "a rejected remix"}])
        self.assertEqual(json.loads(paths["prompt_rejections"].read_text()), {"abc": 2})
        copied = Path(ws["folder"]) / "downloads" / "harbor.png"
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        entries = server.history_entries(paths["history"])
        self.assertEqual([e["path"] for e in entries], [str(copied)])
        self.assertEqual(self.snapshot("main", self.other), untouched)
        self.assertEqual((self.b / "secrets" / "wavespeed.enc").read_bytes(), b"key")
        self.assertNotIn(str(copied), server.ALLOWED_FILES)   # not the active workspace: its results are not shown

    def test_files_the_zip_lacks_are_removed(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("mondocraft-workspace.json", json.dumps(
                {"app": "Mondocraft", "kind": "workspace", "format": 1, "workspace": {"name": "Bare"}}))
            z.writestr("prompts.json", json.dumps([{"id": "n", "text": "only this", "kind": "image", "model": "gpt2"}]))
        server.import_workspace(buf.getvalue(), "replace", target=self.team)
        _, paths = self.ws(self.team)
        self.assertEqual([p["text"] for p in json.loads(server.read_prompt_file(paths["prompts"]))], ["only this"])
        self.assertFalse(paths["history"].exists())
        self.assertFalse(paths["remix_rejections"].exists())

    def test_replace_active_main_workspace_reloads(self):
        untouched = self.snapshot(self.team, self.other)
        state = server.import_workspace(self.zips[True], "replace", target="main")
        self.assertEqual((state["active"], state["imported"]["name"]), ("main", "Main"))
        self.assertEqual([p["text"] for p in json.loads(server.read_prompt_file(server.PROMPTS))],
                         ["a quiet busy harbor, no text", "a rotating ceramic bowl"])
        copied = self.b / "downloads" / "harbor.png"
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        self.assertEqual(server.BATCHES["b0"]["jobs"], ["j0"])   # history reloaded into the open page's results
        self.assertIn(str(copied), server.ALLOWED_FILES)
        self.assertEqual(self.snapshot(self.team, self.other), untouched)

    def test_unknown_target_changes_nothing(self):
        before = sorted(self.b.rglob("*"))
        snap = self.snapshot("main", self.team, self.other)
        for target in ("gone", None, ""):
            with self.assertRaisesRegex(ValueError, "No such workspace"):
                server.import_workspace(self.zips[True], "replace", target=target)
        self.assertEqual(sorted(self.b.rglob("*")), before)
        self.assertEqual(self.snapshot("main", self.team, self.other), snap)

    def test_failure_puts_files_back(self):
        snap = self.snapshot(self.team)
        real = server._write_private

        def fail_on_history(path, data):
            if path.name == "history.jsonl" and b"harbor" in (data.read_bytes() if isinstance(data, Path) else data):
                raise OSError("disk full")
            return real(path, data)
        with patch.object(server, "_write_private", fail_on_history), self.assertRaises(OSError):
            server.import_workspace(self.zips[True], "replace", target=self.team)
        self.assertEqual(self.snapshot(self.team), snap)
        self.assertFalse((Path(self.ws(self.team)[0]["folder"]) / "downloads" / "harbor.png").exists())

    def test_encrypted_target(self):
        server.set_prompt_encryption(True)
        server.import_workspace(self.zips[False], "replace", target=self.team)
        _, paths = self.ws(self.team)
        self.assertTrue(paths["prompts"].read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertTrue(paths["history"].read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertEqual(json.loads(server.read_prompt_file(paths["prompts"]))[0]["text"], "a quiet busy harbor, no text")

    def test_http_route(self):
        srv = server.local_server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/workspaces/import?mode=replace&target=" + self.team, body=self.zips[False])
        response = conn.getresponse()
        body = json.loads(response.read())
        self.assertEqual(response.status, 200, body)
        self.assertEqual(body["imported"], {"name": "Team", "prompts": 2, "outputs": 0, "mode": "replace"})
        conn.request("POST", "/api/workspaces/import?mode=replace&target=gone", body=self.zips[False])
        response = conn.getresponse()
        self.assertEqual(response.status, 400)
        self.assertIn("No such workspace", json.loads(response.read())["error"])


class WorkspaceUpdateTests(_WithTeam):
    """Import merged into an existing workspace: only what it lacks is added; a second import adds nothing."""

    def downloads(self):
        d = Path(self.ws(self.team)[0]["folder"]) / "downloads"
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    def test_update_adds_what_the_workspace_lacks(self):
        before_ws, paths = self.ws(self.team)
        old_entry = server.history_entries(paths["history"])[0]
        untouched, cfg = self.snapshot("main", self.other), server.load_config()
        state = server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual(state["imported"], {"name": "Team", "added": 2, "skipped": 0, "outputs": 1, "mode": "update"})
        self.assertEqual(state["active"], "main")
        self.assertEqual((self.ws(self.team)[0], server.load_config()), (before_ws, cfg))
        prompts = json.loads(server.read_prompt_file(paths["prompts"]))
        self.assertEqual([p["text"] for p in prompts],
                         ["old team prompt", "a quiet busy harbor, no text", "a rotating ceramic bowl"])
        self.assertEqual(prompts[2]["harvest"], {"origin": "x"})
        self.assertEqual(json.loads(server.read_prompt_file(paths["remix_rejections"])),
                         [{"text": "old rejection"}, {"text": "a rejected remix"}])
        self.assertEqual(json.loads(paths["prompt_rejections"].read_text()), {"abc": 2})
        copied = Path(before_ws["folder"]) / "downloads" / "harbor.png"
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        entries = server.history_entries(paths["history"])
        self.assertEqual(entries[0], old_entry)
        self.assertEqual([e["path"] for e in entries[1:]], [str(copied)])
        self.assertEqual(entries[1]["draft"]["refs"][0], "file:" + str(copied))
        self.assertEqual(self.snapshot("main", self.other), untouched)

    def test_second_import_of_the_same_zip_adds_nothing(self):
        server.import_workspace(self.zips[True], "update", target=self.team)
        snap, files = self.snapshot(self.team), self.downloads()
        state = server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual(state["imported"], {"name": "Team", "added": 0, "skipped": 2, "outputs": 0, "mode": "update"})
        self.assertEqual(self.snapshot(self.team), snap)
        self.assertEqual(self.downloads(), files)

    def test_duplicates_are_skipped_and_kept_as_they_are(self):
        _, paths = self.ws(self.team)
        server.write_prompt_file(paths["prompts"], json.dumps([
            {"id": "mine", "text": "  a quiet busy harbor, no text ", "kind": "image", "model": "gpt2", "note": "keep"},
            {"id": "h1", "text": "something else", "kind": "image", "model": "gpt2"}]))
        server._write_private(paths["prompt_rejections"], json.dumps({"abc": 5}).encode())
        state = server.import_workspace(self.zips[False], "update", target=self.team)
        self.assertEqual((state["imported"]["added"], state["imported"]["skipped"]), (1, 1))
        prompts = json.loads(server.read_prompt_file(paths["prompts"]))
        self.assertEqual(prompts[0]["note"], "keep")
        self.assertEqual([p["text"] for p in prompts[1:]], ["something else", "a rotating ceramic bowl"])
        self.assertNotEqual(prompts[2]["id"], "h1")   # the zip's id is taken here: a new one
        self.assertEqual(json.loads(paths["prompt_rejections"].read_text()), {"abc": 5})

    def test_without_downloads_no_outputs_are_copied(self):
        state = server.import_workspace(self.zips[True], "update", target=self.team, downloads=False)
        self.assertEqual(state["imported"]["outputs"], 0)
        self.assertEqual(self.downloads(), [])
        state = server.import_workspace(self.zips[True], "new", downloads=False)
        self.assertEqual(state["imported"]["outputs"], 0)

    def test_downloads_ticked_later_brings_the_outputs(self):
        _, paths = self.ws(self.team)
        server.import_workspace(self.zips[True], "update", target=self.team, downloads=False)
        state = server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual(state["imported"], {"name": "Team", "added": 0, "skipped": 2, "outputs": 1, "mode": "update"})
        copied = Path(self.ws(self.team)[0]["folder"]) / "downloads" / "harbor.png"
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        entries = server.history_entries(paths["history"])
        self.assertEqual(len(entries), 2)   # no second copy of the entry: the one there points at the output now
        self.assertEqual((entries[1]["path"], entries[1]["draft"]["refs"][0]), (str(copied), "file:" + str(copied)))
        snap = self.snapshot(self.team)
        self.assertEqual(server.import_workspace(self.zips[True], "update", target=self.team)["imported"]["outputs"], 0)
        self.assertEqual(self.snapshot(self.team), snap)

    def test_a_deleted_output_is_copied_again(self):
        _, paths = self.ws(self.team)
        server.import_workspace(self.zips[True], "update", target=self.team)
        copied = Path(self.ws(self.team)[0]["folder"]) / "downloads" / "harbor.png"
        copied.unlink()
        state = server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual(state["imported"]["outputs"], 1)
        self.assertEqual(copied.read_bytes(), self.image.read_bytes())
        entries = server.history_entries(paths["history"])
        self.assertEqual([e["path"] for e in entries[1:]], [str(copied)])

    def test_a_different_file_of_the_same_name_is_not_overwritten(self):
        out = Path(self.ws(self.team)[0]["folder"]) / "downloads"
        out.mkdir(parents=True)
        (out / "harbor.png").write_bytes(b"someone else's harbor")
        server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual((out / "harbor.png").read_bytes(), b"someone else's harbor")
        self.assertEqual((out / "harbor (2).png").read_bytes(), self.image.read_bytes())
        self.assertEqual(server.import_workspace(self.zips[True], "update", target=self.team)["imported"]["outputs"], 0)

    def test_update_open_main_workspace_reloads(self):
        state = server.import_workspace(self.zips[True], "update", target="main")
        self.assertEqual(state["imported"]["added"], 2)
        self.assertEqual([p["text"] for p in json.loads(server.read_prompt_file(server.PROMPTS))],
                         ["main prompt stays home", "a quiet busy harbor, no text", "a rotating ceramic bowl"])
        self.assertIn(str(self.b / "downloads" / "harbor.png"), server.ALLOWED_FILES)

    def test_failure_puts_files_back(self):
        snap = self.snapshot(self.team)
        real = server._write_private

        def fail_on_history(path, data):
            if path.name == "history.jsonl" and b"harbor" in (data.read_bytes() if isinstance(data, Path) else data):
                raise OSError("disk full")
            return real(path, data)
        with patch.object(server, "_write_private", fail_on_history), self.assertRaises(OSError):
            server.import_workspace(self.zips[True], "update", target=self.team)
        self.assertEqual(self.snapshot(self.team), snap)
        self.assertEqual(self.downloads(), [])


if __name__ == "__main__":
    unittest.main()

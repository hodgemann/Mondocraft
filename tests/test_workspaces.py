"""Workspaces: each keeps its own saved prompts, rejections, history and success counts, and its own save location.
Uses a temporary program folder and config. No network. Run: python3 -m unittest tests.test_workspaces"""
import json
import http.client
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


class WorkspaceTests(unittest.TestCase):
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
        for name in ("PROMPTS", "HISTORY", "REMIX_REJECTIONS", "PROMPT_REJECTIONS", "ACTIVE_WORKSPACE"):
            self.addCleanup(setattr, server, name, getattr(server, name))
        server.use_workspace()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_main_uses_program_folder(self):
        self.assertEqual(server.PROMPTS, self.app / "prompts.json")
        self.assertEqual(server.HISTORY, self.app / "history.jsonl")
        state = server.workspace_state()
        self.assertEqual(state["active"], "main")
        self.assertEqual([w["name"] for w in state["list"]], ["Main"])
        self.assertEqual(server.save_dir(), str(self.app / "downloads"))

    def test_new_workspace_keeps_prompts_apart(self):
        server.save_prompt("a fox in the snow at dawn", "gpt2")
        state = server.new_workspace("Test set")
        ws = state["list"][1]
        self.assertEqual(state["active"], ws["id"])
        self.assertEqual(Path(ws["folder"]), self.app / "workspaces" / "test-set")
        self.assertEqual(server.PROMPTS, self.app / "workspaces" / "test-set" / "prompts.json")
        self.assertEqual(server.list_prompts(), [])
        server.save_prompt("a lighthouse in fog", "gpt2")
        self.assertEqual([p["text"] for p in server.list_prompts()], ["a lighthouse in fog"])
        server.select_workspace("main")
        self.assertEqual([p["text"] for p in server.list_prompts()], ["a fox in the snow at dawn"])
        stored = json.loads((self.app / "config.json").read_text())["workspaces"][0]
        self.assertEqual(stored["folder"], "workspaces/test-set")   # inside the program folder: stored relative

    def test_folder_with_prompts_opens_unchanged(self):
        folder = self.app / "workspaces" / "test"
        folder.mkdir(parents=True)
        catalog = json.dumps([{"text": "a kettle on a stove", "model": "gpt2", "t2i": True}], indent=1).encode()
        (folder / "prompts.json").write_bytes(catalog)
        state = server.new_workspace("Test", "workspaces/test")
        self.assertEqual(Path(state["list"][1]["folder"]), folder)
        self.assertEqual(server.PROMPTS, folder / "prompts.json")
        self.assertEqual([p["text"] for p in server.list_prompts()], ["a kettle on a stove"])
        self.assertEqual((folder / "prompts.json").read_bytes(), catalog)   # opened as it is, not rewritten
        server.select_workspace("main")
        self.assertEqual((folder / "prompts.json").read_bytes(), catalog)

    def test_history_and_success_counts_follow_workspace(self):
        img = self.app / "a.png"
        img.write_bytes(b"x")
        server.save_prompt("p one", "gpt2")
        server._record_history(dict(path=str(img), batch="b1", job="j1", model="gpt2", prompt="p one", created=1))
        server.load_history()
        self.assertEqual(server.list_prompts()[0]["successes"], 1)
        server.new_workspace("Other")
        self.assertNotIn("b1", server.BATCHES)
        server.save_prompt("p one", "gpt2")
        self.assertEqual(server.list_prompts()[0]["successes"], 0)
        server.select_workspace("main")
        self.assertIn("b1", server.BATCHES)
        self.assertEqual(server.list_prompts()[0]["successes"], 1)

    def test_running_batch_finishes_in_its_own_workspace(self):
        img = self.app / "b.png"
        img.write_bytes(b"x")
        main_history = server.HISTORY
        server.BATCHES["b2"] = dict(id="b2", jobs=["j2"])
        server.JOBS["j2"] = dict(id="j2", status="running", files=[])
        server.new_workspace("Other")
        self.assertIn("b2", server.BATCHES)   # still running: stays listed
        server._record_history(dict(path=str(img), batch="b2", job="j2", model="gpt2", prompt="q", created=1),
                               main_history)
        self.assertTrue(main_history.exists())
        self.assertFalse(server.HISTORY.exists())

    def test_save_location_overrides_download_folder(self):
        state = server.new_workspace("Agent")
        wid = state["active"]
        self.assertEqual(server.save_dir(), str(self.app / "downloads"))
        server.update_workspace(wid, {"save_dir": "workspaces/agent/out"})
        self.assertEqual(server.save_dir(), str(self.app / "workspaces" / "agent" / "out"))
        server.update_workspace(wid, {"save_dir": ""})
        self.assertEqual(server.save_dir(), str(self.app / "downloads"))

    def test_colour_theme_per_workspace(self):
        self.assertEqual(server.workspaces()[0]["theme"], "")
        server.update_workspace("main", {"theme": "oxblood"})
        wid = server.new_workspace("Test set")["list"][1]["id"]
        state = server.update_workspace(wid, {"theme": "sage"})
        self.assertEqual([w["theme"] for w in state["list"]], ["oxblood", "sage"])
        cfg = json.loads((self.app / "config.json").read_text())
        self.assertEqual(cfg["main_workspace_theme"], "oxblood")
        self.assertEqual(cfg["workspaces"][0]["theme"], "sage")
        with self.assertRaises(ValueError):
            server.update_workspace(wid, {"theme": "not-a-theme"})
        self.assertEqual(server.update_workspace(wid, {"theme": ""})["list"][1]["theme"], "")
        cfg = json.loads((self.app / "config.json").read_text())
        cfg["main_workspace_theme"] = "gone"   # a theme this version lacks reads as none
        (self.app / "config.json").write_text(json.dumps(cfg))
        self.assertEqual(server.workspaces()[0]["theme"], "")

    def test_rename_and_checks(self):
        wid = server.new_workspace("One")["active"]
        server.update_workspace(wid, {"name": "  Renamed   set "})
        self.assertEqual(server.workspaces()[1]["name"], "Renamed set")
        server.update_workspace("main", {"name": "My catalog"})
        self.assertEqual(server.workspaces()[0]["name"], "My catalog")
        with self.assertRaises(ValueError):
            server.update_workspace(wid, {"name": "my catalog"})
        with self.assertRaises(ValueError):
            server.update_workspace(wid, {"name": " "})
        with self.assertRaises(ValueError):
            server.update_workspace(wid, {"folder": str(self.app)})   # the main workspace's folder
        with self.assertRaises(ValueError):
            server.update_workspace("main", {"save_dir": "x"})
        with self.assertRaises(ValueError):
            server.remove_workspace("main")

    def test_existing_folder_opens_its_files(self):
        folder = self.app / "stash"
        folder.mkdir()
        (folder / "prompts.json").write_text(json.dumps([dict(id="x1", text="a quiet harbor", model="gpt2",
                                                              kind="image", created=1, last_used=1)]))
        server.new_workspace("Stash", str(folder))
        self.assertEqual([p["text"] for p in server.list_prompts()], ["a quiet harbor"])

    def test_remove_keeps_files_and_returns_to_main(self):
        wid = server.new_workspace("Gone")["active"]
        server.save_prompt("kept on disk", "gpt2")
        server.remove_workspace(wid)
        self.assertEqual(server.workspace_state()["active"], "main")
        self.assertTrue((self.app / "workspaces" / "gone" / "prompts.json").exists())

    def test_sync_never_replaces_files_a_caller_set(self):
        # Tests point the files at temporary ones; the MCP server's sync must not point them back at the program
        # folder's real files (that once let a test encrypt the real prompt files with a throwaway key).
        tmp = Path(tempfile.mkdtemp())
        with patch.object(server, "HISTORY", tmp / "history.jsonl"), patch.object(server, "PROMPTS", tmp / "p.json"):
            server.sync_workspace()
            self.assertEqual(server.HISTORY, tmp / "history.jsonl")
            self.assertEqual(server.PROMPTS, tmp / "p.json")

    def test_data_folder_stands_in_for_the_main_workspace_files(self):
        # MONDOCRAFT_DATA_FOLDER (set at startup by tools/ui_check.js) stands in for the main workspace's private
        # files, so a throwaway server never reads or writes the user's prompts, rejections or history. A workspace
        # with a folder of its own keeps that folder's files.
        neutral = self.app / "neutral"
        neutral.mkdir()
        entry = dict(path=str(self.app / "n.png"), batch="nb", job="nj", model="gpt2", prompt="a neutral fixture",
                     created=1)
        (self.app / "n.png").write_bytes(b"x")
        (neutral / "history.jsonl").write_text(json.dumps(entry) + "\n")
        (self.app / "history.jsonl").write_text(json.dumps({**entry, "batch": "theirs", "job": "tj"}) + "\n")
        with patch.object(server, "DATA_FOLDER", neutral):
            server.use_workspace()
            for key, name in server.WORKSPACE_FILES.items():
                self.assertEqual(getattr(server, key.upper()), neutral / name)
            server.load_history()
            self.assertEqual(set(server.BATCHES), {"nb"})   # the program folder's history.jsonl stayed unread
            server.new_workspace("Own folder")
            folder = Path(server.workspaces()[1]["folder"])
            self.assertEqual(server.PROMPTS, folder / "prompts.json")
            self.assertEqual(server.HISTORY, folder / "history.jsonl")
            server.select_workspace("main")
            self.assertEqual(server.HISTORY, neutral / "history.jsonl")
            self.assertEqual(set(server.BATCHES), {"nb"})   # a workspace switch keeps the stand-in folder

    def test_startup_reads_the_data_folder_switch(self):
        # apply_data_folder_env() is the one place MONDOCRAFT_DATA_FOLDER is read. server.main() and the MCP entry
        # (mcp_server.main) call it at startup, before use_workspace(), so a throwaway MCP process starts on the
        # neutral catalog instead of the user's history.
        neutral = self.app / "neutral"
        with patch.object(server, "DATA_FOLDER", None), patch.dict(os.environ):
            os.environ.pop("MONDOCRAFT_DATA_FOLDER", None)
            server.apply_data_folder_env()   # no variable set: nothing changes
            self.assertIsNone(server.DATA_FOLDER)
            os.environ["MONDOCRAFT_DATA_FOLDER"] = str(neutral)
            server.apply_data_folder_env()
            self.assertEqual(server.DATA_FOLDER, neutral)
            self.assertTrue(neutral.is_dir())   # the folder is created when it is not there yet
            server.use_workspace()
            for key, name in server.WORKSPACE_FILES.items():
                self.assertEqual(getattr(server, key.upper()), neutral / name)
            os.environ.pop("MONDOCRAFT_DATA_FOLDER")
            server.apply_data_folder_env()
            self.assertEqual(server.DATA_FOLDER, neutral)   # read once at startup: a later call never clears it

    def test_encryption_covers_every_workspace(self):
        server.save_prompt("main prompt", "gpt2")
        server.new_workspace("Second")
        server.save_prompt("second prompt", "gpt2")
        server.set_prompt_encryption(True)
        for f in (self.app / "prompts.json", self.app / "workspaces" / "second" / "prompts.json"):
            self.assertTrue(f.read_bytes().startswith(server.PROMPT_MAGIC))
        server.select_workspace("main")
        self.assertEqual([p["text"] for p in server.list_prompts()], ["main prompt"])
        server.set_prompt_encryption(False)
        self.assertIn(b"second prompt", (self.app / "workspaces" / "second" / "prompts.json").read_bytes())

    def transfer_catalogs(self, source=None, target=None):
        """Neutral catalogs; transfer does not select a different workspace."""
        wid = server.new_workspace("Destination")["active"]
        server.select_workspace("main")
        src, dst = self.app / "prompts.json", self.app / "workspaces/destination/prompts.json"
        source = source if source is not None else [dict(id="a", text="a quiet busy harbor, no text", kind="image",
                                                        model="gpt2", created=1, last_used=2,
                                                        harvest={"origin": "neutral fixture"}, t2i=True),
                                                   dict(id="b", text="a rotating ceramic bowl", kind="video", model="seedance25")]
        server.write_prompt_file(src, json.dumps(source))
        server.write_prompt_file(dst, json.dumps(target or []))
        return wid, src, dst

    def test_transfer_copy_selection_preserves_metadata_and_working_state(self):
        wid, src, dst = self.transfer_catalogs()
        original = src.read_bytes()
        paths = (server.PROMPTS, server.HISTORY, server.REMIX_REJECTIONS, server.PROMPT_REJECTIONS)
        config = server.CONFIG.read_bytes()
        choices = server.workspace_prompt_choices("main")
        self.assertEqual(src.read_bytes(), original)  # opening the dialog never rewrites a catalog
        result = server.transfer_workspace_prompts("main", wid, [choices[0]["key"]])
        self.assertEqual(result, dict(transferred=1, skipped=0, mode="copy"))
        self.assertEqual(src.read_bytes(), original)
        self.assertEqual(json.loads(server.read_prompt_file(dst)), [json.loads(original)[0]])
        self.assertEqual(paths, (server.PROMPTS, server.HISTORY, server.REMIX_REJECTIONS, server.PROMPT_REJECTIONS))
        self.assertEqual(server.CONFIG.read_bytes(), config)

    def test_transfer_move_whole_catalog_and_repeated_copy(self):
        wid, src, dst = self.transfer_catalogs()
        original = json.loads(server.read_prompt_file(src))
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        server.transfer_workspace_prompts("main", wid, keys)
        before = dst.read_bytes()
        self.assertEqual(server.transfer_workspace_prompts("main", wid, keys, "move")["skipped"], 2)
        self.assertEqual(dst.read_bytes(), before)
        self.assertEqual(json.loads(server.read_prompt_file(src)), original)  # skipped prompts stay in source
        back = [p["key"] for p in server.workspace_prompt_choices(wid)]
        server.write_prompt_file(src, "[]")
        result = server.transfer_workspace_prompts(wid, "main", back, "move")
        self.assertEqual(result["transferred"], 2)
        self.assertEqual(json.loads(server.read_prompt_file(dst)), [])
        self.assertEqual(json.loads(server.read_prompt_file(src)), original)

    def test_transfer_same_text_of_different_kinds_and_id_collisions(self):
        source = [dict(id="same", text="a bowl", model="gpt2", kind="image", comfyui={"old": True}),
                  dict(text="a bowl", kind="3d", model="meshy-t2-text-to-3d")]
        wid, src, dst = self.transfer_catalogs(source, [dict(id="same", text="a bowl", kind="video")])
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        result = server.transfer_workspace_prompts("main", wid, keys, "move")
        entries = json.loads(server.read_prompt_file(dst))
        self.assertEqual(result["transferred"], 2)
        self.assertEqual(len({p["id"] for p in entries}), 3)
        self.assertEqual(entries[1]["comfyui"], {"old": True})
        self.assertEqual({p["kind"] for p in entries}, {"image", "video", "3d"})
        self.assertEqual(json.loads(server.read_prompt_file(src)), [])

    def test_transfer_duplicates_keep_both_catalogs_metadata(self):
        dest = dict(id="keep", text="  a quiet busy harbor, no text  ", kind="image", custom="destination")
        wid, src, dst = self.transfer_catalogs(target=[dest])
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        result = server.transfer_workspace_prompts("main", wid, keys, "move")
        self.assertEqual(result, dict(transferred=1, skipped=1, mode="move"))
        self.assertEqual(json.loads(server.read_prompt_file(dst))[0], dest)
        self.assertEqual(json.loads(server.read_prompt_file(src))[0]["harvest"], {"origin": "neutral fixture"})
        self.assertEqual(len(json.loads(server.read_prompt_file(src))), 1)

    def test_transfer_legacy_missing_ids_and_kinds(self):
        wid, src, dst = self.transfer_catalogs([dict(text="a snowy warm garden", model="gpt2", custom=[1])])
        choices = server.workspace_prompt_choices("main")
        self.assertEqual(choices[0]["kind"], "image")
        server.transfer_workspace_prompts("main", wid, [choices[0]["key"]])
        entry = json.loads(server.read_prompt_file(dst))[0]
        self.assertTrue(entry["id"])
        self.assertEqual(entry["kind"], "image")
        self.assertEqual(entry["custom"], [1])

    def test_transfer_validation_never_writes(self):
        wid, src, dst = self.transfer_catalogs()
        before = (src.read_bytes(), dst.read_bytes())
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        for source, destination, selection, mode in [("main", "main", keys, "copy"), ("gone", wid, keys, "copy"),
                                                    ("main", "gone", keys, "copy"), ("main", wid, [], "copy"),
                                                    ("main", wid, "all", "copy"), ("main", wid, ["stale"], "copy"),
                                                    ("main", wid, keys, "delete")]:
            with self.subTest(source=source, destination=destination, selection=selection, mode=mode):
                with self.assertRaises(ValueError):
                    server.transfer_workspace_prompts(source, destination, selection, mode)
                self.assertEqual((src.read_bytes(), dst.read_bytes()), before)

    def test_transfer_damaged_destination_is_never_overwritten(self):
        wid, src, dst = self.transfer_catalogs()
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        for data in ("broken json", "{}", '[{"id": "bad"}]', '[{"text": 4}]'):
            dst.write_text(data)
            before = (src.read_bytes(), dst.read_bytes())
            with self.assertRaisesRegex(ValueError, "damaged"):
                server.transfer_workspace_prompts("main", wid, keys, "move")
            self.assertEqual((src.read_bytes(), dst.read_bytes()), before)

    def test_transfer_encrypted_catalogs_and_missing_key(self):
        wid, src, dst = self.transfer_catalogs()
        server.set_prompt_encryption(True)
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        server.transfer_workspace_prompts("main", wid, keys[:1], "move")
        self.assertTrue(src.read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertTrue(dst.read_bytes().startswith(server.PROMPT_MAGIC))
        self.assertEqual(len(json.loads(server.read_prompt_file(src))), 1)
        before = (src.read_bytes(), dst.read_bytes())
        server.PROMPT_KEY.unlink()
        with self.assertRaises(server.PromptFileError):
            server.transfer_workspace_prompts("main", wid, keys[1:], "move")
        self.assertEqual((src.read_bytes(), dst.read_bytes()), before)

    def test_transfer_respects_explicit_active_prompt_path(self):
        wid, src, dst = self.transfer_catalogs()
        custom = self.app / "custom.json"
        custom.write_text('[{"text":"a neutral sculpture", "kind":"3d"}]')
        original = src.read_bytes()
        with patch.object(server, "PROMPTS", custom):
            choices = server.workspace_prompt_choices("main")
            server.transfer_workspace_prompts("main", wid, [choices[0]["key"]], "move")
            self.assertEqual(server.PROMPTS, custom)
        self.assertEqual(src.read_bytes(), original)
        self.assertEqual(json.loads(custom.read_text()), [])

    def test_transfer_rejects_two_paths_to_the_same_catalog(self):
        wid, src, dst = self.transfer_catalogs()
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        dst.unlink()
        dst.symlink_to(src)
        original = src.read_bytes()
        with self.assertRaisesRegex(ValueError, "different workspace catalogs"):
            server.transfer_workspace_prompts("main", wid, keys, "move")
        self.assertEqual(src.read_bytes(), original)

    def test_transfer_write_failure_keeps_source(self):
        wid, src, dst = self.transfer_catalogs()
        keys = [p["key"] for p in server.workspace_prompt_choices("main")]
        original = src.read_bytes()
        writer = server.write_prompt_file
        for fail_path in (dst, src):
            def write(path, text):
                if path == fail_path:
                    raise OSError("fixture: write failed")
                writer(path, text)
            with patch.object(server, "write_prompt_file", side_effect=write):
                with self.assertRaises((OSError, ValueError)):
                    server.transfer_workspace_prompts("main", wid, keys, "move")
            self.assertEqual(src.read_bytes(), original)

    def test_transfer_http_routes(self):
        wid, src, dst = self.transfer_catalogs()
        srv = server.local_server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/workspaces/prompts?id=main")
        response = conn.getresponse()
        choices = json.loads(response.read())
        self.assertEqual(response.status, 200)
        conn.request("POST", "/api/workspaces/transfer", body=json.dumps(dict(
            source="main", destination=wid, keys=[choices[0]["key"]], mode="move")))
        response = conn.getresponse()
        self.assertEqual(json.loads(response.read()), dict(transferred=1, skipped=0, mode="move"))
        self.assertEqual(response.status, 200)
        self.assertEqual(len(json.loads(server.read_prompt_file(src))), 1)
        self.assertEqual(len(json.loads(server.read_prompt_file(dst))), 1)
        conn.request("GET", "/api/workspaces/prompts?id=gone")
        response = conn.getresponse()
        self.assertEqual(json.loads(response.read()), {"error": "No such workspace."})
        self.assertEqual(response.status, 400)


if __name__ == "__main__":
    unittest.main()

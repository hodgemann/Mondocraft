"""Portable history paths: history.jsonl names files relative to a named root ("{save}/…", "{downloads}/…",
"{workspace}/…", "{app}/…") and resolves them on this computer when read, so a workspace copied to another computer or
system finds its files there. Older absolute entries from another computer are matched against the local roots on
read, without rewriting the file. Uses a temporary program folder and config, small generated fixtures. No network.
Run: python3 -m unittest tests.test_history_paths"""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
from tests.test_workspace_zip import _program, _TwoComputers  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))


class _Program(unittest.TestCase):
    def setUp(self):
        for name in ("PROMPTS", "HISTORY", "REMIX_REJECTIONS", "PROMPT_REJECTIONS", "ACTIVE_WORKSPACE"):
            self.addCleanup(setattr, server, name, getattr(server, name))
        self.app = Path(tempfile.mkdtemp()) / "pc"
        self.patches = _program(self.app)
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(self.patches)])
        server.use_workspace()
        self.save = Path(server.load_config()["download_dir"])
        (self.save / "sub").mkdir(parents=True)

    def image(self, path: Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PNG)
        return str(path)

    def raw(self, path=None):
        return [json.loads(line) for line in server.read_history_lines(path=path or server.HISTORY)]

    def write_raw(self, entries, path=None):
        (path or server.HISTORY).write_text("".join(json.dumps(e) + "\n" for e in entries))


class StoredPathTests(_Program):
    def test_recorded_relative_to_its_root_and_read_back_absolute(self):
        out = self.image(self.save / "sub" / "harbor.png")
        ref = self.image(self.app / "ref_cache" / "abc.png")
        server._record_history(dict(path=out, batch="b", job="j", model="gpt2", prompt="/a prompt that starts with a slash",
                                    created=1, draft={"refs": ["file:" + out, ref, "https://example.com/r.png"]}))
        raw = self.raw()[0]
        self.assertEqual(raw["path"], "{save}/sub/harbor.png")
        self.assertEqual(raw["draft"]["refs"], ["file:{save}/sub/harbor.png", "{app}/ref_cache/abc.png",
                                                "https://example.com/r.png"])
        self.assertEqual(raw["roots"], {"save": str(self.save), "app": str(self.app)})
        self.assertEqual(raw["prompt"], "/a prompt that starts with a slash")
        entry = server.history_entries()[0]
        self.assertEqual((entry["path"], entry["draft"]["refs"][:2]), (out, ["file:" + out, ref]))
        self.assertNotIn("roots", entry)
        server.load_history()
        self.assertEqual(server.JOBS["j"]["files"], [out])
        self.assertIn(out, server.ALLOWED_FILES)

    def test_path_outside_every_root_stays_absolute(self):
        out = self.image(Path(tempfile.mkdtemp()) / "elsewhere.png")
        server._record_history(dict(path=out, batch="b", job="j", model="gpt2", prompt="p", created=1))
        self.assertEqual(self.raw()[0]["path"], out)
        self.assertNotIn("roots", self.raw()[0])

    def test_outputs_stay_found_after_the_save_location_changes(self):
        out = self.image(self.save / "harbor.png")
        server._record_history(dict(path=out, batch="b", job="j", model="gpt2", prompt="p", created=1))
        cfg = server.load_config()
        cfg["download_dir"] = str(self.app / "new-place")
        server.save_config(cfg)
        self.assertEqual(server.history_entries()[0]["path"], out)

    def test_fave_rename_keeps_the_relative_form(self):
        out = self.image(self.save / "fox.png")
        server._record_history(dict(path=out, batch="b", job="j", model="gpt2", prompt="p", created=1,
                                    draft={"refs": [out]}))
        server.load_history()
        new = server.set_fave(out, True)
        self.assertEqual(Path(new).name, "fox +++.png")
        raw = self.raw()[0]
        self.assertEqual((raw["path"], raw["draft"]["refs"], raw["fave"]), ("{save}/fox +++.png", ["{save}/fox +++.png"], True))


class ForeignPathTests(_Program):
    """Entries written on another computer: a workspace folder copied by hand, without Export."""

    def test_relative_entries_resolve_against_this_computers_roots(self):
        out = self.image(self.save / "sub" / "harbor.png")
        self.write_raw([dict(path="{save}/sub/harbor.png", batch="b", job="j", model="gpt2", prompt="p", created=1,
                             roots={"save": "C:\\Users\\bob\\Downloads"},
                             draft={"refs": ["file:{save}/sub/harbor.png"]})])
        server.load_history()
        self.assertEqual(server.JOBS["j"]["files"], [out])
        self.assertEqual(server.BATCHES["b"]["draft"]["refs"], ["file:" + out])

    def test_old_absolute_entries_from_other_systems_are_found_on_read(self):
        a = self.image(self.save / "sub" / "a.png")
        b = self.image(self.save / "b.png")
        c = self.image(self.app / "workspaces" / "x" / "downloads" / "c.png")
        entries = [dict(path="C:\\Users\\bob\\Downloads\\sub\\a.png", batch="b1", job="j1", model="gpt2", prompt="p", created=1),
                   dict(path="/home/nobody-here-7f3a/Downloads/b.png", batch="b2", job="j2", model="gpt2", prompt="p", created=1),
                   dict(path="/home/nobody-here-7f3a/mondocraft/workspaces/x/downloads/c.png", batch="b3", job="j3",
                        model="gpt2", prompt="p", created=1),
                   dict(path="/home/nobody-here-7f3a/gone.png", batch="b4", job="j4", model="gpt2", prompt="p", created=1)]
        self.write_raw(entries)
        before = server.HISTORY.read_bytes()
        server.load_history()
        self.assertEqual([server.JOBS[j]["files"] for j in ("j1", "j2", "j3")], [[a], [b], [c]])
        self.assertNotIn("j4", server.JOBS)
        self.assertEqual(server.HISTORY.read_bytes(), before)   # resolved on read, the file is not rewritten

    def test_downloads_path_left_by_an_earlier_import_finds_the_output(self):
        out = self.image(self.save / "harbor.png")
        self.write_raw([dict(path="downloads/harbor.png", batch="b", job="j", model="gpt2", prompt="p", created=1)])
        self.assertEqual(server.history_entries()[0]["path"], out)


class ExportImportTests(_TwoComputers):
    def test_reference_keeps_its_folder_and_unticked_import_points_at_the_root(self):
        names = zipfile.ZipFile(__import__("io").BytesIO(self.zips[True])).namelist()
        self.assertIn("downloads/harbor.png", names)
        state = server.import_workspace(self.zips[True], downloads=False)   # outputs left out
        ws = next(w for w in state["list"] if w["id"] == state["active"])
        paths = server.workspace_paths(ws)
        raw = json.loads(server.read_history_lines(path=paths["history"])[0])
        self.assertEqual(raw["path"], "{app}/renders/harbor.png")   # not "downloads/harbor.png"
        self.assertEqual(raw["draft"]["refs"][0], "file:{app}/renders/harbor.png")
        placed = self.b / "renders" / "harbor.png"   # the co-worker copies the outputs over by hand
        placed.parent.mkdir(parents=True)
        placed.write_bytes(self.image.read_bytes())
        server.load_history()
        self.assertEqual(server.JOBS["j0"]["files"], [str(placed)])

    def test_old_zip_without_paths_still_imports(self):
        import io
        src = zipfile.ZipFile(io.BytesIO(self.zips[True]))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in src.namelist():
                data = src.read(name)
                if name == "mondocraft-workspace.json":
                    manifest = json.loads(data)
                    del manifest["paths"]
                    data = json.dumps(manifest).encode()
                z.writestr(name, data)
        state = server.import_workspace(buf.getvalue())
        ws = next(w for w in state["list"] if w["id"] == state["active"])
        copied = Path(ws["folder"]) / "downloads" / "harbor.png"
        self.assertEqual(server.history_entries(server.workspace_paths(ws)["history"])[0]["path"], str(copied))
        self.assertEqual(json.loads(server.read_history_lines(path=server.workspace_paths(ws)["history"])[0])["path"],
                         "{workspace}/downloads/harbor.png")


if __name__ == "__main__":
    unittest.main()

"""The fave star records a generated image or video as a fave on its history line and adds the Options fave mark (default
" +++") to its name before the extension, and back, keeping every record of its path in step. No network. Run: python3 -m unittest tests.test_fave"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


class FaveTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.img = self.dir / "fox 1.png"
        self.img.write_bytes(b"\x89PNG same bytes")
        (self.dir / "fox 1.txt").write_text("info")
        self.vid = self.dir / "clip.mp4"
        self.vid.write_bytes(b"video")
        img, vid = str(self.img), str(self.vid)
        history = self.dir / "history.jsonl"
        lines = [json.dumps({"job": "j1", "batch": "b1", "path": img, "draft": {"refs": [img]}}),
                 json.dumps({"job": "j2", "batch": "b2", "path": vid})]
        self.locked = server.PROMPT_MAGIC + b"token the key cannot open"
        history.write_bytes(b"\n".join([*(x.encode() for x in lines), self.locked]) + b"\n")
        refurls = self.dir / "refurls.json"
        refurls.write_text(json.dumps({"keys": {"file:" + img: "https://h/u"}, "urls": {"https://h/u": {"key": "file:" + img, "ts": 1}}}))
        self.patches = [
            patch.object(server, "HISTORY", history), patch.object(server, "REFURLS", refurls),
            patch.object(server, "JOBS", {"j1": {"files": [img]}, "j2": {"files": [vid]}}),
            patch.object(server, "BATCHES", {"b1": {"draft": {"refs": [img]}}}),
            patch.object(server, "ALLOWED_FILES", {img, vid})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_names(self):
        self.assertEqual(server.fave_name("/a/b c.png", " +++", True), "/a/b c +++.png")
        self.assertEqual(server.fave_name("/a/b c +++.png", " +++", False), "/a/b c.png")
        self.assertEqual(server.fave_name("/a/b c.png", " +++", False), "/a/b c.png")
        self.assertEqual(server.fave_name("/a/b c.png", "", True), "/a/b c.png")
        self.assertEqual(server.fave_name("/a/b_fav.png", "_fav", False), "/a/b.png")

    def test_mark_setting(self):
        self.assertEqual(server.clean_fave_mark(" +++"), " +++")
        self.assertEqual(server.clean_fave_mark("   "), "")
        self.assertEqual(server.clean_fave_mark("_fave"), "_fave")
        for bad in (" a/b", "x?", "a.", 3, "x" * 41):
            with self.assertRaises(ValueError):
                server.clean_fave_mark(bad)

    def lines(self):
        return [json.loads(x) for x in server.HISTORY.read_bytes().splitlines()[:2]]

    def test_star_and_unstar(self):
        old = str(self.img)
        with patch.object(server, "load_config", lambda: {"fave_mark": " +++"}):
            new = server.set_fave(old, True)
        self.assertEqual(new, str(self.dir / "fox 1 +++.png"))
        self.assertEqual(Path(new).read_bytes(), b"\x89PNG same bytes")
        self.assertFalse(self.img.exists())
        self.assertTrue((self.dir / "fox 1 +++.txt").is_file())
        self.assertEqual(server.JOBS["j1"]["files"], [new])
        self.assertEqual(server.JOBS["j1"]["faves"], {new: " +++"})
        self.assertEqual(server.BATCHES["b1"]["draft"]["refs"], [new])
        self.assertIn(new, server.ALLOWED_FILES)
        self.assertNotIn(old, server.ALLOWED_FILES)
        raw = server.HISTORY.read_bytes().splitlines()
        self.assertEqual(json.loads(raw[0]), {"job": "j1", "batch": "b1", "path": new, "draft": {"refs": [new]},
                                              "fave": True, "fave_mark": " +++"})
        self.assertEqual(json.loads(raw[1])["path"], str(self.vid))
        self.assertEqual(raw[2], self.locked)   # a line the key cannot open is kept as it was
        urls = json.loads(server.REFURLS.read_text())
        self.assertEqual(urls["keys"], {"file:" + new: "https://h/u"})
        self.assertEqual(urls["urls"]["https://h/u"]["key"], "file:" + new)
        self.assertEqual(server.set_fave(new, True), new)   # already a fave: nothing changes
        # the mark set since then does not matter: unstarring removes the mark this fave was given
        with patch.object(server, "load_config", lambda: {"fave_mark": "_x"}):
            self.assertEqual(server.set_fave(new, False), old)
        self.assertTrue(self.img.is_file())
        self.assertEqual(server.JOBS["j1"]["files"], [old])
        self.assertEqual(server.JOBS["j1"]["faves"], {})
        self.assertEqual(self.lines()[0], {"job": "j1", "batch": "b1", "path": old, "draft": {"refs": [old]}})

    def test_blank_mark_keeps_the_name(self):
        old = str(self.img)
        with patch.object(server, "load_config", lambda: {"fave_mark": ""}):
            self.assertEqual(server.set_fave(old, True), old)
        self.assertTrue(self.img.is_file())
        self.assertEqual(server.JOBS["j1"]["faves"], {old: ""})
        self.assertEqual(self.lines()[0], {"job": "j1", "batch": "b1", "path": old, "draft": {"refs": [old]}, "fave": True})
        with patch.object(server, "load_config", lambda: {"fave_mark": " +++"}):
            self.assertEqual(server.set_fave(old, False), old)
        self.assertEqual(server.JOBS["j1"]["faves"], {})
        self.assertNotIn("fave", self.lines()[0])

    def test_history_load_keeps_faves(self):
        server.HISTORY.write_text("".join(json.dumps(dict(path=str(p), batch="b9", job=j, model="m", prompt="p", created=1, **extra)) + "\n"
                                          for p, j, extra in [(self.img, "j9", {"fave": True, "fave_mark": "_old"}),
                                                              (self.vid, "j10", {})]))
        with patch.object(server, "JOBS", {}), patch.object(server, "BATCHES", {}), \
                patch.object(server, "PROMPT_SUCCESSES", {}), patch.object(server, "IMAGE_PROMPT_USES", {}), \
                patch.object(server, "RECORDED_JOBS", set()):
            server.load_history()
            self.assertEqual(server.JOBS["j9"]["faves"], {str(self.img): "_old"})
            self.assertNotIn("faves", server.JOBS["j10"])
            self.assertEqual(server.public_batch(server.BATCHES["b9"])["jobs"][0]["faves"], {str(self.img): "_old"})

    def test_video_star_and_unstar(self):
        old = str(self.vid)
        server.REFURLS.write_text(json.dumps({"keys": {"file:" + old: "https://h/v"}, "urls": {"https://h/v": {"key": "file:" + old, "ts": 1}}}))
        with patch.object(server, "load_config", lambda: {"fave_mark": " +++"}):
            new = server.set_fave(old, True)
        self.assertEqual(new, str(self.dir / "clip +++.mp4"))
        self.assertEqual(Path(new).read_bytes(), b"video")
        self.assertFalse(self.vid.exists())
        self.assertEqual(server.JOBS["j2"]["files"], [new])
        self.assertEqual(server.JOBS["j2"]["faves"], {new: " +++"})
        self.assertIn(new, server.ALLOWED_FILES)
        self.assertEqual(self.lines()[1], {"job": "j2", "batch": "b2", "path": new, "fave": True, "fave_mark": " +++"})
        self.assertEqual(json.loads(server.REFURLS.read_text())["keys"], {"file:" + new: "https://h/v"})
        with patch.object(server, "load_config", lambda: {"fave_mark": " +++"}):
            self.assertEqual(server.set_fave(new, False), old)
        self.assertTrue(self.vid.is_file())
        self.assertEqual(server.JOBS["j2"]["faves"], {})
        self.assertEqual(self.lines()[1], {"job": "j2", "batch": "b2", "path": old})

    def test_refusals(self):
        with self.assertRaises(ValueError):
            server.set_fave("/etc/passwd", True)
        with self.assertRaises(ValueError):
            server.set_fave(str(self.img), "yes")
        (self.dir / "fox 1 +++.png").write_bytes(b"other")
        with patch.object(server, "load_config", lambda: {}), self.assertRaises(ValueError):
            server.set_fave(str(self.img), True)
        self.assertEqual(server.JOBS["j1"].get("faves"), {})
        self.assertTrue(self.img.is_file())


if __name__ == "__main__":
    unittest.main()

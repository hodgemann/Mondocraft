"""Results filters on the server (no network): a set filter or search reaches the whole history before the newest
RESULTS_SHOWN batches are kept. Run: python3 -m unittest tests.test_batch_filters"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


class BatchFilterTests(unittest.TestCase):
    def setUp(self):
        models = {"ws": {"label": "WS", "provider": "wavespeed", "kind": "image"},
                  "bf": {"label": "BF", "provider": "bfl", "kind": "image"},
                  "vid": {"label": "V", "provider": "wavespeed", "kind": "video"}}
        batches, jobs = {}, {}
        # 300 newer WaveSpeed batches bury 3 older BFL ones; one batch's model is no longer listed and made a video
        for i in range(300):
            batches[f"w{i}"] = dict(id=f"w{i}", created=10_000 + i, model="ws", prompt=f"Red fox {i}", jobs=[])
        for i in range(3):
            batches[f"b{i}"] = dict(id=f"b{i}", created=100 + i, model="bf", prompt=f"blue OWL {i}", jobs=[])
        batches["g"] = dict(id="g", created=50, model="gone", prompt="old clip", jobs=["g-1"])
        # settings: a saved draft (a 4K portrait with a reference), and the older params form (a 2K square, an upload)
        batches["b0"]["draft"] = dict(aspect="4:5", resolution="4k", refs=["https://x/r.png"])
        batches["b1"]["params"] = dict(aspect="1:1", resolution="2k", refs=[{"slot": 0}])
        batches["b1"]["uploaded"] = [{"slot": 0, "url": "https://x/up.png"}]
        batches["b2"]["draft"] = dict(aspect="16:9", resolution="", refs=[])
        jobs["g-1"] = dict(files=["/x/old.mp4"])
        self.patches = [patch.object(server, "MODELS", models), patch.object(server, "BATCHES", batches), patch.object(server, "JOBS", jobs)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def ids(self, query):
        return [b["id"] for b in server.shown_batches(server.batch_filter(parse_qs(query)))]

    def test_without_a_filter_only_the_newest_are_shown(self):
        self.assertEqual(len(server.shown_batches()), server.RESULTS_SHOWN)
        self.assertEqual(len(self.ids("")), server.RESULTS_SHOWN)
        self.assertNotIn("b0", self.ids(""))

    def test_older_pages_follow_the_newest(self):
        page = lambda query: [b["id"] for b in server.shown_batches(server.batch_filter(parse_qs(query)),
                                                                     server.results_page(parse_qs(query)))]
        self.assertEqual(page("page=0"), self.ids(""))
        older = page("page=1")   # 304 batches: 200 on the first page, the other 104 on the second
        self.assertEqual(len(older), 104)
        self.assertEqual(older[:2], ["w99", "w98"])
        self.assertEqual(older[-4:], ["b2", "b1", "b0", "g"])
        self.assertEqual(page("page=2"), [])
        self.assertEqual(page("page=x"), self.ids(""))
        self.assertEqual(page("page=-3"), self.ids(""))
        self.assertEqual(page("provider=wavespeed&page=1"), [f"w{i}" for i in range(99, -1, -1)])

    def test_a_filter_reaches_batches_older_than_the_newest(self):
        self.assertEqual(self.ids("provider=bfl"), ["b2", "b1", "b0"])
        self.assertEqual(self.ids("model=bf&model=gone"), ["b2", "b1", "b0", "g"])
        self.assertEqual(self.ids("q=owl+BLUE"), ["b2", "b1", "b0"])
        self.assertEqual(self.ids("type=video"), ["g"])
        self.assertEqual(self.ids("after=101&before=10000"), ["b2", "b1"])
        self.assertEqual(self.ids("provider=bfl&q=owl+2"), ["b2"])
        self.assertEqual(len(self.ids("provider=wavespeed")), server.RESULTS_SHOWN)

    def test_aspect_resolution_and_reference_filters(self):
        self.assertEqual(self.ids("aspect=16:9&aspect=1:1"), ["b2", "b1"])
        self.assertEqual(self.ids("shape=portrait"), ["b0"])
        self.assertEqual(self.ids("shape=square"), ["b1"])
        self.assertEqual(self.ids("shape=landscape"), ["b2"])
        self.assertEqual(self.ids("resolution=4k&resolution=2k"), ["b1", "b0"])
        self.assertEqual(self.ids("refs=with"), ["b1", "b0"])
        self.assertEqual(len(self.ids("refs=without")), server.RESULTS_SHOWN)
        self.assertEqual(self.ids("refs=without&provider=bfl"), ["b2"])

    def test_fave_filter_keeps_batches_with_a_fave(self):
        server.BATCHES["b1"]["jobs"] = ["b1-1", "b1-2"]
        server.JOBS["b1-1"] = dict(files=["/x/owl 1.png"])
        server.JOBS["b1-2"] = dict(files=["/x/owl 2.png"], faves={"/x/owl 2.png": ""})   # a fave with no mark in its name
        server.BATCHES["w3"]["jobs"] = ["w3-1"]
        server.JOBS["w3-1"] = dict(files=["/x/fox +++.png"])   # a " +++" name alone does not make a fave
        self.assertEqual(self.ids("fave=only"), ["b1"])
        self.assertEqual(self.ids("fave=only&provider=wavespeed"), [])

    def test_same_prompt_keeps_every_batch_of_that_prompt_across_models(self):
        server.BATCHES["w5"]["prompt"] = "blue OWL  1 "   # the same prompt with other spacing, on another model, newer
        self.assertEqual(self.ids("prompt=blue+OWL+1"), ["w5", "b1"])
        self.assertEqual(self.ids("prompt=blue+owl+1"), [])   # the exact prompt, not a word search
        self.assertEqual(self.ids("prompt=blue+OWL+1&provider=bfl"), ["b1"])
        self.assertEqual(self.ids("prompt=never+made"), [])
        self.assertEqual(server.prompt_key("  a \n b  "), "a b")

    def test_public_batch_sends_the_look(self):
        b = server.public_batch(server.BATCHES["b1"])
        self.assertEqual((b["aspect"], b["resolution"], b["refs"]), ("1:1", "2k", 1))
        b = server.public_batch(server.BATCHES["w0"])
        self.assertEqual((b["aspect"], b["resolution"], b["refs"]), (None, None, 0))

    def test_public_batch_settings_use_saved_values_only(self):
        b = server.BATCHES["b0"]
        b["draft"].update(options={"quality": "low"}, format="png", seed=0,
                          api_inputs={"private": "not for a tooltip"})
        b["params"] = {"options": {"quality": "high"}}
        self.assertEqual(server.public_batch(b)["settings"],
                         {"options": {"quality": "low"}, "format": "png", "seed": 0})
        old = server.BATCHES["b1"]
        old["params"].update(options={"quality": "medium"}, format="jpeg", seed=-1)
        self.assertEqual(server.public_batch(old)["settings"]["options"], {"quality": "medium"})
        self.assertEqual(server.public_batch(server.BATCHES["w0"])["settings"], {"options": {}})
        video = dict(id="v", created=0, model="vid", prompt="pan", jobs=[], params={"duration": 5})
        self.assertEqual(server.public_batch(video)["settings"]["duration"], 5)

    def test_history_looks_lists_every_aspect_and_resolution(self):
        self.assertEqual(server.history_looks(), {"aspects": ["16:9", "1:1", "4:5"], "resolutions": ["2k", "4k"]})

    def test_aspect_shape(self):
        self.assertEqual([server.aspect_shape(a) for a in ("21:9", "9:16", "1:1", "auto", None, "1:0")],
                         ["landscape", "portrait", "square", "", "", ""])

    def test_history_models_lists_every_model_used(self):
        self.assertEqual(server.history_models(), ["bf", "gone", "ws"])


if __name__ == "__main__":
    unittest.main()

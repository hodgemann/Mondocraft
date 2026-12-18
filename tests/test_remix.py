"""Mock-server tests (no network, no paid calls). Run: python3 -m unittest discover -s tests"""
import base64
import json
import random
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
MOCK = {"upload_ok": True, "submits": [], "uploads": 0, "out_ext": ".png"}


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _j(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        if self.path.endswith("/model/price"):
            MOCK["quotes"].append(json.loads(raw))
            return self._j({"code": 200, "data": {"price": 0.05, "discounted_price": 0.045}})
        if self.path.endswith("/media/upload/binary"):
            if not MOCK["upload_ok"]:
                return self._j({"error": "boom"}, 500)
            MOCK["uploads"] += 1
            return self._j({"data": {"download_url": f"http://127.0.0.1:{self.server.server_port}/ref{MOCK['uploads']}.png"}})
        MOCK["submits"].append((self.path, json.loads(raw)))
        if self.path.startswith("/v1/"):  # Black Forest Labs
            MOCK["bfl_key"] = self.headers.get("x-key")
            if MOCK.get("submit_status", 200) != 200:
                return self._j({"detail": "prompt rejected"}, MOCK["submit_status"])
            rid = f"bfl{len(MOCK['submits'])}"
            return self._j({"id": rid, "polling_url": MOCK.get("bfl_poll_base", f"http://127.0.0.1:{self.server.server_port}")
                            + f"/v1/get_result?id={rid}", "cost": 4.5})
        if MOCK.get("submit_status", 200) != 200:
            return self._j({"error": "prompt rejected"}, MOCK["submit_status"])
        self._j({"data": {"id": f"req{len(MOCK['submits'])}"}})

    def do_GET(self):
        if self.path.startswith("/rates"):  # Frankfurter exchange rates
            MOCK["rate_reads"] = MOCK.get("rate_reads", 0) + 1
            return self._j({"amount": 1.0, "base": "USD", "date": "2026-11-06",
                            "rates": {"GBP": 0.75, "NZD": 1.8, "AUD": 1.45, "XYZ": 2.0}})
        if self.path.endswith("/v1/credits"):  # Black Forest Labs
            MOCK["credits_key"] = self.headers.get("x-key")
            return self._j(MOCK["credits_payload"], MOCK["credits_status"])
        if self.path.startswith("/v1/get_result"):
            rid = self.path.split("id=")[1]
            if MOCK.get("prediction_status") == "failed":
                return self._j({"id": rid, "status": "Content Moderated"})
            return self._j({"id": rid, "status": "Ready",
                            "result": {"sample": f"http://127.0.0.1:{self.server.server_port}/out-{rid}{MOCK['bfl_out_ext']}"}})
        if self.path.endswith("/balance"):
            MOCK["balance_auth"] = self.headers.get("Authorization")
            return self._j(MOCK["balance_payload"], MOCK["balance_status"])
        if "/predictions/" in self.path:
            if MOCK.get("prediction_status") == "failed":
                return self._j({"data": {"status": "failed", "error": "prompt rejected"}})
            port = self.server.server_port
            rid = self.path.split("/predictions/")[1].split("/")[0]  # like WaveSpeed: every output has its own URL
            count = MOCK.get("output_count", 1)
            outputs = [f"http://127.0.0.1:{port}/out-{rid}{f'-{i}' if count > 1 else ''}{MOCK['out_ext']}"
                       for i in range(1, count + 1)]
            return self._j({"data": {"status": "completed", "outputs": outputs}})
        MOCK["downloads"].append(self.path)
        if MOCK.get("download_fail_suffix") and self.path.endswith(MOCK["download_fail_suffix"]):
            return self._j({"error": "download unavailable"}, 503)
        self.send_response(200)
        self.send_header("Content-Length", str(len(PNG)))
        self.end_headers()
        self.wfile.write(PNG)


def wait(pred, t=10):
    end = time.time() + t
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not hasattr(Base, "srv"):  # one mock WaveSpeed for the whole run (server.BASE is read at import)
            Base.srv = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
            threading.Thread(target=Base.srv.serve_forever, daemon=True).start()
            os.environ["WAVESPEED_BASE_URL"] = f"http://127.0.0.1:{Base.srv.server_port}/api/v3"
            os.environ["WAVESPEED_API_KEY"] = "test-key"
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import server
        server.BASE = os.environ["WAVESPEED_BASE_URL"]  # another test module may have imported server first
        cls.s = server
        cls.tmp = Path(tempfile.mkdtemp())
        server.CONFIG = cls.tmp / "config.json"
        server.HISTORY = cls.tmp / "history.jsonl"
        server.PROMPTS = cls.tmp / "prompts.json"
        server.PROMPT_REJECTIONS = cls.tmp / "prompt_rejections.json"
        server.REMIX_REJECTIONS = cls.tmp / "remix_rejections.json"
        server.REFURLS = cls.tmp / "refurls.json"
        server.API_CONNECTIONS = cls.tmp / "secrets" / "apis.enc"
        server.REF_CACHE = cls.tmp / "ref_cache"
        server.API_CONNECTION_KEY = cls.tmp / "secrets" / "apis.key"
        server.PROMPT_KEY = cls.tmp / "secrets" / "prompts.key"
        server.MODEL_UPDATES_FILE = cls.tmp / "model_updates.json"
        server.POLL_SECONDS = 0.01
        server.save_config({"download_dir": str(cls.tmp / "dl")})

    def setUp(self):
        MOCK.update(upload_ok=True, submits=[], uploads=0, out_ext=".png", bfl_out_ext=".jpeg", output_count=1,
                    download_fail_suffix=None, downloads=[], quotes=[], submit_status=200, prediction_status="completed",
                    balance_payload={"code": 200, "message": "success", "data": {"balance": 50.25}},
                    balance_status=200, balance_auth=None,
                    credits_payload={"credits": 250.0}, credits_status=200, credits_key=None)
        self.s.REFURLS.unlink(missing_ok=True)
        self.s.MODEL_UPDATES_FILE.unlink(missing_ok=True)

    def gen(self, **kw):
        p = dict(model="gpt2", prompt="a cat", aspect="5:4", resolution="1k", format="png",
                 options={"quality": "low"}, count=1, refs=[])
        p.update(kw)
        b = self.s.start_batch(p)
        self.assertTrue(wait(lambda: all(self.s.JOBS[j]["status"] in ("done", "failed") for j in b["jobs"])))
        return b


class RemixTests(Base):
    def test_warm_up_leaves_no_families_or_corpus_work_for_the_first_remix(self):
        import prompt_nlp
        import prompt_remix
        if not prompt_nlp.styles():
            self.skipTest("spaCy and an English model are not installed")
        frame = "in a soft watercolor style with warm practical lighting, no text, no words."
        texts = [f"A red fox sleeps under an old oak tree beside a frozen river at dawn, {frame}",
                 f"A grey owl watches a quiet harbor full of fishing boats from a broken mast, {frame}",
                 f"Two tiny robots repair a brass telescope on a crowded rooftop garden at night, {frame}",
                 f"A sleepy dragon guards a pile of golden teacups inside a mossy cave, {frame}"]
        self.s.PROMPTS.write_text(json.dumps([dict(id=str(i), text=t, model="gpt2", kind="image", created=i,
                                                   last_used=10 - i, t2i=True) for i, t in enumerate(texts)]))
        self.addCleanup(self.s.PROMPTS.unlink, missing_ok=True)
        self.s.warm_remix()
        calls = []
        real_near, real_init = prompt_remix.near_features, prompt_nlp.Corpus.__init__
        with patch.object(prompt_remix, "near_features", lambda a, b: calls.append("near") or real_near(a, b)), \
                patch.object(prompt_nlp.Corpus, "__init__",
                             lambda cp, *a, **k: calls.append("corpus") or real_init(cp, *a, **k)), \
                patch.object(self.s, "_recent_remixes", {}):
            self.s.remix_draft("image", random.Random(1), "swap")
            self.s.save_prompt(texts[2], "gpt2", kind="image")   # a last_used bump keeps the source order
            self.s.remix_draft("image", None, "swap")
        self.assertEqual(calls, [])

    def test_warming_flag_is_set_only_while_warm_up_runs(self):
        import urllib.request
        started, release = threading.Event(), threading.Event()
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def warming():
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/api/prompts/remix/warming") as r:
                return json.load(r)["warming"]

        self.assertFalse(warming())
        with patch.object(self.s, "_warm_remix", lambda: (started.set(), release.wait(5))):
            t = threading.Thread(target=self.s.warm_remix)
            t.start()
            self.assertTrue(started.wait(5))
            self.assertTrue(warming())
            release.set()
            t.join(5)
        self.assertFalse(warming())

        def fail():
            raise RuntimeError("boom")
        with patch.object(self.s, "_warm_remix", fail):
            with self.assertRaises(RuntimeError):
                self.s.warm_remix()
        self.assertFalse(self.s.remix_warming())

    def test_plain_generation_and_draft(self):
        b = self.gen(count=3, prompt="three cats")
        self.assertEqual([self.s.JOBS[j]["status"] for j in b["jobs"]], ["done"] * 3)
        self.assertEqual(len(MOCK["submits"]), 3)
        self.assertTrue(MOCK["submits"][0][0].endswith("openai/gpt-image-2/text-to-image"))
        d = self.s.draft_of(b)
        self.assertEqual((d["model"], d["prompt"], d["aspect"], d["count"], d["options"]), ("gpt2", "three cats", "5:4", 3, {"quality": "low"}))

    def test_export_info_sits_next_to_first_output(self):
        b = self.gen(count=2, prompt="two dogs", options={"quality": "high"})
        first = self.s.JOBS[b["jobs"][0]]["files"][0]
        txt = Path(self.s.export_batch_info(b["id"]))
        self.assertEqual((txt.parent, txt.stem, txt.suffix), (Path(first).parent, Path(first).stem, ".txt"))
        self.assertEqual(txt.read_text(), "Model: GPT Image 2 (gpt2)\nQuality: high\nResolution: 1k\n"
                                          "Aspect ratio: 5:4\n\ntwo dogs\n")

    def test_export_info_named_after_dropped_result(self):
        b = self.gen(count=2, prompt="two dogs")
        second = self.s.JOBS[b["jobs"][1]]["files"][0]
        txt = Path(self.s.export_batch_info(b["id"], second))
        self.assertEqual((txt.parent, txt.stem, txt.suffix), (Path(second).parent, Path(second).stem, ".txt"))
        self.assertIn("two dogs", txt.read_text())
        other = self.gen(prompt="a cat")
        with self.assertRaises(ValueError):   # a result of another batch
            self.s.export_batch_info(b["id"], self.s.JOBS[other["jobs"][0]]["files"][0])

    def test_export_info_leaves_out_content_filter(self):
        b = self.gen(prompt="a fox", options={"quality": "high", "enable_content_filter": True})
        self.assertNotIn("Content filter", Path(self.s.export_batch_info(b["id"])).read_text())

    def test_generated_image_as_reference(self):
        first = self.gen()
        path = self.s.JOBS[first["jobs"][0]]["files"][0]
        self.s.REFURLS.unlink()  # no hosted copy known (e.g. older than 7 days): must upload
        MOCK["submits"].clear()
        b = self.gen(refs=[{"file": path, "slot": 0}], prompt="remix")
        self.assertEqual(MOCK["uploads"], 1)
        self.assertTrue(MOCK["submits"][0][0].endswith("openai/gpt-image-2/edit"))
        self.assertEqual(MOCK["submits"][0][1]["images"], b["ref_urls"])
        self.assertEqual(b["uploaded"][0]["slot"], 0)
        self.assertEqual(self.s.draft_of(b)["refs"], b["ref_urls"])

    def test_file_reference_must_be_a_generated_image(self):
        b = self.gen(refs=[{"file": "/etc/passwd", "slot": 0}])
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertIn("no longer available", job["error"])

    def test_retry_after_failed_reference_upload(self):
        MOCK["upload_ok"] = False
        first_path = self.s.JOBS[self.gen()["jobs"][0]]["files"][0]
        self.s.REFURLS.unlink()  # no hosted copy known, so an upload is needed (and fails)
        b = self.gen(refs=[{"file": first_path, "slot": 0}])
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        MOCK["upload_ok"] = True  # the bug: retry used to strand the job as "queued" forever
        self.s.retry_job(job)
        self.assertTrue(wait(lambda: job["status"] in ("done", "failed")))
        self.assertEqual(job["status"], "done")

    def test_history_survives_restart_with_draft(self):
        b = self.gen(prompt="persist me", aspect="3:2")
        self.s.BATCHES.clear(); self.s.JOBS.clear(); self.s.ALLOWED_FILES.clear()
        self.s.load_history()
        d = self.s.draft_of(self.s.BATCHES[b["id"]])
        self.assertEqual((d["prompt"], d["aspect"], d["model"]), ("persist me", "3:2", "gpt2"))
        self.assertEqual(self.s.public_batch(self.s.BATCHES[b["id"]])["aspect"], "3:2")

    def test_symlinked_image_is_never_read(self):
        b = self.gen()
        real = Path(self.s.JOBS[b["jobs"][0]]["files"][0])
        secret = self.tmp / "secret.txt"
        secret.write_text("top secret")
        link = real.with_name("linked.png")
        link.symlink_to(secret)
        self.s.ALLOWED_FILES.add(str(link))
        self.assertIsNone(self.s.safe_image_path(str(link)))
        self.assertIsNotNone(self.s.safe_image_path(str(real)))

    def test_draft_keeps_intended_refs_when_upload_failed(self):
        path = self.s.JOBS[self.gen()["jobs"][0]]["files"][0]
        self.s.REFURLS.unlink()  # no hosted copy known, so an upload is needed (and fails)
        MOCK["upload_ok"] = False
        b = self.gen(refs=[{"file": path, "slot": 0}, {"url": "https://example.com/a.png", "slot": 1}])
        self.assertEqual(self.s.draft_of(b)["refs"], [path, "https://example.com/a.png"])

    def test_two_retries_resolve_references_once(self):
        path = self.s.JOBS[self.gen()["jobs"][0]]["files"][0]
        self.s.REFURLS.unlink()  # no hosted copy known, so an upload is needed (and fails)
        MOCK["upload_ok"] = False
        b = self.gen(count=2, refs=[{"file": path, "slot": 0}])
        jobs = [self.s.JOBS[j] for j in b["jobs"]]
        self.assertEqual([j["status"] for j in jobs], ["failed", "failed"])
        MOCK["upload_ok"] = True
        MOCK["uploads"] = 0
        for j in jobs:
            self.s.retry_job(j)
        self.assertTrue(wait(lambda: all(j["status"] in ("done", "failed") for j in jobs)))
        self.assertEqual([j["status"] for j in jobs], ["done", "done"])
        self.assertEqual(MOCK["uploads"], 1)


class HostedUrlTests(Base):
    def first_image(self):
        return self.s.JOBS[self.gen()["jobs"][0]]["files"][0]

    def test_generated_image_reuses_its_wavespeed_url_without_uploading(self):
        path = self.first_image()
        self.assertRegex(self.s.cached_url("file:" + path), rf"^http://127\.0\.0\.1:{Base.srv.server_port}/out-req\d+\.png$")
        MOCK["submits"].clear()
        b = self.gen(refs=[{"file": path, "slot": 0}], prompt="reuse")
        self.assertEqual(MOCK["uploads"], 0)
        self.assertEqual(MOCK["submits"][0][1]["images"], [self.s.cached_url("file:" + path)])
        self.assertEqual(b["uploaded"][0]["slot"], 0)  # the GUI uses this to show the URL in the slot

    def test_refurl_endpoint_returns_the_download_url_until_it_expires(self):
        import urllib.request
        from urllib.parse import quote
        path = self.first_image()
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_port}/api/refurl?p={quote(path)}"
            with urllib.request.urlopen(url) as response:
                self.assertEqual(json.load(response)["url"], self.s.cached_url("file:" + path))
            entries = self.s._refurls()
            for entry in entries["urls"].values():
                entry["ts"] -= 8 * 24 * 3600
            self.s.REFURLS.write_text(json.dumps(entries))
            with urllib.request.urlopen(url) as response:
                self.assertIsNone(json.load(response)["url"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_urls_keep_the_lifetime_of_the_provider_that_recorded_them(self):
        stamp = time.time() - 15 * 24 * 3600
        with patch.object(self.s.provider, "URL_TTL", 10 * 24 * 3600):
            self.s.remember_url("file:short.png", "https://example.com/short.png", ts=stamp)
        with patch.object(self.s.provider, "URL_TTL", 20 * 24 * 3600):
            self.s.remember_url("file:long.png", "https://example.com/long.png", ts=stamp)
        self.assertFalse(self.s.url_alive("https://example.com/short.png"))
        self.assertTrue(self.s.url_alive("https://example.com/long.png"))
        self.assertEqual(self.s._refurls()["urls"]["https://example.com/long.png"]["provider"], "wavespeed")

    def test_url_older_than_seven_days_is_uploaded_again(self):
        path = self.first_image()
        d = json.loads(self.s.REFURLS.read_text())
        for v in d["urls"].values():
            v["ts"] -= 8 * 24 * 3600
        self.s.REFURLS.write_text(json.dumps(d))
        self.assertIsNone(self.s.cached_url("file:" + path))
        b = self.gen(refs=[{"file": path, "slot": 0}])
        self.assertEqual(MOCK["uploads"], 1)
        self.assertEqual(self.s.cached_url("file:" + path), b["ref_urls"][0])  # fresh upload remembered

    def test_dropped_file_uploaded_once_per_week(self):
        data = "data:image/png;base64," + base64.b64encode(PNG).decode()
        self.gen(refs=[{"data": data, "name": "a.png", "slot": 0}])
        self.gen(refs=[{"data": data, "name": "a.png", "slot": 0}])
        self.assertEqual(MOCK["uploads"], 1)

    def test_draft_swaps_an_expired_url_for_its_source_file(self):
        path = self.first_image()
        b = self.gen(refs=[{"file": path, "slot": 0}])
        url = b["ref_urls"][0]
        self.assertEqual(self.s.draft_of(b)["refs"], [url])
        d = json.loads(self.s.REFURLS.read_text())
        d["urls"][url]["ts"] -= 8 * 24 * 3600
        self.s.REFURLS.write_text(json.dumps(d))
        self.assertEqual(self.s.draft_of(b)["refs"], [path])  # reopen -> uploaded afresh on Generate
        self.assertEqual(self.s.live_ref("https://example.com/mine.png"), "https://example.com/mine.png")

    def test_pasted_url_is_used_as_is(self):
        b = self.gen(refs=[{"url": "https://example.com/mine.png", "slot": 0}])
        self.assertEqual((MOCK["uploads"], b["ref_urls"]), (0, ["https://example.com/mine.png"]))


class ModelTests(Base):
    def test_server_uses_independent_wavespeed_defaults(self):
        from providers import wavespeed
        self.assertIsNot(self.s.MODELS, wavespeed.MODELS)
        self.assertIsNot(self.s.MODELS["gpt2"], wavespeed.MODELS["gpt2"])
        self.assertEqual(wavespeed.MODELS["gpt2"]["label"], "GPT Image 2")

    def test_qwen_pro_remains_separate_from_the_new_standard_model(self):
        m = self.s.MODELS["qwen3-pro"]
        self.assertEqual((m["label"], m["t2i"], m["edit"]), ("Qwen Image 3.0 Pro", "alibaba/qwen-image-3.0-pro/text-to-image", "alibaba/qwen-image-3.0-pro/edit"))
        self.assertEqual(self.s.MODELS["qwen3"]["t2i"], "alibaba/qwen-image-3.0/text-to-image")
        self.assertIn("qwen3-pro", self.s.visible_models())
        self.assertNotIn("qwen3", self.s.visible_models())


class ContentFilterTests(Base):
    """WaveSpeed's content filter is shown on every WaveSpeed model, off by default, and every request states it."""

    def test_every_wavespeed_model_offers_it_off(self):
        ws = [m for m in self.s.MODELS.values() if m["provider"] == "wavespeed" and m.get('kind') not in ('3d', 'audio')]
        self.assertTrue(ws)
        for m in ws:
            opt = [o for o in m["options"] if o["key"] == "enable_content_filter"]
            self.assertEqual(len(opt), 1, m["label"])
            self.assertIs(opt[0]["default"], False)
            self.assertTrue(opt[0]["every_endpoint"])
        self.assertFalse(any(o["key"] == "enable_content_filter" for m in self.s.MODELS.values()
                             if m["provider"] == "bfl" for o in m["options"]))
        self.assertFalse(any(o["key"] == "enable_content_filter" for m in self.s.MODELS.values()
                             if m.get("kind") == "audio" for o in m["options"]))

    def test_requests_send_the_choice(self):
        p = dict(model="seedream5-pro", prompt="a heron", aspect="1:1", resolution="2k", format="png", options={})
        self.assertIs(self.s.build_payload(p, [], 0)[1]["enable_content_filter"], False)   # e.g. an MCP call
        p["options"] = {"enable_content_filter": True}
        self.assertIs(self.s.build_payload(p, [], 0)[1]["enable_content_filter"], True)
        v = dict(model="seedance25", prompt="a fox", aspect="16:9", resolution="720p", duration=5, ref_mode="frames",
                 options={"enable_content_filter": True})
        self.assertIs(self.s.build_payload(v, [], 0)[1]["enable_content_filter"], True)   # catalog video model


class ProviderSwitchTests(Base):
    """Each provider serves its own catalog; the NSFW group (WaveSpeed: Spicy) appears only where the catalog has one."""

    def state(self):
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/api/state") as response:
                return json.load(response)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_nsfw_models_stay_with_the_provider_that_offers_them(self):
        from types import SimpleNamespace
        from providers import wavespeed
        other = SimpleNamespace(MODELS={"plain-image": dict(label="Plain Image", kind="image", price={"1k": 0.01}),
                                        "plain-video": dict(label="Plain Video", kind="video", price={"per_second": {"720p": 0.1}})},
                                MODEL_OVERRIDES_FILE="other_override_missing.json", DEFAULT_DISCOUNTS={})
        original = self.s.load_config()
        self.s.save_config({**original, "visible_models": ["gpt2", "seedance25-spicy", "wan3-spicy"]})
        try:
            state = self.state()
            self.assertEqual(state["nsfw_group"], "Spicy")
            self.assertIn("seedance25-spicy", state["visible_models"])
            self.s.use_catalog(other)
            state = self.state()
            self.assertEqual(set(state["models"]), {"plain-image", "plain-video"})
            self.assertFalse(any(m.get("nsfw") for m in state["models"].values()))
            self.assertIsNone(state["nsfw_group"])
            self.assertEqual(state["visible_models"], ["plain-image", "plain-video"])  # saved WaveSpeed picks do not carry over
            other.MODELS["open-video"] = dict(label="Open Video", kind="video", nsfw=True, price={"per_second": {"720p": 0.1}})
            self.s.use_catalog(other)
            self.assertEqual(self.state()["nsfw_group"], "NSFW")  # a provider with no name for the group gets a plain one
        finally:
            self.s.use_catalog(*self.s.CATALOG_PROVIDERS)
            self.s.save_config(original)
        self.assertEqual(self.state()["nsfw_group"], "Spicy")
        self.assertIn("seedance25-spicy", self.s.MODELS)


class ImageCatalogTests(Base):
    def test_seedream55_endpoints_and_layer_outputs(self):
        self.assertEqual((self.s.MODELS["seedream55"]["default_resolution"],
                          self.s.MODELS["seedream55"]["default_aspect"]), ("1.5k", "3:2"))
        self.assertEqual(self.s.MODELS["seedream55-layers"]["default_resolution"], "1.5k")
        t2i = dict(model="seedream55", prompt="a cat", aspect="3:2", resolution="2k", format="png",
                   options={"background": "auto"})
        path, body = self.s.build_payload(t2i, [], 0)
        self.assertEqual(path, "bytedance/seedream-v5.5")
        self.assertEqual(body["resolution"], "2k")
        path, body = self.s.build_payload(t2i, ["https://example.com/ref.png"], 0)
        self.assertEqual(path, "bytedance/seedream-v5.5/edit")
        self.assertEqual(body["images"], ["https://example.com/ref.png"])
        layers = dict(model="seedream55-layers", prompt="", aspect="auto", resolution="1k", format="png", options={})
        path, body = self.s.build_payload(layers, ["https://example.com/ref.png"], 0)
        self.assertEqual(path, "bytedance/seedream-v5.5/layer-decomposition")
        self.assertEqual(body, {"image": "https://example.com/ref.png", "resolution": "1k",
                                "output_format": "png", "max_images": 5, "enable_content_filter": False})
        self.assertRaisesRegex(ValueError, "source image", self.s.start_batch, {**layers, "refs": []})
        self.assertRaisesRegex(ValueError, "exactly one", self.s.start_batch,
                               {**layers, "refs": [{"url": "https://example.com/a.png"},
                                                   {"url": "https://example.com/b.png"}]})
        self.assertRaisesRegex(ValueError, "source image", self.s.estimate_cost,
                               "seedream55-layers", "1k", {}, 0, 1, aspect="auto")
        self.assertRaisesRegex(self.s.provider.ProviderError, "whole number", self.s.build_payload,
                               {**layers, "options": {"max_images": 2.5}}, ["https://example.com/ref.png"], 0)
        MOCK["output_count"] = 3
        batch = self.gen(**layers, refs=[{"url": "https://example.com/ref.png"}])
        self.assertEqual(len(self.s.JOBS[batch["jobs"][0]]["files"]), 3)

    def test_every_pictured_image_family_is_available_and_new_ones_start_unchecked(self):
        expected = {"Seedream 5.0 Pro", "Seedream 5 Flash", "Seedream 5 Lite", "Seedream 4.5",
                    "GPT Image 2.6", "GPT Image 2.5", "GPT Image 2", "GPT Image 1.5", "Nano Banana 3", "Nano Banana 2.1", "Nano Banana 2",
                    "Nano Banana Pro", "Nano Banana 2 Lite", "Nano Banana", "MiniMax H3", "P-H3 Image", "Qwen Image 3.0",
                    "Qwen Image 2.0", "Qwen Image", "WAN 2.7", "WAN 2.6", "WAN 2.5",
                    "FLUX 3.1", "FLUX 3 Klein", "FLUX 2 Klein", "Z-Image Turbo",
                    "Grok Imagine Image 2.0", "Midjourney V8.1", "Ideogram 4.5", "Krea 3", "MiniMax H3 Image",
                    "Ideogram 4.6", "MAI Image 2.7", "MAI Image 2.7 Flash", "Bria RMBG 3.0",
                    "Kling Image 4.0 Edit", "Kling Image 4.0 Image Set"}
        labels = {m["label"] for m in self.s.MODELS.values() if not self.s.is_video(m)}
        self.assertTrue(expected <= labels, expected - labels)
        self.assertEqual(len([m for m in self.s.MODELS.values()
                              if m.get("remote_price") and m.get('kind') not in ('3d', 'audio') and not self.s.is_video(m) and m["provider"] == "wavespeed"]), 39)
        self.assertTrue(all(k in self.s.visible_models() for k in self.s.DEFAULT_VISIBLE_MODELS))
        self.assertFalse(any(k in self.s.visible_models() for k, m in self.s.MODELS.items()
                             if m.get("remote_price") and not m.get("default_visible")))

    def test_single_image_edits_style_references_and_integer_options(self):
        U = ["https://example.com/a.png", "https://example.com/b.png"]
        build = lambda model, refs=(), aspect=None, **options: self.s.build_payload(
            dict(model=model, prompt="a cat", aspect=aspect or self.s.MODELS[model]["default_aspect"],
                 resolution=self.s.MODELS[model]["default_resolution"], format=self.s.MODELS[model]["default_format"],
                 options=options), list(refs), 0)
        path, body = build("ideogram45", U, aspect="auto")
        self.assertEqual(path, "ideogram-ai/ideogram-v4.5/edit")
        self.assertEqual((body["image"], body["reference_images"]), (U[0], U[1:]))
        self.assertFalse({"aspect_ratio", "resolution", "images"} & set(body))
        path, body = build("grok-image2", U, aspect="auto")
        self.assertNotIn("aspect_ratio", body)
        self.assertEqual(body["images"], U)
        path, body = build("minimax-h3-image", U, aspect="auto")
        self.assertEqual((path, body["images"], body["resolution"]), ("minimax/h3-image/edit", U, "2k"))
        self.assertNotIn("aspect_ratio", body)
        path, body = build("minimax-h3-image", [], aspect="9:21")
        self.assertEqual((path, body["aspect_ratio"], body["output_format"]), ("minimax/h3-image/text-to-image", "9:21", "png"))
        self.assertNotIn("seed", body)
        path, body = build("midjourney81", U[:1], quality="4", stylize="250")
        self.assertEqual((path, body["sref"], body["quality"], body["stylize"]), ("midjourney/text-to-image", U[0], 4, 250))
        self.assertNotIn("images", body)
        for key in ("gpt26", "grok-image2", "midjourney81", "ideogram45", "krea3", "minimax-h3-2k", "minimax-h3-image",
                    "fal-h3-image", "fal-h3-image-highspeed", "flux31"):
            self.assertTrue(self.s.MODELS[key]["released"])
            self.assertNotIn(key, self.s.visible_models())

    def test_copycat_and_magi_use_the_selected_endpoints(self):
        image = "https://example.com/image.png"
        audio = "https://example.com/audio.mp3"
        video = "https://example.com/video.mp4"
        for variant in ("ranking", "podcast", "interview", "talking"):
            model = "copycat-" + variant
            meta = self.s.MODELS[model]
            params = dict(model=model, prompt="A neutral clip", ref_mode="text",
                          options={opt["key"]: opt["default"] for opt in meta["options"]})
            path, body = self.s.build_payload(params, [image], 0)
            self.assertEqual(path, "wavespeed-ai/copycat/" + variant)
            self.assertEqual((body["resolution"], body["duration"], body["aspect_ratio"], body["reference_images"]),
                             ("480p", 15, "9:16", [image]))
            self.assertEqual(self.s.video_aspects(meta, params, 1), ["9:16", "16:9"])
        base = dict(model="magi-2", prompt="A neutral clip", options={"generate_audio": True})
        path, body = self.s.build_payload(base, [], 0)
        self.assertEqual(path, "sand-ai/magi-2/text-to-video")
        self.assertNotIn("seed", body)
        self.assertNotIn("resolution", body)
        path, body = self.s.build_payload(dict(base, ref_mode="frames", aspect="auto", seed=4), [image, image], 1)
        self.assertEqual((path, body["image"], body["last_image"], body["seed"]),
                         ("sand-ai/magi-2/image-to-video", image, image, 5))
        self.assertNotIn("aspect_ratio", body)
        path, body = self.s.build_payload(dict(base, ref_mode="refs", api_inputs={"videos": [video], "audios": [audio]}), [], 0)
        self.assertEqual((path, body["videos"], body["audios"]), ("sand-ai/magi-2/reference-to-video", [video], [audio]))
        with self.assertRaises(self.s.provider.ProviderError):
            self.s.build_payload(dict(base, ref_mode="refs"), [], 0)

    def test_video_schema_refresh_2026_12_07(self):
        models = self.s.MODELS
        self.assertTrue(models["magi-2"]["seed"])   # documented by WaveSpeed though its schema dropped it
        self.assertEqual(models["kling4"]["resolutions"], ["720p", "1080p", "4k"])
        self.assertEqual(models["kling4"]["default_resolution"], "720p")
        for key in ("kling3", "kling26"):
            self.assertFalse(models[key]["negative"])
        for key in ("kling3", "kling-o3"):
            self.assertNotIn("shot_type", [o["key"] for o in models[key]["options"]])
        path, body = self.s.build_payload(dict(model="kling4", prompt="A neutral clip", resolution="4k"), [], 0)
        self.assertEqual((path, body["resolution"]), ("kwaivgi/kling-v4.0/text-to-video", "4k"))
        path, body = self.s.build_payload(dict(model="kling3", prompt="A neutral clip", negative="blur"), [], 0)
        self.assertNotIn("negative_prompt", body)

    def test_image_endpoint_inputs_are_all_offered(self):
        self.U = ["https://example.com/a.png"]
        build = lambda model, refs=(), **options: self.s.build_payload(
            dict(model=model, prompt="a cat", aspect=self.s.MODELS[model]["default_aspect"],
                 resolution=self.s.MODELS[model]["default_resolution"], format=self.s.MODELS[model]["default_format"],
                 options={o["key"]: o["default"] for o in self.s.MODELS[model]["options"]} | options), list(refs), 0)
        _, payload = build("gpt25", self.U[:1], mask_image="https://example.com/mask.png")
        self.assertEqual(payload["mask_image"], "https://example.com/mask.png")
        self.assertNotIn("mask_image", build("gpt25", self.U[:1])[1])          # left empty: not sent
        self.assertNotIn("mask_image", build("gpt25", mask_image="https://example.com/mask.png")[1])  # edit only
        self.assertEqual(build("gpt15", self.U[:1], input_fidelity="low")[1]["input_fidelity"], "low")
        self.assertNotIn("input_fidelity", build("gpt15")[1])
        self.assertIs(build("wan27-image")[1]["thinking_mode"], True)
        self.assertNotIn("thinking_mode", build("wan27-image", self.U[:1])[1])
        self.assertEqual(build("z-image-turbo", strength="0.3")[1]["strength"], 0.3)
        with self.assertRaisesRegex(self.s.provider.ProviderError, "Strength"):
            build("z-image-turbo", strength="2")
        path, payload = build("nano-banana-pro-ultra", self.U[:1])
        self.assertEqual((path, payload["resolution"]), ("google/nano-banana-pro/edit-ultra", "4k"))
        path, payload = build("nano-banana-pro-multi")
        self.assertEqual((path, payload["aspect_ratio"]), ("google/nano-banana-pro/text-to-image-multi", "3:2"))
        self.assertNotIn("resolution", payload)

    def test_image_models_default_to_png_then_jpeg(self):
        for key, m in self.s.MODELS.items():
            if not self.s.is_video(m) and m["formats"]:
                self.assertEqual(m["default_format"], "png", key)
        self.assertEqual(self.s.provider._default_format(["webp", "jpeg"]), "jpeg")
        self.assertEqual(self.s.provider._default_format(["webp"]), "webp")
        self.assertIsNone(self.s.provider._default_format([]))

    def test_p_h3_uses_text_and_edit_endpoints(self):
        p = dict(model="p-h3", prompt="a cat", aspect="9:21", resolution="4k", format="webp", options={})
        path, body = self.s.build_payload(p, [], 0)
        self.assertEqual(path, "wavespeed-ai/p-h3-image/text-to-image")
        self.assertEqual((body["aspect_ratio"], body["resolution"], body["output_format"]), ("9:21", "4k", "webp"))
        path, body = self.s.build_payload(p, ["https://example.com/ref.png"], 0)
        self.assertEqual(path, "wavespeed-ai/p-h3-image/edit")
        self.assertEqual(body["images"], ["https://example.com/ref.png"])
        self.assertEqual(self.s.MODELS["p-h3"]["default_resolution"], "1k")

    def test_flux31_offers_both_modes_and_follows_the_first_image_on_auto(self):
        ref = ["https://example.com/ref.png"]
        build = lambda refs=(), aspect="1:1", **options: self.s.build_payload(
            dict(model="flux31", prompt="a cat", aspect=aspect, resolution="2k", format="png",
                 options={"mode": "fast", **options}), list(refs), 0)
        path, payload = build()
        self.assertEqual((path, payload["mode"], payload["resolution"]),
                         ("black-forest-labs/flux-3.1-image/text-to-image", "fast", "2k"))
        self.assertNotIn("seed", payload)   # the endpoint has no seed field
        path, payload = build(ref[:1], aspect="auto")
        self.assertEqual(path, "black-forest-labs/flux-3.1-image/edit")
        self.assertEqual(payload["images"], ref)
        self.assertNotIn("aspect_ratio", payload)   # auto: the edit endpoint follows the first image
        model = self.s.MODELS["flux31"]
        self.assertEqual((model["released"], model["default_format"]), ("2026-12-03", "png"))
        self.assertEqual(model["aspects_edit"][0], "auto")
        self.assertNotIn("priority_refs", model)
        self.assertNotIn("flux31", self.s.DEFAULT_VISIBLE_MODELS)   # opt-in: enabled under Options → Models

    def test_nano_banana3_text_and_edit(self):
        # WaveSpeed pages read 2026-12-08; Google's image guide: 14 references, 10 high-fidelity objects, 1K–8K.
        ref = ["https://example.com/ref.png"]
        model = self.s.MODELS["nano-banana3"]
        self.assertEqual((model["t2i"], model["edit"]),
                         ("google/nano-banana-3/text-to-image", "google/nano-banana-3/edit"))
        self.assertEqual((model["released"], model["max_refs"], model["priority_refs"]), ("2026-12-08", 14, 10))
        self.assertEqual(model["resolutions"], ["1k", "2k", "4k", "8k"])
        self.assertEqual((model["default_resolution"], model["default_format"], model["default_aspect"]),
                         ("1k", "png", "1:1"))
        self.assertEqual(model["aspects_edit"][0], "auto")
        self.assertNotIn("nano-banana3", self.s.DEFAULT_VISIBLE_MODELS)
        opts = {o["key"]: o["default"] for o in model["options"]}
        self.assertEqual(opts["background"], "auto")
        self.assertIs(opts["enable_web_search"], False)
        self.assertIs(opts["enable_content_filter"], False)

        def build(refs=(), aspect="1:1", fmt="png", resolution="1k", **options):
            return self.s.build_payload(
                dict(model="nano-banana3", prompt="a cat", aspect=aspect, resolution=resolution, format=fmt,
                     options={**opts, **options}), list(refs), 0)

        path, body = build()
        self.assertEqual(path, "google/nano-banana-3/text-to-image")
        self.assertEqual((body["aspect_ratio"], body["resolution"], body["output_format"], body["background"]),
                         ("1:1", "1k", "png", "auto"))
        self.assertIs(body["enable_web_search"], False)
        self.assertIs(body["enable_image_search"], False)
        self.assertNotIn("images", body)
        path, body = build(aspect="8:1", resolution="8k")
        self.assertEqual((path, body["aspect_ratio"], body["resolution"]),
                         ("google/nano-banana-3/text-to-image", "8:1", "8k"))
        path, body = build(ref, aspect="auto", enable_web_search=True)
        self.assertEqual(path, "google/nano-banana-3/edit")
        self.assertEqual(body["images"], ref)
        self.assertNotIn("aspect_ratio", body)   # auto: the edit endpoint follows the input image
        self.assertIs(body["enable_web_search"], True)
        with self.assertRaisesRegex(self.s.provider.ProviderError, "PNG"):
            build(fmt="jpeg", background="transparent")

    def test_wan_image_sizes_stay_within_the_maker_resolution_limits(self):
        # Longest side of the "width*height" field that keeps the total pixels inside the maker's cap,
        # per endpoint (Alibaba API references read 2026-12-04). 4K is beyond every one of them.
        ref = ["https://example.com/ref.png"]
        limits = {"wan25-image": (1440, 1280), "wan26-image": (1440, 2048), "wan27-image": (2048, 2048)}
        for model, (generate_side, edit_side) in limits.items():
            m = self.s.MODELS[model]
            self.assertNotIn("4k", m["resolutions"], model)
            for refs, side in (((), generate_side), (ref, edit_side)):
                _, body = self.s.build_payload(dict(model=model, prompt="a cat", aspect="1:1",
                                                    resolution=m["default_resolution"], options={}), refs, 0)
                self.assertEqual(body["size"], f"{side}*{side}", model)
                for aspect in ("16:9", "9:16", "21:9", "3:4"):
                    for tier in m["resolutions"]:
                        _, body = self.s.build_payload(dict(model=model, prompt="a cat", aspect=aspect,
                                                            resolution=tier, options={}), refs, 0)
                        width, height = (int(x) for x in body["size"].split("*"))
                        self.assertLessEqual(max(width, height), side, f"{model} {tier} {aspect}")

    def test_new_model_payloads_use_their_own_fields_and_endpoints(self):
        p = dict(model="gpt25", prompt="a cat", aspect="3:2", resolution="2k", format="png",
                 options={"variant": "Sunburst", "quality": "high"})
        path, body = self.s.build_payload(p, ["https://example.com/ref.png"], 0)
        self.assertEqual(path, "openai/gpt-image-2.5-sunburst/edit")
        self.assertEqual((body["quality"], body["images"]), ("high", ["https://example.com/ref.png"]))
        self.assertNotIn("variant", body)

        p.update(model="gpt15", aspect="2:3", resolution=None, options={"quality": "medium", "background": "opaque"})
        path, body = self.s.build_payload(p, [], 0)
        self.assertEqual((path, body["size"]), ("openai/gpt-image-1.5/text-to-image", "1024*1536"))
        self.assertNotIn("resolution", body)

        p.update(model="qwen", aspect="1:1", resolution="1k", format="jpeg", options={})
        path, body = self.s.build_payload(p, ["https://example.com/ref.png"], 0)
        self.assertEqual(path, "wavespeed-ai/qwen-image/edit")
        self.assertEqual(body["image"], "https://example.com/ref.png")
        self.assertNotIn("images", body)

        p.update(model="nano-banana2-lite", resolution=None, format="png")
        _, body = self.s.build_payload(p, [], 0)
        self.assertNotIn("resolution", body)

    def test_live_price_quote_uses_selected_variant_and_reference_count(self):
        quote = self.s.estimate_cost("gpt25", "2k", {"variant": "Sunburst", "quality": "high"}, 2, 3,
                                     aspect="3:2", output_format="png")
        self.assertEqual((quote["total_list_usd"], quote["total_after_discount_usd"]), (0.15, 0.135))
        self.assertEqual(MOCK["quotes"][-1]["model_id"], "openai/gpt-image-2.5-sunburst/edit")
        self.assertEqual(len(MOCK["quotes"][-1]["inputs"]["images"]), 2)
        self.assertEqual(MOCK["submits"], [])

    def test_new_image_model_runs_through_the_generation_pipeline(self):
        b = self.gen(model="qwen", prompt="restyle this", aspect="1:1", resolution="1k", format="jpeg",
                     options={}, refs=[{"url": "https://example.com/ref.png", "slot": 0}])
        self.assertEqual(self.s.JOBS[b["jobs"][0]]["status"], "done")
        path, payload = MOCK["submits"][0]
        self.assertTrue(path.endswith("wavespeed-ai/qwen-image/edit"))
        self.assertEqual(payload["image"], "https://example.com/ref.png")

    def test_menu_selection_is_saved_without_disabling_models(self):
        import urllib.error
        import urllib.request
        original = self.s.load_config()
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"

        def save(ids):
            req = urllib.request.Request(url + "/api/options", data=json.dumps({"visible_models": ids}).encode(),
                                         headers={"Content-Type": "application/json"})
            return urllib.request.urlopen(req)

        try:
            with save(["seedream5-pro", "gpt25"]) as response:
                self.assertEqual(json.load(response)["visible_models"], ["seedream5-pro", "gpt25"])
            with urllib.request.urlopen(url + "/api/state") as response:
                state = json.load(response)
            self.assertEqual(state["visible_models"], ["seedream5-pro", "gpt25"])
            self.assertIn("qwen3", state["models"])
            self.assertIn("kling3", state["models"])
            self.assertIn("vidu-q4", state["models"])
            req = urllib.request.Request(url + "/api/estimate", data=json.dumps({
                "model": "gpt25", "aspect": "1:1", "resolution": "1k", "format": "png",
                "options": {"variant": "Flare", "quality": "medium"}, "reference_count": 1, "count": 2}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as response:
                self.assertEqual(json.load(response)["total_after_discount_usd"], 0.09)
            self.assertEqual(MOCK["submits"], [])
            with self.assertRaises(urllib.error.HTTPError) as error:
                save([])
            self.assertEqual(error.exception.code, 400)
        finally:
            self.s.save_config(original)
            srv.shutdown()
            srv.server_close()


class BalanceTests(Base):
    def test_balance_endpoint_uses_selected_models_provider_and_key(self):
        import urllib.error
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}/api/balance"
        try:
            with urllib.request.urlopen(url + "?model=gpt2") as response:
                self.assertEqual(json.load(response), {"provider": "WaveSpeed", "balance_usd": 50.25})
            self.assertEqual(MOCK["balance_auth"], "Bearer test-key")
            self.assertEqual(MOCK["submits"], [])
            MOCK["balance_auth"] = None
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url + "?model=unknown")
            self.assertEqual(error.exception.code, 400)
            self.assertIsNone(MOCK["balance_auth"])
            MOCK["balance_status"] = 401
            MOCK["balance_payload"] = {"code": 401, "message": "invalid key"}
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url + "?model=gpt2")
            self.assertIn("invalid key", error.exception.read().decode())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_balance_rejects_missing_or_invalid_amount(self):
        for amount in (None, "50.25", float("nan")):
            MOCK["balance_payload"] = {"code": 200, "data": {"balance": amount}}
            with self.assertRaisesRegex(self.s.WSError, "no usable amount"):
                self.s.account_balance_for_model("gpt2")


class CreditBalanceTests(Base):
    def setUp(self):
        super().setUp()
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        self.s.save_config({"download_dir": str(self.tmp / "dl")})
        hosts = patch.object(self.s.PROVIDERS["bfl"], "API_HOSTS", ("127.0.0.1",))  # the mock stands in for api.bfl.ai
        hosts.start()
        self.addCleanup(hosts.stop)

    def tearDown(self):
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        self.s.save_config({"download_dir": str(self.tmp / "dl")})

    def add_bfl(self):
        self.s.add_api_connection("Black Forest Labs", f"http://127.0.0.1:{Base.srv.server_port}", "bfl-key")

    def test_no_saved_entry_means_no_credit_balance(self):
        self.assertEqual(self.s.credit_balances(), [])
        self.assertIsNone(MOCK["credits_key"])

    def test_credit_balance_uses_saved_key_and_default_rate(self):
        self.add_bfl()
        self.assertEqual(self.s.credit_balances(), [{"provider": "Black Forest Labs", "credits": 250.0,
                                                     "usd_per_credit": 0.01, "balance_usd": 2.5}])
        self.assertEqual(MOCK["credits_key"], "bfl-key")
        self.assertEqual(MOCK["submits"], [])

    def test_rate_from_options_and_validation(self):
        import urllib.error
        import urllib.request
        self.add_bfl()
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"

        def save(rate):
            body = json.dumps({"advanced": {"providers": {"bfl": {"usd_per_credit": rate}}}}).encode()
            return urllib.request.urlopen(urllib.request.Request(url + "/api/options", data=body,
                                                                 headers={"Content-Type": "application/json"}))
        try:
            with save(0.02) as response:
                self.assertEqual(json.load(response)["advanced"]["providers"]["bfl"]["values"]["usd_per_credit"], 0.02)
            with urllib.request.urlopen(url + "/api/balance/credits") as response:
                self.assertEqual(json.load(response)[0]["balance_usd"], 5.0)
            for bad in (-1, "0.01", None):
                with self.assertRaises(urllib.error.HTTPError):
                    save(bad)
            self.assertEqual(self.s.load_config()["provider_options"]["bfl"]["usd_per_credit"], 0.02)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_failed_or_invalid_credit_balance_is_reported(self):
        self.add_bfl()
        MOCK.update(credits_status=403, credits_payload={"detail": "Not authenticated"})
        self.assertEqual(self.s.credit_balances(), [{"provider": "Black Forest Labs",
                                                     "error": "Balance check failed: Not authenticated"}])
        for amount in (None, "250", float("nan")):
            MOCK.update(credits_status=200, credits_payload={"credits": amount})
            self.assertIn("no usable amount", self.s.credit_balances()[0]["error"])


class BflConnection(Base):
    """A saved Black Forest Labs connection pointing at the mock."""

    def setUp(self):
        super().setUp()
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        hosts = patch.object(self.s.PROVIDERS["bfl"], "API_HOSTS", ("127.0.0.1",))
        hosts.start()
        self.addCleanup(hosts.stop)
        self.s.add_api_connection("Black Forest Labs", f"http://127.0.0.1:{Base.srv.server_port}", "bfl-key")

    def tearDown(self):
        self.s.API_CONNECTIONS.unlink(missing_ok=True)

    def run_batch(self, **kw):
        p = dict(model="bfl-flux2-pro", prompt="a heron", aspect="1:1", resolution="1MP", format="png",
                 options={}, count=1, refs=[])
        p.update(kw)
        b = self.s.start_batch(p)
        self.assertTrue(wait(lambda: all(self.s.JOBS[j]["status"] in ("done", "failed") for j in b["jobs"])))
        return b


class BflGenerationTests(BflConnection):
    """FLUX models from the Black Forest Labs catalog go to BFL with its own key; nothing reaches WaveSpeed."""

    def test_catalog_merges_both_providers(self):
        self.assertEqual(self.s.MODELS["bfl-flux2-pro"]["provider"], "bfl")
        self.assertEqual(self.s.MODELS["gpt2"]["provider"], "wavespeed")
        self.assertNotIn("bfl-flux2-pro", self.s.DEFAULT_VISIBLE_MODELS)  # new models start unchecked
        self.assertNotIn("bfl-flux31", self.s.DEFAULT_VISIBLE_MODELS)  # opt-in: enabled under Options → Models

    def test_generation_goes_to_bfl_with_its_key(self):
        b = self.run_batch(seed="7")
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        path, payload = MOCK["submits"][0]
        self.assertEqual(path, "/v1/flux-2-pro")
        self.assertEqual(MOCK["bfl_key"], "bfl-key")
        self.assertEqual((payload["width"], payload["height"], payload["seed"]), (992, 992, 7))
        self.assertEqual(payload["safety_tolerance"], 5)   # no options given: the least strict FLUX.2 level
        self.assertTrue(job["files"][0].endswith(".jpeg"))
        self.assertIsNone(self.s.cached_url("file:" + job["files"][0]))  # 10-minute delivery URLs are not reused

    def test_safety_tolerance_defaults_to_each_models_least_strict_level(self):
        expected = {"bfl-flux31": 4, "bfl-flux3": 4, "bfl-flux3-klein": 4, "bfl-flux3-video": 4,
                    "bfl-flux31-video": 4, "bfl-flux2-max": 5, "bfl-flux2-pro": 5,
                    "bfl-flux2-flex": 5, "bfl-flux2-klein": 5, "bfl-kontext-max": 6, "bfl-kontext-pro": 6,
                    "bfl-flux11-ultra": 6, "bfl-flux11-pro": 6}
        found = {k: o for k, m in self.s.MODELS.items() if m["provider"] == "bfl"
                 for o in m["options"] if o["key"] == "safety_tolerance"}
        self.assertEqual({k: (o["default"], o["maximum"]) for k, o in found.items()}, {k: (v, v) for k, v in expected.items()})

    def test_chosen_safety_tolerance_is_sent(self):
        b = self.run_batch(options={"safety_tolerance": 1})
        self.assertEqual(self.s.JOBS[b["jobs"][0]]["status"], "done")
        self.assertEqual(MOCK["submits"][0][1]["safety_tolerance"], 1)

    def test_flux31_sends_mode_tier_and_least_strict_safety(self):
        b = self.run_batch(model="bfl-flux31", resolution="2MP", aspect="3:2", format="png",
                           options={"variant": "fast", "grounding": "auto"})
        self.assertEqual(self.s.JOBS[b["jobs"][0]]["status"], "done", self.s.JOBS[b["jobs"][0]]["error"])
        path, payload = MOCK["submits"][0]
        self.assertEqual(path, "/v1/flux-3.1-image")
        self.assertEqual((payload["mode"], payload["resolution"], payload["aspect_ratio"], payload["output_format"]),
                         ("fast", "2MP", "3:2", "png"))
        self.assertEqual(payload["safety_tolerance"], 4)
        self.assertEqual(payload["grounding"], "auto")
        self.assertNotIn("seed", payload)
        self.assertNotIn("width", payload)

    def test_flux31_defaults_to_quality_png_and_references_are_free(self):
        b = self.run_batch(model="bfl-flux31", refs=[{"slot": 0, "url": "https://example.com/a.png"}])
        self.assertEqual(self.s.JOBS[b["jobs"][0]]["status"], "done", self.s.JOBS[b["jobs"][0]]["error"])
        path, payload = MOCK["submits"][0]
        self.assertEqual(path, "/v1/flux-3.1-image")
        self.assertEqual((payload["mode"], payload["resolution"], payload["output_format"]), ("quality", "1MP", "png"))
        self.assertEqual(payload["images"], ["https://example.com/a.png"])
        self.assertEqual(payload["safety_tolerance"], 4)
        self.assertNotIn("grounding", payload)  # off is the API default: not sent unless chosen
        self.assertEqual(self.s.estimate_cost("bfl-flux31", "16MP", {}, 10, 1)["total_list_usd"], 0.28)

    def test_local_reference_is_sent_as_data_and_not_saved_in_history(self):
        data = "data:image/png;base64," + base64.b64encode(PNG).decode()
        b = self.run_batch(refs=[{"slot": 0, "data": data}])
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        self.assertEqual(MOCK["uploads"], 0)
        self.assertEqual(MOCK["submits"][0][1]["input_image"], base64.b64encode(PNG).decode())
        entry = json.loads(self.s.HISTORY.read_text().splitlines()[-1])
        self.assertNotIn("input_image", entry["params"])
        self.assertTrue(Path(entry["draft"]["refs"][0]).is_file())  # Reopen settings finds the pasted image

    def test_moderated_request_fails_without_resume(self):
        MOCK["prediction_status"] = "failed"
        job = self.s.JOBS[self.run_batch()["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertIn("Content Moderated", job["error"])
        self.assertFalse(job.get("resumable"))

    def test_polling_url_off_bfl_is_refused(self):
        MOCK["bfl_poll_base"] = "http://evil.example.com"
        try:
            job = self.s.JOBS[self.run_batch()["jobs"][0]]
        finally:
            MOCK.pop("bfl_poll_base")
        self.assertEqual(job["status"], "failed")
        self.assertIn("outside bfl.ai", job["error"])

    def test_missing_key_is_reported_before_submitting(self):
        self.s.API_CONNECTIONS.unlink()
        with self.assertRaisesRegex(RuntimeError, "No API key for Black Forest Labs"):
            self.run_batch()
        self.assertEqual(MOCK["submits"], [])

    def test_prices_follow_bfl_list(self):
        cost = lambda model, res, refs=0, **o: self.s.estimate_cost(model, res, o, refs, 1)["total_list_usd"]
        self.assertEqual(cost("bfl-flux2-pro", "1MP"), 0.03)
        self.assertEqual(cost("bfl-flux2-pro", "4MP", 2), 0.03 + 3 * 0.015 + 2 * 0.015)
        self.assertEqual(cost("bfl-flux2-klein", "1MP", variant="4B"), 0.014)
        self.assertEqual(cost("bfl-flux3", "4k"), 0.607)
        self.assertEqual(cost("bfl-flux31", "1MP"), 0.03)
        self.assertEqual(cost("bfl-flux31", "16MP", 10), 0.28)  # references are free
        self.assertEqual(cost("bfl-flux31", "4MP", variant="fast"), 0.04)
        self.assertEqual(cost("bfl-flux31", "16MP", variant="fast"), 0.11)
        self.assertEqual(cost("bfl-kontext-pro", None, 1), 0.04)
        self.assertEqual(MOCK["quotes"], [])  # no WaveSpeed quote

    def test_balance_row_follows_the_models_provider(self):
        self.assertEqual(self.s.account_balance_for_model("bfl-flux2-pro"),
                         {"provider": "Black Forest Labs", "credits": 250.0, "usd_per_credit": 0.01, "balance_usd": 2.5})

    def test_money_bag_marks_the_cheaper_provider_in_a_shared_family(self):
        self.assertEqual(sorted(self.s.money_bag_models(discounts={})),
                         ["bfl-flux3-klein", "fal-hunyuan3d-36", "flux2-klein", "seedance26", "seedream5-pro"])
        # A WaveSpeed discount can make its copy the cheaper one.
        self.assertIn("flux3-klein", self.s.money_bag_models(discounts={"flux3-klein": 20}))
        models = {k: self.s.MODELS[k] for k in ("flux2-klein", "bfl-flux2-klein")}
        tied = {"flux2-klein": 100 * (1 - 0.015 / 0.01)}  # WaveSpeed raised to BFL's price: a tie earns no bag
        self.assertEqual(self.s.money_bag_models(models, tied), [])

    def test_cheaper_versions_name_the_cheaper_provider_for_each_pricier_model(self):
        self.assertEqual(self.s.cheaper_versions(discounts={}), {
            "flux3-klein": {"model": "bfl-flux3-klein", "price": 0.009, "current_price": 0.01},
            "bfl-flux2-klein": {"model": "flux2-klein", "price": 0.01, "current_price": 0.015},
            "fal-seedream5-pro-us": {"model": "seedream5-pro", "price": 0.045, "current_price": 0.0675},
            "fal-seedream5-pro-us-edit": {"model": "seedream5-pro", "price": 0.045, "current_price": 0.0675},
            "wavespeed-ai-hunyuan-3d-v3.6-image-to-3d": {"model": "fal-hunyuan3d-36", "price": 1.4, "current_price": 2.1},
            # Seedance 2.6 at 720p for 5 s: WaveSpeed's $1.90 against fal's 108,000 tokens at $0.0226 per 1,000.
            "fal-seedance26": {"model": "seedance26", "price": 1.9, "current_price": 2.4408}})
        # A WaveSpeed discount turns the comparison around.
        flipped = self.s.cheaper_versions(discounts={"flux3-klein": 20})
        self.assertEqual(flipped["bfl-flux3-klein"], {"model": "flux3-klein", "price": 0.008, "current_price": 0.009})
        self.assertNotIn("flux3-klein", flipped)
        # A tie offers no switch.
        models = {k: self.s.MODELS[k] for k in ("flux2-klein", "bfl-flux2-klein")}
        self.assertEqual(self.s.cheaper_versions(models, {"flux2-klein": 100 * (1 - 0.015 / 0.01)}), {})


class BflVideoTests(BflConnection):
    """FLUX 3 Video: Frames mode is text or image to video, Extend continues a source video."""

    def setUp(self):
        super().setUp()
        MOCK["bfl_out_ext"] = ".mp4"

    def run_video(self, **kw):
        return self.run_batch(**{**dict(model="bfl-flux3-video", aspect="16:9", resolution="hd", format=None,
                                         duration=5, ref_mode="frames"), **kw})

    def test_text_to_video(self):
        b = self.run_video(resolution="fhd", duration=6.2, options={"generate_audio": False, "safety_tolerance": 3})
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        path, payload = MOCK["submits"][0]
        self.assertEqual(path, "/v1/flux-3-video")
        self.assertEqual(payload, {"mode": "t2v", "prompt": "a heron", "resolution": "fhd", "duration": 7,
                                   "aspect_ratio": "16:9", "generate_audio": False, "safety_tolerance": 3})
        self.assertTrue(job["files"][0].endswith(".mp4"))

    def test_aspects_pair_landscape_and_portrait_and_export_names_the_size(self):
        m = self.s.MODELS["bfl-flux3-video"]
        self.assertEqual(m["aspects"], ["auto", "16:9", "9:16", "4:3", "3:4", "1:1", "21:9", "9:21", "2:1"])
        self.assertEqual(set(m["resolution_sizes"]), set(m["aspects"]) - {"auto"})
        b = self.run_video(aspect="9:16", resolution="qhd")
        self.assertIn("Resolution: 1440×2560\n", self.s.batch_info_text(b))
        self.assertEqual(MOCK["submits"][0][1]["resolution"], "qhd")

    def test_images_become_keyframes_and_stay_out_of_history(self):
        data = "data:image/png;base64," + base64.b64encode(PNG).decode()
        b = self.run_video(aspect="auto", refs=[{"slot": 0, "data": data}, {"slot": 1, "url": "https://example.com/end.png"}])
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        payload = MOCK["submits"][0][1]
        self.assertEqual((payload["mode"], payload["keyframes"]), ("i2v", [base64.b64encode(PNG).decode(), "https://example.com/end.png"]))
        self.assertNotIn("aspect_ratio", payload)
        self.assertNotIn("keyframes", json.loads(self.s.HISTORY.read_text().splitlines()[-1])["params"])

    def test_extend_sends_a_local_result_video_as_data(self):
        source = self.s.JOBS[self.run_video()["jobs"][0]]["files"][0]
        b = self.run_video(ref_mode="extend", aspect="auto", duration=20, api_inputs={"video": source})
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        payload = MOCK["submits"][1][1]
        self.assertEqual((payload["mode"], payload["duration"]), ("v2v", 15))  # BFL continues at most 15 s
        self.assertEqual(payload["start_video"], base64.b64encode(Path(source).read_bytes()).decode())
        self.assertNotIn("start_video", json.loads(self.s.HISTORY.read_text().splitlines()[-1])["params"])
        self.assertEqual(self.s.draft_of(self.s.BATCHES[b["id"]])["api_inputs"], {"video": source})  # Reopen keeps the path

    def test_extend_without_a_source_video_fails_before_submitting(self):
        job = self.s.JOBS[self.run_video(ref_mode="extend", aspect="auto")["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertIn("needs a source video", job["error"])
        self.assertEqual(MOCK["submits"], [])

    def test_extend_refuses_files_mondocraft_did_not_make(self):
        job = self.s.JOBS[self.run_video(ref_mode="extend", aspect="auto", api_inputs={"video": "/etc/passwd"})["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertIn("no longer available", job["error"])
        self.assertEqual(MOCK["submits"], [])

    def test_prices_are_per_second_by_mode_and_resolution(self):
        cost = lambda res, secs, refs=0, mode="frames", count=1: self.s.estimate_cost(
            "bfl-flux3-video", res, {}, refs, count, secs, aspect="auto" if refs or mode == "extend" else "16:9", ref_mode=mode)
        self.assertEqual(cost("hd", 5)["total_list_usd"], 0.75)
        self.assertEqual(cost("uhd", 10, refs=3, count=2)["total_list_usd"], 8.2)    # image to video costs as text to video
        quote = cost("fhd", 20, mode="extend")                                       # video to video, at most 15 s
        self.assertEqual((quote["seconds"], quote["per_second_usd"], quote["total_list_usd"]), (15, 0.27, 4.05))
        self.assertEqual(quote["note"], "Black Forest Labs list price per second of video.")
        with self.assertRaisesRegex(ValueError, "at most 0 reference images"):
            cost("hd", 5, refs=1, mode="extend")
        self.assertEqual(MOCK["quotes"], [])


class BflFlux31VideoTests(BflConnection):
    """FLUX 3.1 Video: Frames animates one start frame; References takes images, a clip to edit and an audio track."""

    def setUp(self):
        super().setUp()
        MOCK["bfl_out_ext"] = ".mp4"

    def run_video(self, **kw):
        return self.run_batch(**{**dict(model="bfl-flux31-video", prompt="a heron", aspect="16:9", resolution="hd",
                                        format=None, duration=6, ref_mode="refs"), **kw})

    def test_text_to_video_sends_quality_or_fast_mode_and_least_strict_safety(self):
        b = self.run_video(duration=8.2, options={"variant": "fast", "safety_tolerance": 2})
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        path, payload = MOCK["submits"][0]
        self.assertEqual(path, "/v1/flux-3.1-video")
        self.assertEqual(payload, {"prompt": "a heron", "mode": "fast", "resolution": "hd", "duration": 9,
                                   "aspect_ratio": "16:9", "safety_tolerance": 2})
        self.assertTrue(job["files"][0].endswith(".mp4"))

    def test_auto_aspect_sends_no_aspect_ratio(self):
        b = self.run_video(aspect="auto")
        self.assertEqual(self.s.JOBS[b["jobs"][0]]["status"], "done", self.s.JOBS[b["jobs"][0]]["error"])
        self.assertNotIn("aspect_ratio", MOCK["submits"][0][1])

    def test_frames_mode_animates_one_start_frame(self):
        data = "data:image/png;base64," + base64.b64encode(PNG).decode()
        b = self.run_video(ref_mode="frames", aspect="auto", refs=[{"slot": 0, "data": data}])
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        payload = MOCK["submits"][0][1]
        self.assertEqual(payload["start_frame"], base64.b64encode(PNG).decode())
        self.assertNotIn("references", payload)
        self.assertNotIn("start_frame", json.loads(self.s.HISTORY.read_text().splitlines()[-1])["params"])

    def test_frames_mode_takes_only_one_image(self):
        with self.assertRaisesRegex(ValueError, "at most 1 images in frames mode"):
            self.run_video(ref_mode="frames", refs=[{"slot": 0, "url": "https://example.com/a.png"},
                                                    {"slot": 1, "url": "https://example.com/b.png"}])

    def test_references_mode_sends_images_a_clip_and_an_audio_track(self):
        b = self.run_video(prompt="the fox from @image 2 walks",
                           refs=[{"slot": 0, "url": "https://example.com/a.png"},
                                 {"slot": 1, "url": "https://example.com/b.png"}],
                           api_inputs={"video": "https://example.com/clip.mp4", "audio": "https://example.com/song.mp3"})
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        payload = MOCK["submits"][0][1]
        self.assertEqual(payload["references"], [
            {"type": "image", "url": "https://example.com/a.png"},
            {"type": "image", "url": "https://example.com/b.png"},
            {"type": "video", "url": "https://example.com/clip.mp4"},
            {"type": "audio", "url": "https://example.com/song.mp3"}])
        self.assertEqual(payload["prompt"], "the fox from image 2 walks")  # BFL numbers each type on its own
        self.assertNotIn("references", json.loads(self.s.HISTORY.read_text().splitlines()[-1])["params"])

    def test_references_mode_edits_a_local_result_video_as_data(self):
        source = self.s.JOBS[self.run_video()["jobs"][0]]["files"][0]
        b = self.run_video(aspect="auto", api_inputs={"video": source})
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "done", job["error"])
        payload = MOCK["submits"][1][1]
        self.assertEqual(payload["references"], [{"type": "video",
                                                  "url": base64.b64encode(Path(source).read_bytes()).decode()}])
        self.assertEqual(self.s.draft_of(self.s.BATCHES[b["id"]])["api_inputs"], {"video": source})  # Reopen keeps the path

    def test_references_mode_takes_at_most_eight_images(self):
        with self.assertRaisesRegex(ValueError, "at most 8 images in references mode"):
            self.run_video(refs=[{"slot": i, "url": f"https://example.com/{i}.png"} for i in range(9)])

    def test_frames_mode_refuses_a_source_video(self):
        job = self.s.JOBS[self.run_video(ref_mode="frames", aspect="auto",
                                         api_inputs={"video": "https://example.com/clip.mp4"})["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertIn("does not accept video in this mode", job["error"])
        self.assertEqual(MOCK["submits"], [])

    def test_aspects_pair_landscape_and_portrait_and_export_names_the_size(self):
        m = self.s.MODELS["bfl-flux31-video"]
        self.assertEqual(m["aspects"], ["auto", "16:9", "9:16", "4:3", "3:4", "1:1", "21:9", "9:21", "2:1"])
        self.assertEqual(set(m["resolution_sizes"]), set(m["aspects"]) - {"auto"})
        b = self.run_video(aspect="9:16", resolution="qhd")
        self.assertIn("Resolution: 1440×2560\n", self.s.batch_info_text(b))
        self.assertEqual(MOCK["submits"][0][1]["resolution"], "qhd")

    def test_model_is_opt_in_and_carries_its_release_date(self):
        self.assertNotIn("bfl-flux31-video", self.s.DEFAULT_VISIBLE_MODELS)  # opt-in: enabled under Options → Models
        self.assertEqual(self.s.MODELS["bfl-flux31-video"]["released"], "2026-12-09")

    def test_prices_are_per_second_by_quality_mode_workflow_and_resolution(self):
        cost = lambda res, secs, refs=0, mode="refs", variant="quality", count=1, **media: self.s.estimate_cost(
            "bfl-flux31-video", res, {"variant": variant}, refs, count, secs, aspect="auto", ref_mode=mode,
            api_inputs=media or None)["total_list_usd"]
        self.assertEqual(cost("hd", 5), 0.60)                       # quality text to video
        self.assertEqual(cost("hd", 5, refs=1), 0.65)               # any reference bills higher
        self.assertEqual(cost("hd", 5, video="https://example.com/a.mp4"), 0.65)   # editing a clip
        self.assertEqual(cost("hd", 5, audio="https://example.com/a.mp3"), 0.65)   # an audio reference
        self.assertEqual(cost("hd", 5, mode="frames", refs=1), 0.60)               # a start frame costs as text
        self.assertEqual(cost("uhd", 10, variant="fast"), 3.90)
        self.assertEqual(cost("uhd", 10, refs=2, variant="fast"), 4.20)
        self.assertEqual(cost("fhd", 6, refs=3, count=2), 2.76)
        quote = self.s.estimate_cost("bfl-flux31-video", "fhd", {}, 0, 1, 20, aspect="auto", ref_mode="refs")
        self.assertEqual((quote["seconds"], quote["per_second_usd"], quote["total_list_usd"]), (20, 0.22, 4.40))
        self.assertEqual(quote["note"], "Black Forest Labs list price per second of video.")
        self.assertEqual(MOCK["quotes"], [])


class FolderDialogTests(Base):
    """Browse opens the system's folder dialog; these tests mock it, so no dialog appears."""

    def test_starts_on_the_download_folder_else_the_program_folder(self):
        here = self.tmp / "picked"
        here.mkdir(exist_ok=True)
        self.assertEqual(self.s.folder_dialog_start(str(here)), here)
        self.assertEqual(self.s.folder_dialog_start(str(self.tmp / "unplugged" / "drive")), self.s.APP)
        self.assertEqual(self.s.folder_dialog_start("relative/folder"), self.s.APP)
        self.s.save_config({"download_dir": str(self.tmp / "never-made")})
        self.assertEqual(self.s.folder_dialog_start(""), self.s.APP)  # fresh install: no downloads folder yet

    def test_each_system_gets_its_own_dialog(self):
        cmd = self.s.folder_dialog_command("C:\\it's", "Pick", "wsl")
        self.assertEqual(cmd[0], "powershell.exe")
        script = base64.b64decode(cmd[-1]).decode("utf-16-le")
        self.assertIn("Pick($owner.Handle, 'C:\\it''s', 'Pick')", script)
        self.assertEqual(self.s.folder_dialog_command(Path("/Users/a"), "Pick", "mac")[0], "osascript")
        self.assertEqual(self.s.folder_dialog_command(Path("/home/a"), "Pick", "linux", has=lambda n: n == "zenity")[-1], "/home/a/")
        self.assertEqual(self.s.folder_dialog_command(Path("/home/a"), "Pick", "linux", has=lambda n: n == "kdialog")[0], "kdialog")
        self.assertIsNone(self.s.folder_dialog_command(Path("/home/a"), "Pick", "linux", has=lambda n: False))

    def test_choose_folder_returns_the_pick_or_none_on_cancel(self):
        import subprocess
        done = lambda out, code=0: subprocess.CompletedProcess([], code, out, "")
        with patch.object(self.s, "_is_wsl", return_value=False), patch.object(sys, "platform", "linux"), \
                patch("shutil.which", return_value="/usr/bin/zenity"):
            with patch("subprocess.run", return_value=done("/home/a/pics/\n")) as run:
                self.assertEqual(self.s.choose_folder(str(self.tmp)), "/home/a/pics")
                self.assertEqual(run.call_args.args[0][0], "zenity")
            with patch("subprocess.run", return_value=done("", 1)):
                self.assertIsNone(self.s.choose_folder(str(self.tmp)))
        with patch.object(self.s, "_is_wsl", return_value=True), patch.object(sys, "platform", "linux"), \
                patch("subprocess.run", side_effect=[done("\\\\wsl.localhost\\Ubuntu\\tmp\n"), done("", 1)]):
            with self.assertRaises(ValueError):  # PowerShell failed: an error, not a silent cancel
                self.s.choose_folder(str(self.tmp))


class ReleaseDateTests(Base):
    def test_models_carry_a_valid_release_date(self):
        import datetime
        undated = {k for k, m in self.s.MODELS.items() if not m.get("released")}
        self.assertEqual(undated, {"p-h3", "seedance25-turbo", "seedance20-turbo",
                                   "wan3-prime", "happywan", "happywan-prime", "happywan-prime-spicy", "happywan-spicy",
                                   "kling4-flash", "meshy-relief",
                                   "bytedance-seed3d-3.0-image-to-3d"})
        for k, m in self.s.MODELS.items():
            if m.get("released"):
                # PixVerse names December 15, 2026 as its launch. The catalog carries that day even when
                # this check runs the day before.
                limit = datetime.date.today()
                if k in ("pixverse-v7", "fal-pixverse-v7"):
                    limit = max(limit, datetime.date(2026, 12, 15))
                self.assertLessEqual(datetime.date.fromisoformat(m["released"]), limit, k)


class AdvancedOptionsTests(Base):
    def test_advanced_options_defaults_save_and_validate(self):
        import urllib.error
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"

        def save(value):
            request = urllib.request.Request(url + "/api/options", data=json.dumps({"advanced": value}).encode(),
                                             headers={"Content-Type": "application/json"})
            return urllib.request.urlopen(request)

        try:
            with urllib.request.urlopen(url + "/api/state") as response:
                default = json.load(response)["advanced"]
            self.assertEqual(default["listen_port"], 8765)
            self.assertTrue(default["providers"]["wavespeed"]["values"]["startup_check_enabled"])
            changed = dict(listen_port=9012, providers={"wavespeed": dict(
                           startup_check_enabled=False, base_url="https://api.example.com/api/v3/",
                           site_url="https://example.com/models/")})
            with save(changed) as response:
                saved = json.load(response)["advanced"]
            self.assertEqual(saved["listen_port"], 9012)
            self.assertFalse(saved["providers"]["wavespeed"]["values"]["startup_check_enabled"])
            self.assertEqual(saved["providers"]["wavespeed"]["values"]["base_url"], "https://api.example.com/api/v3")
            self.assertEqual(self.s.load_config()["provider_options"]["wavespeed"]["site_url"], "https://example.com/models")
            for api_url in ApiUrlValidationTests.VALID + ["http://remote.example.com/v1", "http://[::1]:9000"]:
                with save({"providers": {"wavespeed": {"base_url": api_url + "/"}}}) as response:
                    self.assertEqual(json.load(response)["advanced"]["providers"]["wavespeed"]["values"]["base_url"], api_url)
            # Human-page addresses retain their general URL policy.
            with save({"providers": {"wavespeed": {"site_url": "http://169.254.1.1/models"}}}) as response:
                self.assertEqual(json.load(response)["advanced"]["providers"]["wavespeed"]["values"]["site_url"], "http://169.254.1.1/models")
            with self.assertRaises(urllib.error.HTTPError):
                save({"listen_port": 70000})
            with self.assertRaises(urllib.error.HTTPError):
                save({"providers": {"wavespeed": {"base_url": "not a URL"}}})
            self.assertEqual(self.s.load_config()["listen_port"], 9012)
        finally:
            self.s.save_config({"download_dir": str(self.tmp / "dl")})
            srv.shutdown()
            srv.server_close()


class GenerationLimitTests(Base):
    def setUp(self):
        super().setUp()
        self.original_config = self.s.load_config()
        self.s.save_config({"download_dir": str(self.tmp / "dl")})

    def tearDown(self):
        self.s.save_config(self.original_config)

    def test_picker_limit_defaults_to_eight_and_batches_can_exceed_it(self):
        self.assertEqual(self.s.max_generations(), 8)
        self.assertEqual(self.s.model_max_generations(self.s.MODELS["seedream45-seq"]), 15)
        self.s.save_config({"download_dir": str(self.tmp / "dl"), "max_generations": 2})
        self.assertEqual(self.s.model_max_generations(self.s.MODELS["gpt2"]), 2)
        self.assertEqual(self.s.estimate_cost("gpt2", "1k", {"quality": "low"}, 0, 10)["count"], 10)
        b = self.gen(count=10)
        self.assertEqual(len(b["jobs"]), 10)
        self.assertEqual(len(MOCK["submits"]), 10)
        self.assertEqual(self.s.public_batch(b)["accepted_generations"], 10)

    def test_mcp_reports_accepted_count_above_picker_limit(self):
        self.s.save_config({"download_dir": str(self.tmp / "dl"), "max_generations": 2})
        import mcp_server
        listed = mcp_server.call_tool("mondocraft_list_models", {})
        self.assertEqual(listed["gpt2"]["max_count"], 2)
        self.assertEqual(listed["fal-kling45"]["kind"], "video")
        self.assertEqual(listed["fal-kling45"]["aspects_with_refs"], [])
        self.assertEqual(listed["ace-music-flash"]["kind"], "audio")
        self.assertEqual(listed["ace-music-flash"]["duration_range"], [10, 600])
        self.assertEqual(listed["ace-music-flash"]["default_duration"], 120)
        self.assertEqual(listed["pixverse-v7"]["kind"], "video")
        self.assertTrue(listed["pixverse-v7"]["aspects_with_refs"])
        b = self.gen(count=3)
        self.assertEqual(mcp_server.call_tool("mondocraft_get_batch", {"batch_id": b["id"]})["accepted_generations"], 3)
        with self.assertRaisesRegex(ValueError, "whole number"):
            mcp_server.call_tool("mondocraft_estimate_cost", {"model": "gpt2", "count": 2.5})

    def test_sequential_model_keeps_its_own_limit(self):
        self.s.save_config({"download_dir": str(self.tmp / "dl"), "max_generations": 2})
        self.assertEqual(self.s.model_max_generations(self.s.MODELS["seedream45-seq"]), 15)
        with self.assertRaisesRegex(ValueError, "at most 15 images"):
            self.s.start_batch(dict(model="seedream45-seq", prompt="cats", count=16, refs=[]))

    def test_options_api_saves_and_validates_limit(self):
        import urllib.error
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        def post(value):
            req = urllib.request.Request(url + "/api/options", data=json.dumps({"max_generations": value}).encode(),
                                         headers={"Content-Type": "application/json"})
            return urllib.request.urlopen(req)
        try:
            with post(12) as r:
                self.assertEqual(json.load(r)["max_generations"], 12)
            with urllib.request.urlopen(url + "/api/state") as r:
                self.assertEqual(json.load(r)["max_generations"], 12)
            with self.assertRaises(urllib.error.HTTPError) as err:
                post(0)
            self.assertEqual(err.exception.code, 400)
            self.assertEqual(self.s.max_generations(), 12)
        finally:
            srv.shutdown()
            srv.server_close()


class CurrencyTests(Base):
    def test_currency_choice_and_rates(self):
        import urllib.error
        import urllib.request
        s = self.s
        s.RATES_URL = f"http://127.0.0.1:{Base.srv.server_port}/rates?base=USD"
        with s._lock:
            cfg = s.load_config()
            cfg.pop("currency", None)
            cfg.pop("exchange_rates", None)
            s.save_config(cfg)
        self.assertEqual(s.currency_state()["choice"], "auto")  # default: the browser's region
        self.assertEqual(s.currency_state()["rates"], {"USD": 1.0})
        srv = s.local_server(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        def post(value):
            req = urllib.request.Request(url + "/api/options", data=json.dumps({"currency": value}).encode(),
                                         headers={"Content-Type": "application/json"})
            return urllib.request.urlopen(req)
        try:
            MOCK["rate_reads"] = 0
            with post("NZD") as r:  # no rates saved yet: read them now
                cur = json.load(r)["currency"]
            self.assertEqual(MOCK["rate_reads"], 1)
            self.assertEqual(cur["choice"], "NZD")
            self.assertEqual(cur["rates"], {"USD": 1.0, "GBP": 0.75, "NZD": 1.8, "AUD": 1.45})  # unlisted codes dropped
            self.assertEqual(cur["date"], "2026-11-06")
            self.assertIn({"code": "BRL", "name": "Brazilian real"}, cur["choices"])
            with post("auto") as r:
                self.assertEqual(json.load(r)["currency"]["choice"], "auto")
            self.assertEqual(MOCK["rate_reads"], 1)  # saved rates are reused
            s.refresh_rates()
            self.assertEqual(MOCK["rate_reads"], 1)  # still fresh
            with self.assertRaises(urllib.error.HTTPError) as err:
                post("XYZ")
            self.assertEqual(err.exception.code, 400)
            s.RATES_URL = f"http://127.0.0.1:{Base.srv.server_port}/missing-rates"
            s.refresh_rates(force=True)  # a failed read keeps the saved rates
            self.assertEqual(s.currency_state()["rates"]["NZD"], 1.8)
            with urllib.request.urlopen(url + "/api/state") as r:
                self.assertEqual(json.load(r)["currency"]["choice"], "auto")
        finally:
            srv.shutdown()
            srv.server_close()


class PromptEncryptionTests(Base):
    def setUp(self):
        super().setUp()
        for f in (self.s.PROMPTS, self.s.REMIX_REJECTIONS, self.s.HISTORY, self.s.PROMPT_KEY):
            f.unlink(missing_ok=True)
        self.addCleanup(self.turn_off)

    def turn_off(self):
        cfg = self.s.load_config()
        cfg.pop("encrypt_prompts", None)
        self.s.save_config(cfg)
        for f in (self.s.PROMPTS, self.s.REMIX_REJECTIONS, self.s.HISTORY, self.s.PROMPT_KEY):
            f.unlink(missing_ok=True)

    def test_off_by_default_and_files_stay_plain(self):
        self.assertEqual(self.s.prompt_encryption_state(), {"on": False, "error": None})
        self.s.save_prompt("a plain fox", "gpt2")
        self.assertIn(b"a plain fox", self.s.PROMPTS.read_bytes())
        self.assertFalse(self.s.PROMPT_KEY.exists())

    def test_turning_on_encrypts_existing_files_and_new_writes(self):
        s = self.s
        s.save_prompt("a secret heron", "gpt2", t2i=True)
        s.reject_remix("image", "a rejected secret draft")
        s.HISTORY.write_text(json.dumps({"job": "j-old", "prompt": "a secret history prompt"}) + "\n")
        self.assertEqual(s.set_prompt_encryption(True), {"on": True, "error": None})
        self.assertEqual(s.PROMPT_KEY.stat().st_mode & 0o777, 0o600)
        s._record_history({"job": "j-new", "prompt": "a newer secret", "model": "gpt2", "path": "/nowhere.png"})
        s.save_prompt("a second secret", "gpt2")
        for f in (s.PROMPTS, s.REMIX_REJECTIONS, s.HISTORY):
            self.assertNotIn(b"secret", f.read_bytes(), f.name)
        self.assertTrue(all(line.startswith(s.PROMPT_MAGIC) for line in s.HISTORY.read_bytes().splitlines()))
        self.assertEqual({p["text"] for p in s.list_prompts()}, {"a secret heron", "a second secret"})
        self.assertEqual(s._rejected_remixes("image"), ["a rejected secret draft"])
        self.assertEqual([json.loads(line)["job"] for line in s.read_history_lines()], ["j-old", "j-new"])

        self.assertEqual(s.set_prompt_encryption(False), {"on": False, "error": None})
        self.assertIn(b"a secret heron", s.PROMPTS.read_bytes())
        self.assertIn(b"a rejected secret draft", s.REMIX_REJECTIONS.read_bytes())
        self.assertIn(b"a newer secret", s.HISTORY.read_bytes())

    def test_missing_key_never_overwrites_or_rekeys(self):
        s = self.s
        s.save_prompt("a locked prompt", "gpt2")
        s.HISTORY.write_text(json.dumps({"job": "j1", "prompt": "locked"}) + "\n")
        s.set_prompt_encryption(True)
        s.PROMPT_KEY.unlink()
        before = s.PROMPTS.read_bytes(), s.HISTORY.read_bytes()
        self.assertIn("prompts.key is missing", s.prompt_encryption_state()["error"])
        with self.assertRaises(s.PromptFileError):
            s.save_prompt("another", "gpt2")
        with self.assertRaises(s.PromptFileError):
            s.set_prompt_encryption(False)
        s._record_history({"job": "j2", "prompt": "unsaved", "model": "gpt2", "path": "/nowhere.png"})
        self.assertEqual(s.read_history_lines(strict=False), [])
        self.assertEqual((s.PROMPTS.read_bytes(), s.HISTORY.read_bytes()), before)
        self.assertFalse(s.PROMPT_KEY.exists())

    def test_options_endpoint_switches_encryption(self):
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        try:
            with urllib.request.urlopen(url + "/api/state") as response:
                self.assertEqual(json.load(response)["prompt_encryption"], {"on": False, "error": None})
            req = urllib.request.Request(url + "/api/options", data=json.dumps({"encrypt_prompts": True}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as response:
                self.assertEqual(json.load(response)["prompt_encryption"], {"on": True, "error": None})
            self.assertTrue(self.s.prompts_encrypted())
            for _ in range(2):  # Options → Add to saved prompts; the second add merges with the first
                req = urllib.request.Request(url + "/api/prompts/add", headers={"Content-Type": "application/json"},
                                             data=json.dumps({"text": "a pasted lighthouse", "kind": "image", "model": ""}).encode())
                with urllib.request.urlopen(req) as response:
                    self.assertEqual([(p["text"], p["kind"]) for p in json.load(response)], [("a pasted lighthouse", "image")])
            self.assertTrue(self.s.PROMPTS.read_bytes().startswith(self.s.PROMPT_MAGIC))
            self.assertNotIn(b"lighthouse", self.s.PROMPTS.read_bytes())
        finally:
            srv.shutdown()
            srv.server_close()


class ApiUrlValidationTests(Base):
    INVALID = [
        "", "not a URL", "https:///path", "https://:443/path", "https://example.com:bad",
        "https://example.com:65536", "https://example.com:", "https://[::1",
        "https://[::1]ignored.example", "https://[::1]:", "https://[::1]extra:443",
        "https://user@example.com", "https://@example.com", "https://example.com?q=1",
        "https://example.com?", "https://example.com#", "https://example.com/a b",
        "https://exam\tple.com", "https://example.com/\x00", "https://example.com/\x7f", "https://example.com/\x80",
        "https://example.com\\@169.254.169.254", "https://%31%36%39.254.169.254",
        "https://169.254.169.254", "https://169.254.0.1", "https://169.254.255.255",
        "https://[fe80::1]", "https://[febf::1]", "https://[fe80::1%25eth0]",
        "https://[::ffff:169.254.169.254]", "https://[::ffff:a9fe:a9fe]",
        "https://2852039166", "https://0xa9fea9fe", "https://0251.0376.0251.0376",
        "https://169.254.43518", "https://169.254.169.254.", "https://127.1",
        "https://127.0.0.01", "https://[v1.anything]", "https://-bad.example",
    ]
    VALID = ["https://example.com/v1", "https://example.com:9443/a%20b",
             "http://localhost:9000", "http://127.0.0.1:9000/v1",
             "https://10.1.2.3", "https://172.16.0.1", "https://192.168.1.1",
             "https://[::1]:9000/v1", "https://[fd00::1]", "https://[::ffff:192.168.1.1]",
             "https://api.example.com."]

    def test_parser_policies_without_network_or_disk_writes(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS lookup")), \
                patch.object(self.s, "http", side_effect=AssertionError("outgoing request")), \
                patch.object(self.s, "_write_private") as write:
            for policy in (False, True):
                for url in self.VALID:
                    with self.subTest(url=url, policy=policy):
                        self.assertEqual(self.s.validate_api_url("  " + url + "///  ", allow_remote_http=policy), url)
                for url in self.INVALID:
                    with self.subTest(url=url, policy=policy), self.assertRaises(ValueError):
                        self.s.validate_api_url(url, allow_remote_http=policy)
            for url in ("http://remote.example.com/v1", "http://[::1]:9000", "http://192.168.1.1"):
                self.assertEqual(self.s.validate_api_url(url, allow_remote_http=True), url)
                with self.assertRaises(ValueError):
                    self.s.validate_api_url(url)
            write.assert_not_called()

    def test_both_save_paths_reject_before_any_write_or_outgoing_request(self):
        import urllib.error
        import urllib.request
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with patch.object(self.s, "save_config") as save, patch.object(self.s, "_write_private") as write, \
                    patch.object(self.s, "http", side_effect=AssertionError("outgoing request")):
                for url in self.INVALID:
                    with self.subTest(url=url):
                        with self.assertRaises(ValueError):
                            self.s.add_api_connection("Rejected", url, "placeholder-key")
                        data = {"advanced": {"listen_port": 9001, "providers": {"wavespeed": {
                            "startup_check_enabled": False, "base_url": url}}}}
                        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/options",
                            data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(req)
                        self.assertEqual(error.exception.code, 400)
                        error.exception.read()
                        error.exception.close()
                save.assert_not_called()
                write.assert_not_called()
        finally:
            srv.shutdown()
            srv.server_close()


class ApiConnectionTests(Base):
    def setUp(self):
        super().setUp()
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        self.s.API_CONNECTION_KEY.unlink(missing_ok=True)

    def test_valid_destinations_round_trip(self):
        with patch.object(self.s, "http", side_effect=AssertionError("outgoing request")):
            for i, url in enumerate(ApiUrlValidationTests.VALID):
                saved = self.s.add_api_connection(f"Fixture {i}", "  " + url + "/  ", "placeholder-key")
                self.assertEqual(saved[-1]["base_url"], url)

    def test_settings_store_multiple_encrypted_api_entries_without_returning_keys(self):
        import urllib.error
        import urllib.request

        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"

        def post(path, data):
            req = urllib.request.Request(url + path, data=json.dumps(data).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as response:
                return json.load(response)

        try:
            first = post("/api/connections/add", {"name": "My API", "base_url": "https://example.com/v1/", "key": "secret-one"})
            self.assertEqual([(e["name"], e["base_url"]) for e in first], [("My API", "https://example.com/v1")])
            second = post("/api/connections/add", {"name": "Local API", "base_url": "http://localhost:9000", "key": "secret-two"})
            self.assertEqual(len(second), 2)
            with urllib.request.urlopen(url + "/api/state") as response:
                state = json.load(response)
            self.assertEqual(state["api_connections"], second)
            self.assertNotIn("key", json.dumps(state["api_connections"]))
            self.assertNotIn(b"secret-one", self.s.API_CONNECTIONS.read_bytes())
            self.assertNotIn(b"secret-two", self.s.API_CONNECTIONS.read_bytes())
            self.assertEqual(self.s.API_CONNECTIONS.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.s.API_CONNECTION_KEY.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(urllib.error.HTTPError) as error:
                post("/api/connections/add", {"name": "my api", "base_url": "https://example.com", "key": "another"})
            self.assertEqual(error.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as error:
                post("/api/connections/add", {"name": "Bad", "base_url": "http://remote.example.com", "key": "secret"})
            self.assertEqual(error.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as error:
                post("/api/connections/add", {"name": "Bad", "base_url": "https://example.com:not-a-port", "key": "secret"})
            self.assertEqual(error.exception.code, 400)
            remaining = post("/api/connections/delete", {"id": first[0]["id"]})
            self.assertEqual([e["name"] for e in remaining], ["Local API"])
            self.assertEqual([e["name"] for e in self.s.list_api_connections()], ["Local API"])
            self.assertEqual([e["key"] for e in self.s._api_connections()], ["secret-two"])
        finally:
            srv.shutdown()
            srv.server_close()


class VideoTests(Base):
    U = ["https://example.com/a.png", "https://example.com/b.png", "https://example.com/c.png", "https://example.com/d.png"]

    def vid(self, model, refs=(), **kw):
        MOCK["out_ext"] = ".mp4"
        m = self.s.MODELS[model]
        p = dict(model=model, prompt=kw.pop("prompt", "a fox runs"), aspect=kw.pop("aspect", "16:9"), resolution="720p",
                 duration=kw.pop("duration", 6), options={o["key"]: o["default"] for o in m["options"]}, count=1,
                 refs=[{"url": u, "slot": i} for i, u in enumerate(refs)])
        p.update(kw)
        b = self.s.start_batch(p)
        self.assertTrue(wait(lambda: all(self.s.JOBS[j]["status"] in ("done", "failed") for j in b["jobs"])))
        return b, MOCK["submits"][-1]

    def test_text_to_video(self):
        b, (path, body) = self.vid("seedance25")
        self.assertTrue(path.endswith("bytedance/seedance-2.5/text-to-video"))
        self.assertEqual(body, {"prompt": "a fox runs", "duration": 6, "resolution": "720p", "aspect_ratio": "16:9", "generate_audio": True,
                                "enable_content_filter": False})
        f = self.s.JOBS[b["jobs"][0]]["files"][0]
        self.assertTrue(f.endswith(".mp4"))
        self.assertRegex(self.s.cached_url("file:" + f), rf"^http://127\.0\.0\.1:{Base.srv.server_port}/out-req\d+\.mp4$")
        d = self.s.draft_of(b)
        self.assertEqual((d["duration"], d["ref_mode"]), (6, "refs"))

    def test_refurl_endpoint_distinguishes_video_from_image(self):
        import urllib.request
        from urllib.parse import quote
        b, _ = self.vid("seedance25")
        f = self.s.JOBS[b["jobs"][0]]["files"][0]
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}/api/refurl?p={quote(f)}"
            with urllib.request.urlopen(base + "&kind=video") as response:
                self.assertEqual(json.load(response)["url"], self.s.cached_url("file:" + f))
            with urllib.request.urlopen(base) as response:
                self.assertIsNone(json.load(response)["url"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_first_and_last_frame(self):
        _, (path, body) = self.vid("seedance25", self.U[:2], aspect="auto", ref_mode="frames")
        self.assertTrue(path.endswith("seedance-2.5/image-to-video"))
        self.assertEqual((body["image"], body["last_image"]), tuple(self.U[:2]))
        self.assertNotIn("aspect_ratio", body)

    def test_kling_keyframes_in_slot_order(self):
        _, (path, body) = self.vid("kling4", self.U, aspect="auto", ref_mode="frames")
        self.assertTrue(path.endswith("kwaivgi/kling-v4.0/image-to-video"))
        self.assertEqual((body["image"], body["keyframes"], body["last_image"]), (self.U[0], self.U[1:3], self.U[3]))
        self.assertNotIn("generate_audio", body)

    def test_reference_mode(self):
        _, (path, body) = self.vid("kling4", self.U[:3], ref_mode="refs")
        self.assertTrue(path.endswith("kling-v4.0/reference-to-video"))
        self.assertEqual(body["images"], self.U[:3])
        _, (path, body) = self.vid("wan3", self.U[:2], ref_mode="refs", seed=7)
        self.assertTrue(path.endswith("alibaba/wan-3.0/reference-to-video"))
        self.assertEqual((body["reference_images"], body["seed"]), (self.U[:2], 7))

    def test_references_mode_is_the_default(self):
        _, (path, body) = self.vid("seedance25", self.U[:2])
        self.assertTrue(path.endswith("seedance-2.5/reference-to-video"))
        self.assertEqual(body["reference_images"], self.U[:2])
        _, (path, _) = self.vid("seedance20-spicy", self.U[:1], aspect="auto")  # spicy: frames is the only mode
        self.assertTrue(path.endswith("seedance-2.0/image-to-video-spicy"))

    def test_duration_is_clamped(self):
        _, (_, body) = self.vid("seedance20", duration=99)
        self.assertEqual(body["duration"], 15)

    def test_spicy_needs_an_image_and_no_prompt(self):
        with self.assertRaises(ValueError):
            self.s.start_batch(dict(model="wan3-spicy", prompt="", resolution="720p", duration=5, options={}, refs=[]))
        _, (path, body) = self.vid("wan3-spicy", self.U[:1], prompt="", aspect="auto", ref_mode="refs")
        self.assertTrue(path.endswith("alibaba/wan-3.0/image-to-video-spicy"))
        self.assertEqual(body["image"], self.U[0])
        self.assertNotIn("prompt", body)
        self.assertNotIn("reference_images", body)  # spicy has no reference mode: images are frames

    def test_catalog_spicy_models_take_one_first_frame_without_a_prompt(self):
        for key in ("minimax-h3-spicy", "wan27-spicy", "wan26-spicy"):
            self.assertTrue(self.s.MODELS[key]["needs_image"])
            self.assertNotIn(key, self.s.DEFAULT_VISIBLE_MODELS)
        with self.assertRaises(ValueError):  # no last_image field: one frame only
            self.vid("wan27-spicy", self.U[:2], prompt="", aspect="auto")
        _, (path, body) = self.vid("wan27-spicy", self.U[:1], prompt="", aspect="auto", duration=7)
        self.assertTrue(path.endswith("alibaba/wan-2.7/image-to-video-spicy"))
        self.assertEqual((body["image"], body["duration"]), (self.U[0], 5))
        self.assertNotIn("last_image", body)
        self.assertNotIn("prompt", body)
        _, (path, body) = self.vid("minimax-h3-spicy", self.U[:2], prompt="", aspect="auto", resolution="480p")
        self.assertTrue(path.endswith("wavespeed-ai/minimax-h3/image-to-video-spicy"))
        self.assertEqual((body["image"], body["last_image"]), (self.U[0], self.U[1]))

    def test_happywan_spicy_tiers_take_a_first_and_optional_last_frame(self):
        for key, base in (("happywan-prime-spicy", "alibaba/happywan-prime"), ("happywan-spicy", "alibaba/happywan")):
            m = self.s.MODELS[key]
            self.assertTrue(m["nsfw"] and m["needs_image"])
            self.assertEqual(m["modes"], ["frames"])
            self.assertEqual((m["frames_max"], m["max_duration"], m["default_resolution"]), (2, 45, "720p"))
            self.assertIn("21:9", m["aspects_frames"])
            _, (path, body) = self.vid(key, self.U[:2], prompt="", aspect="21:9", duration=45, resolution="1080p")
            self.assertTrue(path.endswith(base + "/image-to-video-spicy"))
            self.assertEqual((body["image"], body["last_image"], body["duration"], body["aspect_ratio"], body["resolution"]),
                             (self.U[0], self.U[1], 45, "21:9", "1080p"))
            self.assertNotIn("prompt", body)

    def test_original_video_models_remain_in_the_picker_by_default(self):
        for key in ("seedance25", "seedance20", "kling4", "wan3"):
            self.assertIn(key, self.s.DEFAULT_VISIBLE_MODELS)
        for key, model in self.s.MODELS.items():
            if model.get("catalog_endpoints") and key not in ("seedance25", "seedance20", "kling4", "wan3"):
                self.assertNotIn(key, self.s.DEFAULT_VISIBLE_MODELS)
        self.assertEqual([k for k, m in self.s.MODELS.items() if m.get("nsfw")], ["seedance25-spicy", "seedance20-spicy", "wan3-spicy",
                                                                                     "minimax-h3-spicy", "wan27-spicy", "wan26-spicy",
                                                                                     "happywan-prime-spicy", "happywan-spicy"])

    def test_new_video_catalog_covers_screenshot_and_endpoint_fields(self):
        expected = {"Seedance 2.6", "Seedance 2.5", "Seedance 2.0", "Kling 4.0", "Wan 3.0", "Seedance 2.5 Turbo", "Seedance 2.0 Turbo", "Seedance 2.0 Mini", "MiniMax H3",
                    "WAN 3.0 Prime", "HappyWan", "HappyWan Prime", "Kling 4.0 Flash", "Kling 3.0", "Kling 3.0 Turbo", "Kling O3",
                    "WAN 2.7", "WAN 2.6", "WAN 2.5", "Happy Horse 1.1", "Happy Horse 1.0",
                    "Kling 2.6", "Gemini Omni 1.2 Flash", "Gemini Omni 1.1 Flash", "Veo 3.1", "Veo 3.1 Lite",
                    "Vidu Q4", "Vidu Q3", "Hailuo 2.3", "Grok Imagine 1.5", "Grok Imagine", "MiniMax H3 2K",
                    "MAGI-2", "Kling 4.5 Preview", "PixVerse V7", "FLUX 3.1 Video", "Muse Video 2", "Copycat Ranking", "Copycat Podcast", "Copycat Interview", "Copycat Talking"}
        wavespeed = {k: m for k, m in self.s.MODELS.items() if m["provider"] == "wavespeed"}
        added = {m["label"] for m in wavespeed.values() if m.get("catalog_endpoints") and not m.get("nsfw")}
        self.assertEqual(added, expected)
        for key, m in wavespeed.items():
            if not m.get("catalog_endpoints"):
                continue
            for mode, endpoint in m["catalog_endpoints"].items():
                if mode == "frames_last":
                    continue
                refs = [] if mode == "text" else self.U[:min(1, m.get("mode_max", {}).get(mode, 1))]
                p = dict(model=key, prompt="a fox runs", aspect=m["default_aspect"], resolution=m["default_resolution"],
                         duration=m["default_duration"], ref_mode=mode, options={o["key"]: o["default"] for o in m["options"]},
                         api_inputs={name: (["https://example.com/source.mp4"] if name == "videos" else
                                            f"https://example.com/source.{'mp3' if name == 'audio' else 'mp4'}")
                                     for name in ("video", "videos", "audio") if name in endpoint["required"]})
                path, payload = self.s.build_payload(p, refs, 0)
                self.assertEqual(path, endpoint["id"])
                self.assertFalse(set(payload) - set(endpoint["fields"]) - {"enable_content_filter"}, (key, mode, payload))
                self.assertFalse(set(endpoint["required"]) - set(payload), (key, mode, payload))

    def test_pixverse_v7_references_are_named_objects_and_starts_unchecked(self):
        m = self.s.MODELS["pixverse-v7"]
        self.assertEqual((m["label"], m["released"]), ("PixVerse V7", "2026-12-15"))
        self.assertFalse(m.get("default_visible"))
        self.assertNotIn("pixverse-v7", self.s.DEFAULT_VISIBLE_MODELS)
        p = dict(model="pixverse-v7", prompt="a fox runs", aspect="16:9", resolution="720p",
                 duration=5, ref_mode="refs", options={o["key"]: o["default"] for o in m["options"]})
        path, payload = self.s.build_payload(p, ["https://example.com/a.png"], 0)
        self.assertEqual(path, "pixverse/pixverse-v7/reference-to-video")
        self.assertEqual(payload["images"], [{"image": "https://example.com/a.png", "ref_name": "image1"}])
        self.assertNotIn("type", payload["images"][0])
        self.assertIs(payload["generate_audio_switch"], True)
        self.assertNotIn("seed", payload)

    def test_kling45_preview_is_text_and_frames_and_starts_unchecked(self):
        m = self.s.MODELS["kling45"]
        self.assertEqual((m["label"], m["released"], m["ref_tag"]),
                         ("Kling 4.5 Preview", "2026-12-14", "@image_{n}"))
        self.assertFalse(m.get("default_visible"))
        self.assertNotIn("kling45", self.s.DEFAULT_VISIBLE_MODELS)
        self.assertEqual(m["modes"], ["text", "frames"])
        self.assertEqual((m["default_resolution"], m["default_duration"]), ("1080p", 5))
        self.assertEqual((m["durations"][0], m["durations"][-1]), (3, 45))
        self.assertEqual(m["aspects"], ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"])
        self.assertEqual(m["aspects_frames"], ["auto"])
        opts = {o["key"]: o["default"] for o in m["options"]}
        text = dict(model="kling45", prompt="a fox runs", aspect="16:9", resolution="1080p",
                    duration=5, ref_mode="text", options=opts)
        path, payload = self.s.build_payload(text, [], 0)
        self.assertEqual(path, "kwaivgi/kling-v4.5-preview/text-to-video")
        self.assertEqual(payload, {"prompt": "a fox runs", "aspect_ratio": "16:9", "resolution": "1080p",
                                   "duration": 5, "enable_content_filter": False})
        _, wide = self.s.build_payload({**text, "aspect": "21:9", "duration": 3}, [], 0)
        self.assertEqual((wide["aspect_ratio"], wide["duration"]), ("21:9", 3))
        _, four = self.s.build_payload({**text, "aspect": "4:3"}, [], 0)
        self.assertEqual(four["aspect_ratio"], "4:3")
        frames = dict(model="kling45", prompt="@image 1 meets @image 2", aspect="auto", resolution="1080p",
                      duration=45, ref_mode="frames", options=opts,
                      refs=[{"url": u, "slot": i} for i, u in enumerate(self.U[:2])])
        path, payload = self.s.build_payload(frames, self.U[:2], 0)
        self.assertEqual(path, "kwaivgi/kling-v4.5-preview/image-to-video")
        self.assertEqual((payload["image"], payload["last_image"], payload["prompt"]),
                         (self.U[0], self.U[1], "@image_1 meets @image_2"))
        self.assertEqual((payload["resolution"], payload["duration"]), ("1080p", 45))
        self.assertNotIn("aspect_ratio", payload)
        _, one = self.s.build_payload({**frames, "prompt": "a fox runs", "duration": 5, "resolution": "480p",
                                       "refs": [{"url": self.U[0], "slot": 0}]}, self.U[:1], 0)
        self.assertEqual((one["image"], one["resolution"], one["duration"]), (self.U[0], "480p", 5))
        self.assertNotIn("last_image", one)
        with self.assertRaisesRegex(self.s.provider.ProviderError, "image in slot 1"):
            self.s.build_payload({**frames, "refs": []}, [], 0)
        with self.assertRaisesRegex(self.s.provider.ProviderError, "no images in text-to-video"):
            self.s.build_payload(text, self.U[:1], 0)
        with self.assertRaisesRegex(ValueError, "Prompt is required"):
            self.s.start_batch({**text, "prompt": "  ", "count": 1, "refs": []})
        with self.assertRaisesRegex(ValueError, "reference slot 1"):
            self.s.start_batch({**frames, "prompt": "a fox runs", "count": 1, "refs": []})

    def test_muse_video2_covers_its_five_endpoints_and_starts_unchecked(self):
        m, base = self.s.MODELS["muse-video2"], "meta/muse-video-2/"
        self.assertEqual((m["label"], m["released"], m["ref_tag"]), ("Muse Video 2", "2026-12-16", "@Image{n}"))
        self.assertNotIn("muse-video2", self.s.DEFAULT_VISIBLE_MODELS)
        self.assertEqual({mode: e["id"] for mode, e in m["catalog_endpoints"].items()},
                         {"text": base + "text-to-video", "frames": base + "image-to-video",
                          "refs": base + "reference-to-video", "edit": base + "video-edit", "extend": base + "video-extend"})
        self.assertEqual(m["modes"], ["frames", "refs", "edit", "extend"])
        self.assertEqual(m["mode_max"], {"frames": 1, "refs": 20, "edit": 20, "extend": 20})
        self.assertEqual((m["min_duration"], m["max_duration"], m["default_duration"]), (4, 30, 5))
        self.assertEqual((m["resolutions"], m["default_resolution"]), ([], None))   # always 720p: no field to send
        self.assertEqual(m["aspects"], ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"])
        video, audio = "https://example.com/source.mp4", "https://example.com/voice.mp3"
        p = dict(model="muse-video2", prompt="a fox runs", aspect="21:9", resolution=None, duration=30, options={})
        self.assertEqual(self.s.build_payload(p, [], 0),
                         (base + "text-to-video", {"prompt": "a fox runs", "duration": 30, "aspect_ratio": "21:9",
                                                   "enable_content_filter": False}))
        # One first frame; Auto leaves the shape out, so the clip follows the image.
        frames = {**p, "aspect": "auto", "ref_mode": "frames", "duration": 2}
        self.assertEqual(self.s.build_payload(frames, self.U[:1], 0),
                         (base + "image-to-video", {"prompt": "a fox runs", "duration": 4, "image": self.U[0],
                                                    "enable_content_filter": False}))
        with self.assertRaisesRegex(self.s.provider.ProviderError, "at most 1 images"):
            self.s.build_payload(frames, self.U[:2], 0)
        refs = {**p, "prompt": "@image 1 greets @image 2", "ref_mode": "refs", "api_inputs": {"reference_audios": [audio]},
                "refs": [{"url": u, "slot": i} for i, u in enumerate(self.U[:2])]}
        path, body = self.s.build_payload(refs, self.U[:2], 0)
        self.assertEqual((path, body["prompt"], body["reference_images"], body["reference_audios"], body["aspect_ratio"]),
                         (base + "reference-to-video", "@Image1 greets @Image2", self.U[:2], [audio], "21:9"))
        with self.assertRaisesRegex(self.s.provider.ProviderError, "at most 5"):
            self.s.build_payload({**refs, "api_inputs": {"reference_audios": [audio] * 6}}, self.U[:2], 0)
        # Edit keeps the source's length; extend sends the length of the new footage. Neither has a shape field.
        source = {**p, "aspect": "auto", "duration": 12, "api_inputs": {"video": video}}
        self.assertEqual(self.s.build_payload({**source, "ref_mode": "edit"}, self.U[:1], 0),
                         (base + "video-edit", {"prompt": "a fox runs", "video": video, "reference_images": self.U[:1],
                                                "enable_content_filter": False}))
        self.assertEqual(self.s.build_payload({**source, "ref_mode": "extend"}, [], 0),
                         (base + "video-extend", {"prompt": "a fox runs", "video": video, "duration": 12,
                                                  "enable_content_filter": False}))
        for mode in ("edit", "extend"):
            with self.assertRaisesRegex(self.s.provider.ProviderError, "source video"):
                self.s.build_payload({**source, "ref_mode": mode, "api_inputs": {}}, [], 0)

    def test_seedance26_covers_its_seven_endpoints_and_starts_unchecked(self):
        m, base = self.s.MODELS["seedance26"], "bytedance/seedance-2.6/"
        self.assertEqual((m["label"], m["released"], m["ref_tag"]), ("Seedance 2.6", "2026-12-18", "@Image {n}"))
        self.assertNotIn("seedance26", self.s.DEFAULT_VISIBLE_MODELS)
        self.assertEqual({mode: e["id"] for mode, e in m["catalog_endpoints"].items()},
                         {"text": base + "text-to-video", "frames": base + "image-to-video", "refs": base + "reference-to-video",
                          "edit": base + "video-edit", "extend": base + "video-extend", "motion": base + "motion-control",
                          "avatar": base + "talking-avatar"})
        self.assertEqual(m["modes"], ["frames", "refs", "edit", "extend", "motion", "avatar"])
        self.assertEqual((m["resolutions"], m["default_resolution"]), (["720p", "1080p", "4k"], "720p"))
        self.assertEqual((m["min_duration"], m["max_duration"], m["default_duration"]), (4, 30, 5))
        p = dict(model="seedance26", prompt="@image 1 greets @image 2", aspect="21:9", resolution="4k", duration=12,
                 ref_mode="refs", options={}, refs=[{"url": u, "slot": i} for i, u in enumerate(self.U[:2])],
                 api_inputs={"reference_audios": ["https://example.com/a.mp3"]})
        path, body = self.s.build_payload(p, self.U[:2], 0)
        self.assertEqual((path, body["prompt"], body["reference_images"], body["reference_audios"], body["resolution"],
                          body["duration"], body["aspect_ratio"]),
                         (base + "reference-to-video", "@Image 1 greets @Image 2", self.U[:2], ["https://example.com/a.mp3"],
                          "4k", 12, "21:9"))
        path, body = self.s.build_payload({**p, "prompt": "a fox", "ref_mode": "avatar", "resolution": "720p",
                                           "api_inputs": {"audio": "https://example.com/a.mp3"}}, self.U[:1], 0)
        self.assertEqual((path, body["image"], body["audio"]), (base + "talking-avatar", self.U[0], "https://example.com/a.mp3"))

    def test_ace_music_flash_sends_lyrics_duration_and_seed_and_starts_unchecked(self):
        m = self.s.MODELS["ace-music-flash"]
        self.assertEqual((m["kind"], m["released"]), ("audio", "2026-12-11"))
        self.assertFalse(m.get("default_visible"))
        self.assertNotIn("ace-music-flash", self.s.DEFAULT_VISIBLE_MODELS)
        path, payload = self.s.build_payload(dict(model="ace-music-flash", prompt="a quiet piano", duration=120,
                                                   options={"lyrics": "  [Verse]\nhello  "}),
                                              ["https://example.com/leftover.png"], 0)
        self.assertEqual(path, "wavespeed-ai/ace-music-v1-flash")
        self.assertEqual(payload, {"prompt": "a quiet piano", "duration": 120, "lyrics": "[Verse]\nhello"})
        _, bare = self.s.build_payload(dict(model="ace-music-flash", prompt="hum", duration=9, seed=-1, options={}), [], 0)
        self.assertEqual(bare, {"prompt": "hum", "duration": 10})
        _, seeded = self.s.build_payload(dict(model="ace-music-flash", prompt="hum", duration=120, seed=4, options={}), [], 1)
        self.assertEqual(seeded["seed"], 5)
        with self.assertRaises(self.s.provider.ProviderError):
            self.s.build_payload(dict(model="ace-music-flash", prompt="  ", duration=120, options={}), [], 0)

    def test_gemini_omni_12_edit_mode_takes_a_source_video_and_no_images(self):
        m = self.s.MODELS["gemini-omni12"]
        self.assertEqual(m["modes"], ["frames", "refs", "edit"])
        p = dict(model="gemini-omni12", prompt="make it night", aspect="auto", resolution="720p", ref_mode="edit",
                 options={}, api_inputs={"video": "https://example.com/source.mp4"})
        path, payload = self.s.build_payload(p, [], 0)
        self.assertEqual(path, "google/gemini-omni-1.2-flash/video-edit")
        self.assertEqual(payload, {"prompt": "make it night", "resolution": "720p", "video": "https://example.com/source.mp4",
                                   "enable_content_filter": False})
        with self.assertRaisesRegex(self.s.provider.ProviderError, "no images"):
            self.s.build_payload(p, self.U[:1], 0)
        with self.assertRaisesRegex(self.s.provider.ProviderError, "source video"):
            self.s.build_payload({**p, "api_inputs": {}}, [], 0)
        with self.assertRaisesRegex(ValueError, "source video"):
            self.s.estimate_cost("gemini-omni12", "720p", {}, 0, 1, aspect="auto", ref_mode="edit")

    def test_existing_video_models_offer_their_wavespeed_edit_endpoints(self):
        edit = {k: m["catalog_endpoints"]["edit"]["id"] for k, m in self.s.MODELS.items()
                if m.get("provider") == "wavespeed" and "edit" in (m.get("catalog_endpoints") or {})}
        self.assertEqual(edit["grok"], "x-ai/grok-imagine-video/edit-video")
        self.assertEqual(edit["seedance25-turbo"], "bytedance/seedance-2.5/video-edit-turbo")
        self.assertEqual(set(edit), {"seedance26", "seedance25", "seedance20", "kling4", "wan3", "seedance25-turbo", "seedance20-turbo", "seedance20-mini", "minimax-h3-video",
                                     "wan3-prime", "happywan", "happywan-prime", "kling4-flash", "kling-o3", "wan27-video", "happyhorse10",
                                     "gemini-omni12", "gemini-omni11", "grok", "flux31-video", "muse-video2"})
        for key in edit:
            self.assertIn("edit", self.s.MODELS[key]["modes"])

    def test_happywan_tiers_offer_every_endpoint(self):
        for key, base in (("happywan", "alibaba/happywan"), ("happywan-prime", "alibaba/happywan-prime")):
            m = self.s.MODELS[key]
            self.assertEqual(m["modes"], ["frames", "refs", "edit", "extend", "motion", "avatar"])
            self.assertEqual({mode: e["id"] for mode, e in m["catalog_endpoints"].items()},
                             {"text": base + "/text-to-video", "frames": base + "/image-to-video",
                              "refs": base + "/reference-to-video", "edit": base + "/video-edit",
                              "extend": base + "/video-extend", "motion": base + "/motion-control",
                              "avatar": base + "/talking-avatar"})
            self.assertEqual((m["max_duration"], m["default_resolution"], m["refs_max"]), (45, "720p", 50))
            self.assertIn("21:9", m["aspects"])
            _, (path, body) = self.vid(key, duration=45, aspect="21:9")
            self.assertTrue(path.endswith(base + "/text-to-video"))
            self.assertEqual((body["duration"], body["aspect_ratio"]), (45, "21:9"))
            _, (path, body) = self.vid(key, ref_mode="extend", aspect="auto",
                                       api_inputs={"video": "https://example.com/a.mp4", "direction": "both"})
            self.assertTrue(path.endswith(base + "/video-extend"))
            self.assertEqual(body["direction"], "both")

    def test_source_modes_fill_their_image_inputs_from_the_slots(self):
        src = {"video": "https://example.com/source.mp4"}
        base = dict(prompt="go on", aspect="auto", resolution="720p", duration=5, options={})
        path, payload = self.s.build_payload({**base, "model": "seedance25", "ref_mode": "edit", "api_inputs": src}, self.U[:2], 0)
        self.assertEqual((path, payload["reference_images"]), ("bytedance/seedance-2.5/video-edit", self.U[:2]))
        path, payload = self.s.build_payload({**base, "model": "kling4", "ref_mode": "extend", "api_inputs": src}, self.U[:1], 0)
        self.assertEqual((path, payload["last_image"], payload["duration"]), ("kwaivgi/kling-v4.0/video-extend", self.U[0], 5))
        path, payload = self.s.build_payload({**base, "model": "kling3", "ref_mode": "motion", "api_inputs": src}, self.U[:1], 0)
        self.assertEqual((path, payload["image"]), ("kwaivgi/kling-v3.0-pro/motion-control", self.U[0]))
        with self.assertRaisesRegex(self.s.provider.ProviderError, "image in slot 1"):
            self.s.build_payload({**base, "model": "kling3", "ref_mode": "motion", "api_inputs": src}, [], 0)
        p = {**base, "model": "seedance25", "ref_mode": "avatar", "api_inputs": {"audio": "https://example.com/a.mp3"}}
        path, payload = self.s.build_payload(p, self.U[:1], 0)
        self.assertEqual((path, payload["image"], payload["audio"]), ("bytedance/seedance-2.5/talking-avatar", self.U[0],
                                                                      "https://example.com/a.mp3"))
        with self.assertRaisesRegex(self.s.provider.ProviderError, "audio"):
            self.s.build_payload({**p, "api_inputs": {}}, self.U[:1], 0)
        self.assertEqual(self.s.MODELS["kling4"]["mode_max"], {"frames": 11, "refs": 10, "edit": 10, "extend": 1})
        _, payload = self.s.build_payload({**base, "model": "kling4", "ref_mode": "frames", "api_inputs": {}}, self.U[:4], 0)
        self.assertEqual((payload["image"], payload["keyframes"], payload["last_image"]), (self.U[0], self.U[1:3], self.U[3]))

    def test_original_video_models_expose_reference_audio_and_video_inputs(self):
        for key, field in (("seedance25", "reference_videos"), ("seedance20", "reference_audios"),
                           ("wan3", "reference_videos"), ("kling4", "audios")):
            self.assertIn(field, self.s.MODELS[key]["catalog_endpoints"]["refs"]["fields"])
        self.assertIn("keep_original_sound", [o["key"] for o in self.s.MODELS["kling4"]["options"]])
        p = dict(model="seedance25", prompt="a dance", aspect="16:9", resolution="720p", duration=5, ref_mode="refs",
                 options={}, api_inputs={"reference_videos": ["https://example.com/move.mp4"]})
        _, payload = self.s.build_payload(p, self.U[:1], 0)
        self.assertEqual(payload["reference_videos"], ["https://example.com/move.mp4"])

    def test_edit_mode_keeps_the_source_length_and_duration_range(self):
        m = self.s.MODELS["wan27-video"]
        self.assertEqual(m["min_duration"], 2)   # the edit endpoint's 0 (source length) does not widen the range
        p = dict(model="wan27-video", prompt="make it snow", aspect="auto", resolution="720p", duration=5,
                 ref_mode="edit", options={}, api_inputs={"video": "https://example.com/source.mp4"})
        path, payload = self.s.build_payload(p, [], 0)
        self.assertEqual(path, "alibaba/wan-2.7/video-edit")
        self.assertNotIn("duration", payload)
        _, payload = self.s.build_payload({**p, "api_inputs": {**p["api_inputs"], "duration": 4}}, [], 0)
        self.assertEqual(payload["duration"], 4)

    def test_vidu_q3_reference_mode_uses_its_lowest_supported_resolution(self):
        m = self.s.MODELS["vidu-q3"]
        p = dict(model="vidu-q3", prompt="a fox runs", aspect=m["default_aspect"],
                 resolution=m["default_resolution"], duration=m["default_duration"],
                 ref_mode="refs", options={})
        _, payload = self.s.build_payload(p, self.U[:1], 0)
        self.assertEqual(payload["resolution"], "720p")

    def test_vidu_q4_offers_start_end_frames_and_reference_edit(self):
        m = self.s.MODELS["vidu-q4"]
        self.assertEqual(m["modes"], ["frames", "refs", "ref_edit"])
        self.assertEqual(m["catalog_endpoints"]["frames_last"]["id"], "vidu/q4/start-end-to-video")
        self.assertEqual(m["catalog_endpoints"]["ref_edit"]["id"], "vidu/q4/video-reference-edit")
        self.assertEqual((m["mode_max"]["frames"], m["mode_max"]["ref_edit"]), (2, 9))
        # Two frames images fill the start-end endpoint; one image stays on image-to-video.
        _, (path, body) = self.vid("vidu-q4", self.U[:2], aspect="auto", ref_mode="frames")
        self.assertTrue(path.endswith("vidu/q4/start-end-to-video"))
        self.assertEqual((body["image"], body["last_image"]), tuple(self.U[:2]))
        _, (path, body) = self.vid("vidu-q4", self.U[:1], aspect="auto", ref_mode="frames")
        self.assertTrue(path.endswith("vidu/q4/image-to-video"))
        self.assertNotIn("last_image", body)
        # The reference-edit endpoint takes the image slots plus video references and keeps its own duration.
        p = dict(model="vidu-q4", prompt="a fox runs", aspect="16:9", resolution="720p", duration=8, ref_mode="ref_edit",
                 options={}, api_inputs={"videos": ["https://example.com/v.mp4"]})
        path, payload = self.s.build_payload(p, self.U[:2], 0)
        self.assertEqual(path, "vidu/q4/video-reference-edit")
        self.assertEqual((payload["images"], payload["videos"], payload["duration"]),
                         (self.U[:2], ["https://example.com/v.mp4"], 8))
        with self.assertRaisesRegex(self.s.provider.ProviderError, "videos"):
            self.s.build_payload({**p, "api_inputs": {}}, self.U[:1], 0)
        # The price quote path (the Generate button) validates the same way.
        quote = self.s.estimate_cost("vidu-q4", "720p", {}, 1, 1, duration=8, aspect="16:9", ref_mode="ref_edit",
                                     api_inputs={"videos": ["https://example.com/v.mp4"]})
        self.assertIn("total_after_discount_usd", quote)
        with self.assertRaises(self.s.provider.ProviderError):
            self.s.estimate_cost("vidu-q4", "720p", {}, 1, 1, duration=8, aspect="16:9", ref_mode="ref_edit",
                                 api_inputs={})

    def test_extra_video_inputs_and_mode_specific_fields(self):
        p = dict(model="minimax-h3-video", prompt="a fox", aspect="16:9", resolution="768p", duration=5,
                 options={}, ref_mode="refs", api_inputs={"reference_videos": ["https://example.com/clip.mp4"]})
        path, body = self.s.build_payload(p, self.U[:1], 0)
        self.assertTrue(path.endswith("reference-to-video"))
        self.assertEqual(body["reference_videos"], ["https://example.com/clip.mp4"])
        p["api_inputs"] = {"not_a_field": 1}
        with self.assertRaises(self.s.WSError):
            self.s.build_payload(p, self.U[:1], 0)
        p.update(model="veo31-lite", api_inputs={}, duration=8, ref_mode="frames", resolution="720p")
        path, body = self.s.build_payload(p, self.U[:2], 0)
        self.assertTrue(path.endswith("start-end-to-video"))
        self.assertEqual(body["last_image"], self.U[1])
        self.assertNotIn("duration", body)

    def test_new_video_quote_uses_duration_mode_and_extra_inputs(self):
        quote = self.s.estimate_cost("minimax-h3-video", "768p", {}, 1, 2, 10,
                                     aspect="auto", ref_mode="refs",
                                     api_inputs={"reference_videos": ["https://example.com/clip.mp4"]})
        request = MOCK["quotes"][-1]
        self.assertTrue(request["model_id"].endswith("reference-to-video"))
        self.assertEqual(request["inputs"]["duration"], 10)
        self.assertEqual(request["inputs"]["reference_videos"], ["https://example.com/clip.mp4"])
        self.assertEqual(quote["total_list_usd"], 0.10)
        self.assertEqual(MOCK["submits"], [])

    def test_video_price(self):
        e = self.s.estimate_cost("kling4", "1080p", {}, 0, 2, 10)   # the mock quotes 0.05 per video
        self.assertAlmostEqual(e["total_list_usd"], 0.10)
        self.assertEqual(MOCK["quotes"][-1], {"model_id": "kwaivgi/kling-v4.0/text-to-video",
                                              "inputs": {"prompt": "Price quote", "duration": 10, "resolution": "1080p",
                                                         "aspect_ratio": "16:9", "enable_content_filter": False}})
        self.s.estimate_cost("wan3", "720p", {}, 0, 1, 1)
        self.assertEqual(MOCK["quotes"][-1]["inputs"]["duration"], 2)   # 2 s minimum

    def test_file_range_requests(self):
        import urllib.request
        f = self.tmp / "clip.mp4"
        f.write_bytes(bytes(range(100)))
        self.s.ALLOWED_FILES.add(str(f))
        srv = self.s.local_server(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            from urllib.parse import quote
            url = f"http://127.0.0.1:{srv.server_port}/file?p={quote(str(f))}"
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=10-19"})) as r:
                self.assertEqual((r.status, r.read(), r.headers["Content-Range"], r.headers["Content-Type"]),
                                 (206, bytes(range(10, 20)), "bytes 10-19/100", "video/mp4"))
            with urllib.request.urlopen(url) as r:
                self.assertEqual((r.status, len(r.read()), r.headers["Accept-Ranges"]), (200, 100, "bytes"))
        finally:
            srv.shutdown()
            srv.server_close()


class PromptKindTests(Base):
    def setUp(self):
        super().setUp()
        self.s.PROMPTS.unlink(missing_ok=True)

    def test_image_and_video_prompts_are_kept_apart(self):
        self.s.save_prompt("a red fox", "gpt2")
        self.s.save_prompt("a red fox", "kling4")      # same text, other kind: its own entry
        self.s.save_prompt("a red fox", "seedance25")  # same kind again: merged
        self.s.save_prompt("slow pan", "wan3-spicy")
        self.assertEqual([p["text"] for p in self.s.list_prompts("image")], ["a red fox"])
        self.assertEqual(sorted(p["text"] for p in self.s.list_prompts("video")), ["a red fox", "slow pan"])
        self.assertEqual(len(self.s.list_prompts()), 3)

    def test_pasted_prompt_is_saved_under_the_chosen_kind(self):
        self.s.save_prompt("a pasted pan", "", kind="video")        # pasted in Options with no model
        self.s.save_prompt("a pasted pan", "gpt2", kind="video")    # an image model does not override the kind
        self.s.save_prompt("a pasted fox", "", kind="image")
        self.assertEqual([p["text"] for p in self.s.list_prompts("video")], ["a pasted pan"])
        self.assertEqual([p["text"] for p in self.s.list_prompts("image")], ["a pasted fox"])
        with self.assertRaises(ValueError):
            self.s.save_prompt("x", "", kind="clip")
        self.s.save_prompt("a quiet piano", "", kind="audio")
        self.assertEqual([p["text"] for p in self.s.list_prompts("audio")], ["a quiet piano"])

    def test_image_remix_skips_prompts_used_only_with_reference_images(self):
        fox = "a red fox sleeps under a tall oak tree in the quiet morning forest light with mist"
        owl = "a grey owl watches from a tall oak tree in the quiet morning forest light at dawn"
        cat = "a black cat naps beside a tall oak tree in the quiet morning forest light near ferns"
        self.s.save_prompt(fox, "gpt2", t2i=True)
        self.s.save_prompt(owl, "gpt2", t2i=False)
        self.s.save_prompt(cat, "gpt2")   # saved before t2i was recorded: no history, so it counts
        self.assertEqual({p["text"]: p["t2i"] for p in self.s.list_prompts("image")}, {fox: True, owl: False, cat: True})
        self.s.save_prompt(owl, "gpt2", t2i=True)   # later used for text-to-image: it counts from then on
        self.s.save_prompt(owl, "gpt2", t2i=False)
        self.assertTrue(next(p for p in self.s.list_prompts("image") if p["text"] == owl)["t2i"])
        self.s.PROMPTS.write_text(json.dumps([dict(id="c", text=cat, model="gpt2", kind="image", created=1, last_used=1)]))
        self.s._count_prompt_success(dict(job="hist-1", model="gpt2", prompt=cat, draft={"refs": ["https://x/y.png"]}))
        self.assertFalse(self.s.list_prompts("image")[0]["t2i"])   # history shows it only with reference images
        self.s.PROMPTS.write_text(json.dumps([dict(id="a", text=fox, model="gpt2", kind="image", created=1, last_used=1, t2i=True),
                                              dict(id="c", text=cat, model="gpt2", kind="image", created=1, last_used=1)]))
        with self.assertRaisesRegex(ValueError, "at least two"):
            self.s.remix_prompt("image", random.Random(1))
        self.assertNotIn("t2i", self.s.list_prompts("video") and self.s.list_prompts("video")[0] or {})

    def test_remix_skips_prompts_that_name_a_reference_image(self):
        fox = "a red fox sleeps under a tall oak tree in the quiet morning forest light with mist"
        owl = "a grey owl watches from a tall oak tree in the quiet morning forest light at dawn"
        for kind, model in (("image", "gpt2"), ("video", "")):
            self.s.PROMPTS.write_text(json.dumps([
                dict(id="a", text=fox, model=model, kind=kind, created=1, last_used=1, t2i=True),
                dict(id="b", text=owl + " like @image 1", model=model, kind=kind, created=1, last_used=1, t2i=True),
                dict(id="c", text=owl + " in @ image 2", model=model, kind=kind, created=1, last_used=1, t2i=True),
                dict(id="d", text=owl + " from @Image3", model=model, kind=kind, created=1, last_used=1, t2i=True)]))
            with self.assertRaisesRegex(ValueError, "at least two"):
                self.s.remix_prompt(kind, random.Random(1))
        self.assertFalse(self.s.prompt_remix.names_reference_image("an owl @images at dawn"))

    def test_older_prompts_without_kind_follow_their_model(self):
        self.s.PROMPTS.write_text(json.dumps([dict(id="a", text="old", model="nano-banana-pro", created=1, last_used=1),
                                              dict(id="b", text="older", model="", created=0, last_used=0)]))
        self.assertEqual([p["kind"] for p in self.s.list_prompts()], ["image", "image"])


class Site(BaseHTTPRequestHandler):
    pages = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = Site.pages.get(self.path.lstrip("/"))
        self.send_response(200 if body is not None else 404)
        self.end_headers()
        self.wfile.write((body or "not found").encode())


class UpcomingTests(Base):
    PAGE = r'{\"resolution\":{\"default\":\"1k\",\"description\":\"x\",\"enum\":[\"1k\",\"1.5k\",\"2k\"%s]}}'

    def setUp(self):
        super().setUp()
        self.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.old = self.s.SITE
        self.s.SITE = f"http://127.0.0.1:{self.site.server_port}"
        Site.pages = {"bytedance/seedream-v5.0-pro": self.PAGE % "", "bytedance/seedream-v5.0-pro/edit": self.PAGE % ""}

    def tearDown(self):
        self.s.SITE = self.old
        self.site.shutdown()
        self.site.server_close()

    def test_parses_escaped_and_plain_schema(self):
        self.assertEqual(self.s.page_resolutions(self.PAGE % ',\\"4k\\"'.replace("\\\\", "\\")), ["1k", "1.5k", "2k", "4k"])
        self.assertEqual(self.s.page_resolutions('"resolution":{"enum":["1k","2k"]}'), ["1k", "2k"])
        self.assertEqual(self.s.page_resolutions("nothing"), [])

    def test_nothing_new_is_silent(self):
        r = self.s.check_upcoming()
        self.assertEqual((r["done"], r["notes"], r["unknown"]), (True, [], []))

    def test_announces_sequential_and_4k(self):
        Site.pages["bytedance/seedream-v5.0-pro/sequential"] = "live"
        Site.pages["bytedance/seedream-v5.0-pro"] = self.PAGE % ',\\"4k\\"'.replace("\\\\", "\\")
        notes = self.s.check_upcoming()["notes"]
        self.assertTrue(any("Sequential" in n for n in notes))
        self.assertTrue(any("4k" in n for n in notes))
        self.assertIn("Ask your agent", notes[-1])

    def test_unreachable_site_claims_nothing(self):
        self.s.SITE = "http://127.0.0.1:1"
        r = self.s.check_upcoming()
        self.assertEqual(r["notes"], [])
        self.assertTrue(r["unknown"])


class ModelUpdatesTests(Base):
    def test_catalog_baseline_new_models_and_dismissal(self):
        first = {"code": 200, "data": [{"model_id": "vendor/old/text-to-image", "name": "Old", "type": "text-to-image"}]}
        second = {"code": 200, "data": first["data"] + [{"model_id": "vendor/new/image-to-video", "name": "New", "type": "image-to-video"}]}
        with patch.object(self.s, "http", side_effect=lambda *a, **k: (200, json.dumps(first).encode())):
            self.assertEqual(self.s.check_model_updates()["pending"], [])
        self.assertTrue(self.s.model_updates_state()["initialized"])
        with patch.object(self.s, "http", side_effect=lambda *a, **k: (200, json.dumps(second).encode())):
            pending = self.s.check_model_updates()["pending"]
            self.assertEqual([m["id"] for m in pending], ["vendor/new/image-to-video"])
            self.assertEqual(len(self.s.check_model_updates()["pending"]), 1)
        self.assertEqual(self.s.dismiss_model_updates()["pending"], [])
        with patch.object(self.s, "http", side_effect=lambda *a, **k: (200, json.dumps(second).encode())):
            self.assertEqual(self.s.check_model_updates()["pending"], [])

    def test_failed_catalog_check_keeps_previous_snapshot(self):
        saved = {"known": ["vendor/old"], "pending": [{"id": "vendor/new", "name": "New", "type": ""}]}
        self.s.MODEL_UPDATES_FILE.write_text(json.dumps(saved))
        with patch.object(self.s, "http", return_value=(200, b'{"code":200,"data":[]}')):
            with self.assertRaises(self.s.WSError):
                self.s.check_model_updates()
        self.assertEqual(json.loads(self.s.MODEL_UPDATES_FILE.read_text()), saved)


class ResumeTests(Base):
    def test_retry_after_partial_download_reuses_paid_request_and_saved_file(self):
        MOCK["output_count"] = 2
        MOCK["download_fail_suffix"] = "-2.png"
        b = self.gen(model="seedream45-seq", count=2)
        job = self.s.JOBS[b["jobs"][0]]
        self.assertEqual(job["status"], "failed")
        self.assertTrue(self.s.public_batch(b)["jobs"][0]["resumable"])
        self.assertEqual(len(job["files"]), 1)
        first_file = job["files"][0]
        first_url = MOCK["downloads"][0]
        self.assertEqual(MOCK["downloads"].count(first_url), 1)
        self.assertEqual(len(MOCK["submits"]), 1)

        MOCK["download_fail_suffix"] = None
        self.s.retry_job(job)
        self.assertTrue(wait(lambda: job["status"] in ("done", "failed")))
        self.assertEqual(job["status"], "done")
        self.assertEqual(len(MOCK["submits"]), 1)
        self.assertEqual(len(job["files"]), 2)
        self.assertEqual(job["files"][0], first_file)
        self.assertEqual(MOCK["downloads"].count(first_url), 1)
        self.assertEqual(sum(json.loads(line)["job"] == job["id"] for line in self.s.HISTORY.read_text().splitlines()), 2)

    def test_retry_of_an_in_flight_request_resumes_it_instead_of_paying_again(self):
        b = self.gen()
        job = self.s.JOBS[b["jobs"][0]]
        MOCK["submits"].clear()
        job.update(status="failed", error="Timed out waiting", request_id="req-lost", resumable=True, files=[])
        self.s.retry_job(job)
        self.assertTrue(wait(lambda: job["status"] in ("done", "failed")))
        self.assertEqual(job["status"], "done")
        self.assertEqual(MOCK["submits"], [])  # no second paid submission

    def test_retry_of_a_definite_failure_resubmits(self):
        b = self.gen()
        job = self.s.JOBS[b["jobs"][0]]
        MOCK["submits"].clear()
        job.update(status="failed", error="Failed on WaveSpeed", request_id="req-dead", resumable=False, files=[])
        self.s.retry_job(job)
        self.assertTrue(wait(lambda: job["status"] in ("done", "failed")))
        self.assertEqual(len(MOCK["submits"]), 1)


class PromptTests(Base):
    def test_save_dedupe_delete_and_undo(self):
        s = self.s
        s.save_prompt("keep me", "gpt2"); s.save_prompt("dumb test", "gpt2"); s.save_prompt("keep me ", "gpt2")
        self.assertEqual(sorted(p["text"] for p in s.list_prompts()), ["dumb test", "keep me"])
        dumb = next(p for p in s.list_prompts() if p["text"] == "dumb test")
        s.delete_prompt(dumb["id"])
        self.assertEqual([p["text"] for p in s.list_prompts()], ["keep me"])
        s.save_prompt("dumb test", "gpt2")  # what the GUI's Undo row does
        self.assertEqual(len(s.list_prompts()), 2)

    def test_edit_changes_only_the_text_and_keeps_unknown_keys(self):
        s = self.s
        s.PROMPTS.unlink(missing_ok=True); self.addCleanup(s.PROMPTS.unlink, missing_ok=True)
        s.save_prompt("a red door, no doors at all", "gpt2", t2i=True)
        items = json.loads(s.read_prompt_file(s.PROMPTS))
        items[0]["harvest"] = {"folders": ["x"], "setups": []}
        items[0]["comfyui"] = {"old": 1}
        s.write_prompt_file(s.PROMPTS, json.dumps(items, indent=1))
        before = dict(items[0])
        s.edit_prompt(before["id"], "  a red door, no doors at all, painted blue in black and white\n")
        after = json.loads(s.read_prompt_file(s.PROMPTS))[0]
        # The contradictions stay exactly as written; only the ends are trimmed.
        self.assertEqual(after["text"], "a red door, no doors at all, painted blue in black and white")
        self.assertEqual({k: v for k, v in after.items() if k != "text"}, {k: v for k, v in before.items() if k != "text"})

    def test_edit_refuses_empty_missing_and_duplicate(self):
        s = self.s
        s.PROMPTS.unlink(missing_ok=True); self.addCleanup(s.PROMPTS.unlink, missing_ok=True)
        s.save_prompt("first", "gpt2"); s.save_prompt("second", "gpt2"); s.save_prompt("first", "", kind="video")
        first = next(p for p in s.list_prompts("image") if p["text"] == "first")
        second = next(p for p in s.list_prompts("image") if p["text"] == "second")
        with self.assertRaises(ValueError):
            s.edit_prompt(first["id"], "   ")
        with self.assertRaises(ValueError):
            s.edit_prompt("nope", "anything")
        with self.assertRaises(ValueError):
            s.edit_prompt(second["id"], "first ")
        s.edit_prompt(second["id"], "second")   # unchanged text is allowed
        video = s.list_prompts("video")[0]
        s.edit_prompt(video["id"], "second")    # the same text may exist once per kind
        self.assertEqual(sorted(p["text"] for p in s.list_prompts()), ["first", "second", "second"])


    def test_replace_changes_only_the_ticked_prompts_of_one_kind_in_one_write(self):
        s = self.s
        s.PROMPTS.unlink(missing_ok=True); self.addCleanup(s.PROMPTS.unlink, missing_ok=True)
        s.save_prompt("a Red  door, no red at all", "gpt2"); s.save_prompt("red sky (1.5)", "gpt2")
        s.save_prompt("red barn", "gpt2"); s.save_prompt("a red door, no red at all", "", kind="video")
        items = json.loads(s.read_prompt_file(s.PROMPTS))
        items[0]["harvest"] = {"folders": ["x"]}; items[1]["comfyui"] = {"old": 1}
        s.write_prompt_file(s.PROMPTS, json.dumps(items, indent=1))
        ids = {p["text"]: p["id"] for p in items}
        writes = []
        real = s.write_prompt_file
        with patch.object(s, "write_prompt_file", side_effect=lambda *a: (writes.append(1), real(*a))):
            r = s.replace_in_prompts("image", "red   ", "$1 blue", [ids["a Red  door, no red at all"], ids["red sky (1.5)"],
                                                              ids["a red door, no red at all"]])
        self.assertEqual(len(writes), 1)
        self.assertEqual(len(r["changed"]), 2)
        after = {p["id"]: p for p in json.loads(s.read_prompt_file(s.PROMPTS))}
        # Literal, case-insensitive; contradictions stay; the unticked prompt and the other kind are left alone.
        self.assertEqual(after[ids["a Red  door, no red at all"]]["text"], "a $1 blue  door, no $1 blue at all")
        self.assertEqual(after[ids["red sky (1.5)"]]["text"], "$1 blue sky (1.5)")
        self.assertEqual(after[ids["red barn"]]["text"], "red barn")
        self.assertEqual(after[ids["a red door, no red at all"]]["text"], "a red door, no red at all")
        self.assertEqual(after[ids["a Red  door, no red at all"]]["harvest"], {"folders": ["x"]})
        self.assertEqual(after[ids["red sky (1.5)"]]["comfyui"], {"old": 1})
        self.assertEqual({k: v for k, v in after[ids["red sky (1.5)"]].items() if k != "text"},
                         {k: v for k, v in items[1].items() if k != "text"})
        # Undo puts back the old texts.
        s.undo_prompt_replace(r["changed"])
        texts = sorted(p["text"] for p in json.loads(s.read_prompt_file(s.PROMPTS)))
        self.assertEqual(texts, sorted(ids))

    def test_replace_removes_empty_and_duplicate_results_and_undo_brings_them_back(self):
        s = self.s
        s.PROMPTS.unlink(missing_ok=True); self.addCleanup(s.PROMPTS.unlink, missing_ok=True)
        for text in ("a cat", "a dog", "a bird", "cat", "no text"):
            s.save_prompt(text, "gpt2")
        items = json.loads(s.read_prompt_file(s.PROMPTS))
        items[0]["harvest"] = {"folders": ["x"]}
        s.write_prompt_file(s.PROMPTS, json.dumps(items, indent=1))
        ids = {p["text"]: p["id"] for p in items}
        r = s.replace_in_prompts("image", "cat", "dog", list(ids.values()))
        # "a cat" would match "a dog", so it is removed; "cat" becomes "dog". "a bird" has no match.
        self.assertEqual(sorted(c["new"] for c in r["changed"]), ["a dog", "dog"])
        self.assertNotIn("skipped", r)
        self.assertEqual([p["text"] for p in json.loads(s.read_prompt_file(s.PROMPTS))],
                         ["a dog", "a bird", "dog", "no text"])
        # Replacing a whole prompt with nothing removes it.
        r2 = s.replace_in_prompts("image", "no   TEXT", "", [ids["no text"]])
        self.assertEqual([c["new"] for c in r2["changed"]], [""])
        self.assertNotIn("no text", [p["text"] for p in s.list_prompts("image")])
        # Undo brings removed prompts back in their old place, with every key they had.
        s.undo_prompt_replace(r2["changed"]); s.undo_prompt_replace(r["changed"])
        self.assertEqual(json.loads(s.read_prompt_file(s.PROMPTS)), items)
        with self.assertRaises(ValueError):
            s.replace_in_prompts("image", "  ", "x", list(ids.values()))
        # Undo leaves a prompt alone once its text changed again since the replace, and does not bring back a
        # removed prompt whose text is saved again.
        r = s.replace_in_prompts("image", "dog", "fox", [ids["cat"]])
        s.edit_prompt(ids["cat"], "a wolf")
        s.undo_prompt_replace(r["changed"])
        r = s.replace_in_prompts("image", "a bird", "", [ids["a bird"]])
        s.save_prompt("a bird", "gpt2")
        s.undo_prompt_replace(r["changed"])
        self.assertEqual(sorted(p["text"] for p in s.list_prompts("image")),
                         ["a bird", "a cat", "a dog", "a wolf", "no text"])


class PromptOutcomeTests(Base):
    def test_model_rejections_turn_saved_prompt_gray_until_a_success(self):
        s = self.s
        prompt = "reject-rate model test"
        s.save_prompt(prompt, "gpt2")
        s.save_prompt(prompt, "kling4")
        MOCK["prediction_status"] = "failed"
        self.gen(prompt=prompt)
        p = next(p for p in s.list_prompts("image") if p["text"] == prompt)
        self.assertEqual((p["successes"], p["rejections"]), (0, 1))
        video = next(p for p in s.list_prompts("video") if p["text"] == prompt)
        self.assertEqual((video["successes"], video["rejections"]), (0, 0))
        self.assertEqual(json.loads(s.PROMPT_REJECTIONS.read_text())[s._prompt_key("gpt2", prompt)], 1)

        MOCK["prediction_status"] = "completed"
        self.gen(prompt=prompt)
        s.load_history()  # successes are reconstructed from the completed-job history
        p = next(p for p in s.list_prompts("image") if p["text"] == prompt)
        self.assertEqual((p["successes"], p["rejections"]), (1, 1))
        s.save_prompt(prompt, "gpt2")
        stored = next(p for p in json.loads(s.PROMPTS.read_text()) if p["text"] == prompt)
        self.assertNotIn("successes", stored)
        self.assertNotIn("rejections", stored)

    def test_upload_failure_and_auth_rejection_do_not_count_as_prompt_rejections(self):
        s = self.s
        prompt = "reject-rate operational test"
        s.save_prompt(prompt, "gpt2")
        self.gen(prompt=prompt, refs=[{"file": "/etc/passwd", "slot": 0}])
        MOCK["submit_status"] = 401
        self.gen(prompt=prompt)
        p = next(p for p in s.list_prompts("image") if p["text"] == prompt)
        self.assertEqual((p["successes"], p["rejections"]), (0, 0))

    def test_submit_validation_rejection_counts(self):
        s = self.s
        prompt = "reject-rate submit test"
        s.save_prompt(prompt, "gpt2")
        MOCK["submit_status"] = 422
        self.gen(prompt=prompt)
        p = next(p for p in s.list_prompts("image") if p["text"] == prompt)
        self.assertEqual((p["successes"], p["rejections"]), (0, 1))


class CostTests(Base):
    def test_new_wavespeed_image_models_quote_the_selected_endpoint_and_fields(self):
        s = self.s
        models = {
            "mai-image27": "microsoft/mai-image-2.7",
            "mai-image27-flash": "microsoft/mai-image-2.7-flash",
        }
        for key, endpoint in models.items():
            s.estimate_cost(key, "2k", {}, 0, 1, aspect="4:1")
            self.assertEqual(MOCK["quotes"][-1]["model_id"], endpoint + "/text-to-image")
            self.assertEqual(MOCK["quotes"][-1]["inputs"]["aspect_ratio"], "4:1")
            s.estimate_cost(key, None, {}, 3, 1, aspect="auto")
            edit = MOCK["quotes"][-1]
            self.assertEqual(edit["model_id"], endpoint + "/edit")
            self.assertEqual(len(edit["inputs"]["images"]), 3)
            self.assertEqual(set(edit["inputs"]), {"prompt", "images", "enable_content_filter"})
        s.estimate_cost("bria-rmbg3", None, {}, 1, 1)
        bria = MOCK["quotes"][-1]
        self.assertEqual(bria["model_id"], "bria/remove-background-3.0")
        self.assertEqual(set(bria["inputs"]), {"image", "enable_content_filter"})
        s.estimate_cost("ideogram46", "4k", {"quality": "medium", "background": "transparent"}, 0, 1)
        self.assertEqual(MOCK["quotes"][-1]["inputs"]["background"], "transparent")
        s.estimate_cost("ideogram46", "4k", {"edit_precision": "high", "quality": "medium"}, 4, 1, aspect="16:9")
        ideogram = MOCK["quotes"][-1]
        self.assertEqual(ideogram["model_id"], "ideogram-ai/ideogram-v4.6/edit")
        self.assertNotIn("aspect_ratio", ideogram["inputs"])
        self.assertEqual(len(ideogram["inputs"]["reference_images"]), 3)
        self.assertEqual(ideogram["inputs"]["resolution"], "4k")
        with self.assertRaisesRegex(s.WSError, "supports up to 2K"):
            s.estimate_cost("ideogram46", "4k", {"quality": "very_low"}, 0, 1)

    # Per-image list prices the provider published when the model was added (2026-11-21), for the settings
    # that select a price tier: {model: {resolution: USD}}. The order matches the model's resolution menu.
    IMPORTED_TIER_PRICES = {
        "ideogram46": {"1k": .06, "2k": .06, "4k": .12},        # medium quality, text to image
        "mai-image27": {"1k": .035, "2k": .14},                 # text to image
        "mai-image27-flash": {"1k": .0103, "2k": .041},         # text to image
        "fal-ideogram46": {"1k": .06, "2k": .06, "4k": .12},    # medium, at or below the 2K area tier
        "fal-kling4-long": {"1k": .549, "2k": .596},            # webpage page type
    }

    def test_imported_model_defaults_take_the_best_tier_that_costs_no_more(self):
        """A bigger tier priced like the smallest one is the default; a tier that costs more stays opt-in."""
        for key, prices in self.IMPORTED_TIER_PRICES.items():
            model = self.s.MODELS[key]
            self.assertEqual(model["resolutions"], list(prices), key)
            base = prices[model["resolutions"][0]]
            tied = [res for res in model["resolutions"] if prices[res] == base]
            self.assertEqual(model["default_resolution"], tied[-1], key)
        for key in ("bria-rmbg3", "video-merger"):   # one price, no tier to choose
            self.assertEqual(self.s.MODELS[key]["resolutions"], [])

    def test_ideogram_46_2k_default_reaches_the_quote_and_the_generation(self):
        s = self.s
        default = s.MODELS["ideogram46"]["default_resolution"]
        self.assertEqual(default, "2k")
        for n_refs, aspect, endpoint in ((0, "1:1", "ideogram-ai/ideogram-v4.6"),
                                         (1, "auto", "ideogram-ai/ideogram-v4.6/edit")):
            s.estimate_cost("ideogram46", default, {}, n_refs, 1, aspect=aspect)
            self.assertEqual(MOCK["quotes"][-1]["model_id"], endpoint)
            self.assertEqual(MOCK["quotes"][-1]["inputs"]["resolution"], "2k")
        path, body = s.build_payload(dict(model="ideogram46", prompt="a poster", aspect="1:1", resolution=default,
                                         format=None, options={}), [], 0)
        self.assertEqual((path, body["resolution"]), ("ideogram-ai/ideogram-v4.6", "2k"))
        s.estimate_cost("ideogram46", "1k", {}, 0, 1)   # a draft saved while 1k was the default stays valid
        self.assertEqual(MOCK["quotes"][-1]["inputs"]["resolution"], "1k")

    def test_kling_image4_quotes_outputs_per_request_and_references(self):
        s = self.s
        for model, endpoint, refs, default, maximum in (
            ("kling-image4-edit", "edit", 1, 1, 9),
            ("kling-image4-set", "image-set", 0, 4, 10),
        ):
            with self.subTest(model=model):
                quote = s.estimate_cost(model, "2k", {}, refs, 2, output_format="png")
                request = MOCK["quotes"][-1]
                self.assertEqual(request["model_id"], f"kwaivgi/kling-image-v4.0/{endpoint}")
                self.assertEqual(request["inputs"]["num_images"], default)
                self.assertEqual(len(request["inputs"].get("images", [])), refs)
                self.assertEqual(quote["total_after_discount_usd"], .09)
                s.estimate_cost(model, "8k", {"num_images": maximum}, 10, 1, aspect="21:9", output_format="webp")
                payload = MOCK["quotes"][-1]["inputs"]
                self.assertEqual((payload["resolution"], payload["num_images"], payload["output_format"]),
                                 ("8k", maximum, "webp"))
                self.assertEqual(len(payload["images"]), 10)
                with self.assertRaisesRegex(s.WSError, "Images per request"):
                    s.estimate_cost(model, "2k", {"num_images": maximum + 1}, refs, 1)
        with self.assertRaisesRegex(ValueError, "source image"):
            s.estimate_cost("kling-image4-edit", "2k", {}, 0, 1)
        with self.assertRaisesRegex(s.WSError, "Images per request"):
            s.estimate_cost("kling-image4-set", "2k", {"num_images": 1}, 0, 1)
        ref = "https://example.com/reference.png"
        _, payload = s.build_payload(dict(model="kling-image4-edit", prompt="Use @image 2.", refs=[{}, {"url": ref}]),
                                     [ref], 0)
        self.assertEqual(payload["prompt"], "Use <<<image_1>>>.")
        with self.assertRaisesRegex(ValueError, "Prompt is required"):
            s.start_batch(dict(model="kling-image4-edit", prompt="", refs=[{"url": ref}]))

    def test_video_merger_quotes_ordered_sources_and_streams_media_to_wavespeed(self):
        import io
        s = self.s
        videos = ["https://example.com/clip3.mp4", "https://example.com/clip1.mp4"]
        quote = s.estimate_cost("video-merger", None, {"transition": "none"}, 0, 2,
                                api_inputs={"videos": videos, "audio": "https://example.com/track.mp3"})
        request = MOCK["quotes"][-1]
        self.assertEqual(request["model_id"], "wavespeed-ai/video-merger")
        self.assertEqual(request["inputs"], dict(videos=videos, audio="https://example.com/track.mp3",
                                                keep_original_audio=True, transition="none", audio_volume=.3,
                                                enable_content_filter=False))
        self.assertEqual(quote["total_after_discount_usd"], .09)
        s.estimate_cost("video-merger", None, {"transition": "none", "audio_volume": "0.8"}, 0, 1,
                        api_inputs={"videos": videos})
        # Fields that do not apply are not sent, so the free quote asks about exactly what a generation sends:
        # no crossfade length without a fade, no music volume without music. Billing follows the clips' length.
        self.assertEqual(set(MOCK["quotes"][-1]["inputs"]),
                         {"videos", "keep_original_audio", "transition", "enable_content_filter"})
        with self.assertRaisesRegex(s.WSError, "2 to 20"):
            s.estimate_cost("video-merger", None, {}, 0, 1, api_inputs={"videos": videos[:1]})
        upload, hosted = "https://storage.example.com/signed", "https://example.com/hosted.mp4"
        calls = []

        def upload_http(method, url, **args):
            if method == "POST":
                self.assertTrue(url.endswith("/media/uploads"))
                self.assertEqual(args["body"], dict(filename="input.mp4", size=8, content_type="video/mp4"))
                self.assertEqual(args["key"], "test-key")
                return 200, json.dumps(dict(data=dict(download_url=hosted,
                    upload=dict(url=upload, method="PUT", headers={"Content-Type": "video/mp4"})))).encode()
            self.assertEqual((method, url), ("PUT", upload))
            self.assertEqual(args["headers"], {"Content-Type": "video/mp4", "Content-Length": "8"})
            self.assertNotIn("key", args)
            calls.extend(args["raw"])
            return 204, b""

        with patch.object(s, "http", side_effect=upload_http):
            self.assertEqual(s.upload_merger_media(io.BytesIO(b"fake mp4"), 8, "taken.mp4", "video"), hosted)
        self.assertEqual(calls, [b"fake mp4"])
        self.assertEqual(MOCK["submits"], [])
        MOCK["out_ext"] = ".mp4"
        batch = self.gen(model="video-merger", prompt="", aspect="auto", resolution=None, format=None,
                         options={"transition": "none"}, ref_mode="edit", api_inputs={"videos": videos})
        job = s.JOBS[batch["jobs"][0]]
        self.assertEqual(job["status"], "done", job.get("error"))
        route, payload = MOCK["submits"][0]
        self.assertTrue(route.endswith("/wavespeed-ai/video-merger"))
        self.assertEqual(payload["videos"], videos)
        self.assertEqual(Path(job["files"][0]).suffix, ".mp4")
        self.assertEqual(Path(job["files"][0]).read_bytes(), PNG)  # the mock server's bytes reach disk unchanged

    def test_estimates_match_the_gui_button(self):
        e = self.s.estimate_cost
        self.s.save_config({**self.s.load_config(), "discounts": {}})
        self.assertAlmostEqual(e("gpt2", "1k", {"quality": "low"}, 0, 8)["total_list_usd"], 0.08)
        self.assertAlmostEqual(e("gpt2", "2k", {"quality": "high"}, 3, 1)["total_list_usd"], 0.434)
        self.assertAlmostEqual(e("seedream5-pro", "2k", {}, 10, 1)["total_list_usd"], 0.117)
        self.assertAlmostEqual(e("qwen3-pro", "1k", {}, 2, 4)["total_list_usd"], 0.184)  # Pro: .04 + 2 x .003, x4
        self.assertAlmostEqual(e("qwen3-pro", "2k", {}, 0, 1)["total_list_usd"], 0.075)
        self.assertAlmostEqual(e("seedream45-seq", "2k", {}, 0, 15)["total_list_usd"], 0.60)
        r = e("seedream5-pro", "1.5k", {}, 0, 8)
        self.assertAlmostEqual(r["total_after_discount_usd"], 0.324)  # default 10% discount
        with self.assertRaises(ValueError):
            e("gpt2", "9k", {"quality": "low"}, 0, 1)

    def test_discounts_come_from_the_wavespeed_price_api(self):
        self.s.save_config({**self.s.load_config(), "discounts": {"kling4": 20}})
        state = self.s.sync_discounts()  # the mock quotes 0.05 list, 0.045 discounted
        self.assertEqual(self.s.get_discounts(), {**self.s.get_discounts(), **{k: 10.0 for k in self.s.PRICES}})
        self.assertIsNotNone(state["checked"])
        self.assertEqual(len(MOCK["quotes"]), len(self.s.discount_models()))  # every WaveSpeed model, picked or not
        spicy = [q for q in MOCK["quotes"] if q["model_id"].endswith("-spicy")]
        self.assertTrue(spicy and all(q["inputs"].get("image") for q in spicy))  # image-only models get a first frame
        r = self.s.estimate_cost("kling4", "720p", {}, 0, 1, 5)
        self.assertAlmostEqual(r["total_after_discount_usd"], r["total_list_usd"] * 0.9)

    def test_picker_models_priced_by_quotes_get_their_discount_shown(self):
        self.s.save_config({**self.s.load_config(), "visible_models": ["gpt2", "minimax-h3-spicy"]})
        try:
            self.s.sync_discounts()
            self.assertEqual(self.s.get_discounts()["minimax-h3-spicy"], 10.0)
            self.assertIn("wavespeed-ai/minimax-h3/image-to-video-spicy", [q["model_id"] for q in MOCK["quotes"]])
            self.assertEqual(self.s.get_discounts()["p-h3"], 10.0)  # not in the picker: still quoted for its tag
        finally:
            cfg = self.s.load_config()
            cfg.pop("visible_models", None)
            self.s.save_config(cfg)

    def test_discount_changes_are_listed_until_dismissed(self):
        defaults = {k: 10.0 for k in set(self.s.PRICES) | set(self.s.DEFAULT_VISIBLE_MODELS)}
        self.s.save_config({**self.s.load_config(), "discount_changes": [],
                            "discounts": {**defaults, "kling4": 20.0, "wan3-spicy": 0.0}})
        changes = {c["model"]: (c["from"], c["to"]) for c in self.s.sync_discounts()["changes"]}
        self.assertEqual(changes, {"kling4": (20.0, 10.0), "wan3-spicy": (0.0, 10.0)})
        again = {c["model"]: c["from"] for c in self.s.sync_discounts()["changes"]}
        self.assertEqual(again["kling4"], 20.0)  # unchanged again: still listed, same "from"
        self.assertEqual(self.s.dismiss_discount_changes()["changes"], [])
        self.assertEqual(self.s.sync_discounts()["changes"], [])

    def test_models_outside_the_picker_announce_only_new_discounts(self):
        alert = self.s.discount_alert_models()
        self.assertNotIn("p-h3", alert)
        others = [k for k in self.s.discount_models() if k not in alert]
        base = {k: 10.0 for k in alert}
        # First check of models outside the picker: recorded quietly.
        self.s.save_config({**self.s.load_config(), "discount_changes": [], "discounts": base})
        self.assertEqual(self.s.sync_discounts()["changes"], [])
        self.assertEqual(self.s.get_discounts()["p-h3"], 10.0)
        # A new or bigger discount is announced; a smaller one is not.
        self.s.save_config({**self.s.load_config(), "discount_changes": [],
                            "discounts": {**base, "p-h3": 0.0, others[1]: 20.0}})
        changes = self.s.sync_discounts()["changes"]
        self.assertEqual(changes, [{"model": "p-h3", "label": self.s.MODELS["p-h3"]["label"], "from": 0.0, "to": 10.0,
                                    "in_picker": False}])
        self.s.dismiss_discount_changes()
        real = self.s.provider.quote_price

        def flaky(http, base_url, path, payload, key):
            if "/p-h3-image/" in path:
                raise self.s.WSError("no quote")
            return real(http, base_url, path, payload, key)
        self.s.provider.quote_price = flaky
        try:
            self.s.sync_discounts()  # a failed quote for a model outside the picker is not an error
        finally:
            self.s.provider.quote_price = real


class ProviderUpdateTests(Base):
    """fal's hourly new-model and daily price-drop checks, with fal's reads mocked."""

    def setUp(self):
        super().setUp()
        self.fal = next(m for m in self.s.CATALOG_PROVIDERS if m.KEY_NAME == "fal")
        cfg = self.s.load_config()
        cfg.pop("provider_prices", None)
        cfg.pop("provider_prices_checked", None)
        self.s.save_config({**cfg, "discount_changes": []})
        self.fal._prices.clear()

    def recent(self, *items):
        return lambda http, base, key: [{"id": i, "name": i.upper(), "type": "text-to-image", "date": d, "provider": "fal"}
                                        for i, d in items]

    def test_new_models_after_the_first_check_are_announced(self):
        with patch.object(self.fal, "recent_models", self.recent(("old", "2026-11-01"))):
            self.s.check_provider_new_models(self.fal, "b", "k")
        self.assertEqual(self.s.model_updates_state()["pending"], [])  # first check records quietly
        with patch.object(self.fal, "recent_models", self.recent(("new", "2026-11-07"), ("old", "2026-11-01"))):
            self.s.check_provider_new_models(self.fal, "b", "k")
            self.s.check_provider_new_models(self.fal, "b", "k")  # seen again: listed once
        self.assertEqual([m["id"] for m in self.s.model_updates_state()["pending"]], ["new"])
        self.s.dismiss_model_updates()
        with patch.object(self.fal, "recent_models", self.recent(("new", "2026-11-07"))):
            self.s.check_provider_new_models(self.fal, "b", "k")
        self.assertEqual(self.s.model_updates_state()["pending"], [])
        self.assertIn("fal", json.loads(self.s.MODEL_UPDATES_FILE.read_text()))

    def test_wavespeed_model_check_keeps_the_fal_record(self):
        with patch.object(self.fal, "recent_models", self.recent(("old", "2026-11-01"))):
            self.s.check_provider_new_models(self.fal, "b", "k")
        listing = {"code": 200, "data": [{"model_id": "vendor/x/text-to-image", "name": "X", "type": "text-to-image"}]}
        with patch.object(self.s, "http", side_effect=lambda *a, **k: (200, json.dumps(listing).encode())):
            self.s.check_model_updates()
        self.assertEqual(json.loads(self.s.MODEL_UPDATES_FILE.read_text())["fal"]["known"], ["old"])

    def test_prices_are_read_once_a_day_even_across_restarts_and_failures(self):
        reads = []

        def price(http, base, key, endpoints):
            reads.append(1)
            raise self.s.WSError("fal price check: Too Many Requests")
        with patch.object(self.s, "CATALOG_PROVIDERS", [self.fal]), \
                patch.object(self.s, "provider_connection", lambda mod: True), \
                patch.object(self.s, "provider_access", lambda mod: ("b", "k")), \
                patch.object(self.fal, "recent_models", self.recent()), \
                patch.object(self.fal, "live_unit_prices", price):
            self.s.check_provider_updates()
            self.s.check_provider_updates()   # an hour later, or after a restart: the saved time holds
            self.assertEqual(len(reads), 1)   # a refusal is not retried until the next day
            cfg = self.s.load_config()
            cfg["provider_prices_checked"]["fal"] -= self.s.PRICE_CHECK_INTERVAL
            self.s.save_config(cfg)
            self.s.check_provider_updates()
            self.assertEqual(len(reads), 2)

    def test_saved_prices_serve_quotes_after_a_restart(self):
        endpoint = self.s.provider_price_endpoints(self.fal)["fal-flux3-klein"]
        cfg = self.s.load_config()
        cfg["provider_prices"] = {"fal": {"fal-flux3-klein": {"price": 0.009, "unit": "image"}}}
        cfg["provider_prices_checked"] = {"fal": time.time()}
        self.s.save_config(cfg)
        self.assertFalse(self.s._price_check_due(self.fal))
        refuse = lambda *a, **k: self.fail("a saved price must not be read again")
        self.assertEqual(self.fal.live_unit_price(refuse, "b", "k", endpoint), (0.009, "image"))

    def test_venice_price_lists_serve_quotes_after_a_restart(self):
        venice = next(m for m in self.s.CATALOG_PROVIDERS if m.KEY_NAME == "venice")
        m = venice.MODELS["venice-chroma"]
        listed = {"data": [{"id": "chroma", "type": "image", "model_spec": {"pricing": {"generation": {"usd": .004}}}}]}
        cfg = self.s.load_config()
        cfg.pop("provider_price_lists", None)
        self.s.save_config(cfg)
        with patch.object(venice, "_model_list", {"fetched": 0.0, "models": {}}):
            reply = lambda *a, **k: (200, json.dumps(listed).encode())
            with patch.object(self.s, "http", reply):
                self.s.check_provider_price_drops(venice, "b", "k")   # the daily check saves the whole price lists
                self.s._price_checked(venice)
            self.assertEqual(self.s.load_config()["provider_price_lists"]["venice"], {"chroma": {"generation": .004}})
        with patch.object(venice, "_model_list", {"fetched": 0.0, "models": {}}):   # a restart: nothing read yet
            self.assertFalse(self.s._price_check_due(venice))
            refuse = lambda *a, **k: self.fail("saved price lists must not be read again")
            self.assertEqual(venice.estimate_cost(refuse, "b", "k", m, {}, 0, 1)["unit_list_usd"], .004)

    def test_price_drops_are_announced_and_rises_recorded_quietly(self):
        prices = {"blackforestlabs/flux-3/klein/text-to-image": 0.009}
        calls = []

        def price(http, base, key, endpoints):
            calls.append(list(endpoints))
            return {e: (prices.get(e, 0.05), "image") for e in calls[-1]}
        with patch.object(self.fal, "live_unit_prices", price):
            self.s.check_provider_price_drops(self.fal, "b", "k")  # first check records quietly
            self.assertEqual(self.s.discount_sync_state()["changes"], [])
            prices["blackforestlabs/flux-3/klein/text-to-image"] = 0.008
            prices["blackforestlabs/flux-3/text-to-image"] = 0.06
            self.s.check_provider_price_drops(self.fal, "b", "k")
            prices["blackforestlabs/flux-3/klein/text-to-image"] = 0.007
            self.s.check_provider_price_drops(self.fal, "b", "k")
        self.assertEqual(self.s.discount_sync_state()["changes"], [
            {"model": "fal-flux3-klein", "label": "FLUX 3 Klein on fal", "provider": "fal",
             "from_price": 0.009, "to_price": 0.007, "unit": "image"}])
        self.assertEqual(len(calls), 3)   # one batched read per check, not one per model
        self.s.sync_discounts()  # WaveSpeed's discount check keeps fal's entries
        self.assertIn("fal-flux3-klein", [c["model"] for c in self.s.discount_sync_state()["changes"]])


class McpTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import mcp_server
        cls.m = mcp_server

    def call(self, name, **args):
        out = self.m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
        text = out["content"][0]["text"]
        return out.get("isError", False), (text if out.get("isError") else json.loads(text))

    def test_protocol_and_tool_list(self):
        init = self.m.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "mondocraft")
        self.assertIsNone(self.m.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = self.m.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertTrue({"mondocraft_generate", "mondocraft_remix", "mondocraft_get_draft", "mondocraft_estimate_cost"} <= names)
        by_name = {t["name"]: t for t in tools}
        self.assertIn("draft", by_name["mondocraft_generate"]["inputSchema"]["properties"]["ref_mode"]["enum"])
        self.assertIn("audio", by_name["mondocraft_list_prompts"]["inputSchema"]["properties"]["kind"]["enum"])
        self.assertIn("error", self.m.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"}))
        draft = self.m._params(dict(model="fal-kling45", prompt="", ref_mode="draft", duration=8,
                                    api_inputs={"draft_id": "abc"}))
        self.m._check(draft, self.m._model(dict(model="fal-kling45")))
        self.assertEqual(draft["ref_mode"], "draft")
        song = self.m._params(dict(model="ace-music-flash", prompt="a quiet piano", duration=5))
        with self.assertRaisesRegex(self.m.ToolError, "10-600"):
            self.m._check(song, self.m._model(dict(model="ace-music-flash")))

    def test_generate_requires_consent_cap_and_respects_it(self):
        MOCK["submits"].clear()
        err, text = self.call("mondocraft_generate", model="gpt2", prompt="x")
        self.assertTrue(err); self.assertIn("max_cost_usd", text)
        err, text = self.call("mondocraft_generate", model="gpt2", prompt="x", count=8, options={"quality": "high"}, resolution="4k", max_cost_usd=0.5)
        self.assertTrue(err); self.assertIn("exceeds", text)
        self.assertEqual(MOCK["submits"], [])  # nothing submitted when refused

    def test_generate_remix_and_draft(self):
        err, out = self.call("mondocraft_generate", model="gpt2", prompt="mcp cat", count=2, options={"quality": "low"}, max_cost_usd=0.1)
        self.assertFalse(err); self.assertEqual(out["status"], "done"); self.assertEqual(len(out["images"]), 2)
        self.assertAlmostEqual(out["estimate"]["total_list_usd"], 0.02)
        err, draft = self.call("mondocraft_get_draft", batch_id=out["batch_id"])
        self.assertEqual((draft["prompt"], draft["count"], draft["aspect"]), ("mcp cat", 2, "5:4"))
        MOCK["submits"].clear()
        err, rx = self.call("mondocraft_remix", batch_id=out["batch_id"], overrides={"prompt": "mcp dog", "count": 1},
                            use_result_as_reference=True, max_cost_usd=0.1)
        self.assertFalse(err, rx); self.assertEqual(rx["status"], "done")
        path, body = MOCK["submits"][0]
        self.assertTrue(path.endswith("/edit")); self.assertEqual(body["prompt"], "mcp dog"); self.assertEqual(len(body["images"]), 1)

    def test_cap_must_be_finite_and_positive(self):
        for bad in (float("inf"), float("nan"), 0, -1, True, "lots"):
            MOCK["submits"].clear()
            err, text = self.call("mondocraft_generate", model="gpt2", prompt="x", max_cost_usd=bad)
            self.assertTrue(err, bad); self.assertEqual(MOCK["submits"], [], bad)

    def test_protocol_version_negotiation(self):
        mk = lambda v: self.m.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": v}})["result"]["protocolVersion"]
        self.assertEqual(mk("2024-11-05"), "2024-11-05")
        self.assertEqual(mk("1999-01-01"), self.m.SUPPORTED[0])

    def test_only_generated_images_or_urls_as_references(self):
        err, text = self.call("mondocraft_generate", model="gpt2", prompt="x", reference_images=["/etc/passwd"], max_cost_usd=1)
        self.assertTrue(err); self.assertIn("neither", text)

    def test_stdio_smoke(self):
        import subprocess
        req = "\n".join(json.dumps(m) for m in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})) + "\n"
        # The neutral Test workspace stands in for the main workspace's private files, so the subprocess never reads
        # the user's history: load_history alone outlasts this timeout on a large history.jsonl. Same switch as
        # tools/ui_check.js uses; the timeout itself stays as it is.
        neutral = Path(self.m.__file__).resolve().parent / "workspaces" / "test"
        env = {**os.environ, "MONDOCRAFT_DATA_FOLDER": str(neutral)}
        out = subprocess.run([sys.executable, str(Path(self.m.__file__)), ], input=req.replace("\\n", "\n"), capture_output=True, text=True, timeout=30, env=env)
        lines = [json.loads(x) for x in out.stdout.splitlines()]
        self.assertEqual([x["id"] for x in lines], [1, 2])


class RefTagTests(Base):
    """`@image N` tags: the same in every prompt, sent in each model's own wording."""
    U = VideoTests.U

    def test_unit_conversion(self):
        import ref_tags
        slots = ref_tags.sent_slots([{"url": "a", "slot": 0}, {"url": " ", "slot": 1}, {"file": "/x.png", "slot": 2}])
        self.assertEqual(slots, [0, 2])
        self.assertEqual(ref_tags.sent_slots([{"url": "a"}, {"url": "b"}, {"url": "c"}], limit=2), [0, 1])
        text = "@image 1 wears the hat from @Image3; @image1 again; mail me@image3.com; @images 2; @image 12x"
        self.assertEqual(ref_tags.tag_numbers(text), [1, 3])
        self.assertEqual(ref_tags.convert(text, "<<<image_{n}>>>", slots),
                         "<<<image_1>>> wears the hat from <<<image_2>>>; <<<image_1>>> again; mail me@image3.com; "
                         "@images 2; @image 12x")
        self.assertEqual(ref_tags.convert("@image 3 and @image 1", "<IMAGE_{i}>", slots), "<IMAGE_1> and <IMAGE_0>")
        self.assertEqual(ref_tags.missing_tags("@image 2 by @image 1", slots), [2])
        self.assertEqual(ref_tags.convert("@image 2", None, slots), "@image 2")   # no image: left as typed

    def test_every_model_has_a_template_with_a_position(self):
        for key, m in self.s.MODELS.items():
            self.assertRegex(m["ref_tag"], r"\{[ni]\}", key)
        self.assertEqual(self.s.MODELS["kling4"]["ref_tag"], "@Image{n}")
        self.assertEqual(self.s.MODELS["bfl-flux2-pro"]["ref_tag"], "image {n}")

    def test_image_model_receives_its_wording_and_history_keeps_the_tags(self):
        prompt = "the cat from @image 3 on the sofa from @image 1"
        b = self.gen(model="minimax-h3", prompt=prompt, options={}, format="png", aspect="1:1",
                     refs=[{"url": self.U[0], "slot": 0}, {"url": self.U[2], "slot": 2}])
        body = MOCK["submits"][-1][1]
        self.assertEqual(body["prompt"], "the cat from <Picture 2> on the sofa from <Picture 1>")
        self.assertEqual(b["prompt"], prompt)
        self.assertEqual(self.s.draft_of(b)["prompt"], prompt)
        entry = json.loads(self.s.HISTORY.read_text().splitlines()[-1])
        self.assertEqual(entry["prompt"], prompt)

    def test_video_reference_mode_counts_from_zero_where_the_model_does(self):
        _, (_, body) = VideoTests.vid(self, "grok15", self.U[:2], prompt="@image 2 waves at @image 1", ref_mode="refs")
        self.assertEqual(body["prompt"], "<IMAGE_1> waves at <IMAGE_0>")
        _, (_, body) = VideoTests.vid(self, "seedance25", self.U[:1], prompt="@image 1 dances")
        self.assertEqual(body["prompt"], "@Image 1 dances")

    def test_tag_without_an_image_is_refused_before_anything_is_sent(self):
        with self.assertRaisesRegex(ValueError, r"@image 2 and @image 4, but reference slots 2 and 4 have no image"):
            self.s.start_batch(dict(model="gpt2", prompt="@image 1, @image 2 and @image 4", aspect="5:4", resolution="1k",
                                    format="png", options={"quality": "low"}, count=1, refs=[{"url": self.U[0], "slot": 0}]))
        with self.assertRaisesRegex(ValueError, r"reference slot 1 has no image\."):
            self.s.start_batch(dict(model="gpt2", prompt="like @image 1", aspect="5:4", resolution="1k",
                                    format="png", options={"quality": "low"}, count=1, refs=[]))
        self.assertEqual(MOCK["submits"], [])

    def test_mcp_references_without_slots_follow_list_order(self):
        p = dict(model="happyhorse11", prompt="@image 2 meets @image 1", refs=[{"url": self.U[0]}, {"url": self.U[1]}])
        self.assertEqual(self.s.sent_prompt(p), "[Image 2] meets [Image 1]")


def tearDownModule():
    if hasattr(Base, "srv"):
        Base.srv.shutdown()
        Base.srv.server_close()


class NetworkAccessTests(Base):
    """Options → Network access: other devices pair with a code; this computer needs none. No network leaves the machine:
    requests use separate explicitly labelled local HTTP and verified LAN TLS listeners on loopback."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import lan_tls, network_boundary, ssl
        cls.local_app = cls.s.local_server(("127.0.0.1", 0), cls.s.Handler)
        identity = lan_tls.prepare(cls.tmp / "test-tls", {"127.0.0.1", "192.168.1.20"})
        cls.ca = cls.tmp / "test-ca.crt"
        cls.ca.write_bytes(identity.ca_pem)
        cls.app = network_boundary.configure(lan_tls.TLSServer(("127.0.0.1", 0), cls.s.Handler,
            lan_tls.context_from_identity(cls.tmp / "test-tls", identity)), "lan", "https", {"127.0.0.1", "192.168.1.20"})
        for srv in (cls.app, cls.local_app):
            threading.Thread(target=srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for srv in (cls.app, cls.local_app):
            srv.shutdown()
            srv.server_close()

    def setUp(self):
        super().setUp()
        cfg = self.s.load_config()
        cfg.update(lan_access=True, lan_devices=[])
        self.s.save_config(cfg)
        self.s.pairing_code(new=True)

    def tearDown(self):
        cfg = self.s.load_config()
        cfg.update(lan_access=False, lan_devices=[])
        self.s.save_config(cfg)

    def call(self, path, body=None, cookie="", host=None, remote=True):
        import http.client
        import ssl
        srv = self.app if remote else self.local_app
        conn = (http.client.HTTPSConnection("127.0.0.1", srv.server_port, timeout=10,
                    context=ssl.create_default_context(cafile=str(self.ca))) if remote else
                http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10))
        headers = {"Host": host or f"{'192.168.1.20' if remote else '127.0.0.1'}:{srv.server_port}",
                   "User-Agent": "Mozilla/5.0 (iPhone) Safari/604.1"}
        if cookie:
            headers["Cookie"] = cookie
        conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, headers)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, (json.loads(data) if r.getheader("Content-Type", "").startswith("application/json") else data), r

    def test_another_device_needs_the_code_then_its_cookie(self):
        self.assertEqual(self.call("/")[0], 200)  # the page loads so it can ask for the code
        status, body, _ = self.call("/api/state")
        self.assertEqual((status, body["pair"]), (401, True))
        self.assertIn("choices", body["language"])
        self.assertEqual(self.call("/api/pair", {"code": "wrong"})[0], 403)
        code = self.s.pairing_code()
        status, body, r = self.call("/api/pair", {"code": code})
        self.assertEqual(status, 200)
        cookie = r.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotEqual(self.s.pairing_code(), code)  # each code pairs one device
        token = cookie.split(";")[0]
        status, body, _ = self.call("/api/state", cookie=token)
        self.assertEqual((status, body["client"]), (200, {"local": False}))
        devices = self.s.load_config()["lan_devices"]
        self.assertEqual([d["name"] for d in devices], ["iPhone · Safari"])
        self.assertNotIn(token.split("=", 1)[1], json.dumps(devices))  # only a hash of the token is saved
        self.s.remove_device(devices[0]["id"])
        self.assertEqual(self.call("/api/state", cookie=token)[0], 401)

    def test_wrong_codes_replace_the_code(self):
        code = self.s.pairing_code()
        for _ in range(self.s.PAIR_TRIES):
            self.call("/api/pair", {"code": "000000" if code != "000000" else "111111"})
        self.assertNotEqual(self.s.pairing_code(), code)
        self.assertEqual(self.call("/api/pair", {"code": code})[0], 403)

    def test_this_computer_needs_no_code_and_keeps_its_own_controls(self):
        status, body, _ = self.call("/api/state", host=f"127.0.0.1:{self.local_app.server_port}", remote=False)
        self.assertEqual((status, body["client"]), (200, {"local": True}))
        cookie = self.call("/api/pair", {"code": self.s.pairing_code()})[2].getheader("Set-Cookie").split(";")[0]
        self.assertEqual(self.call("/api/network", cookie=cookie)[0], 403)  # a paired device cannot pair others
        self.assertEqual(self.call("/api/browse-folder", {}, cookie=cookie)[0], 403)  # the dialog would open on the PC
        status, body, _ = self.call("/api/folders?path=" + str(self.tmp), cookie=cookie)
        self.assertEqual((status, body["path"]), (200, str(self.tmp)))

    def test_domain_names_and_network_access_off_are_refused(self):
        self.assertEqual(self.call("/api/state", host="evil.example:80", remote=False)[0], 403)  # DNS rebinding
        cfg = self.s.load_config()
        cfg["lan_access"] = False
        self.s.save_config(cfg)
        self.assertEqual(self.call("/api/state", host=f"192.168.1.5:{self.app.server_port}", remote=False)[0], 403)
        self.assertEqual(self.call("/", host=f"127.0.0.1:{self.app.server_port}")[0], 401)

    def test_device_names(self):
        label = self.s.device_label
        self.assertEqual(label("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36"), "Android · Chrome")
        self.assertEqual(label("Mozilla/5.0 (Windows NT 10.0; Win64) Gecko/20100101 Firefox/132.0"), "Windows · Firefox")
        self.assertEqual(label("Mozilla/5.0 (Macintosh) AppleWebKit Version/18.0 Safari/605.1.15"), "Mac · Safari")
        self.assertEqual(label(""), "Browser")

    def test_qr_code_is_an_svg_with_a_quiet_zone(self):
        svg = self.s.qr_svg("http://192.168.1.5:8765/?pair=123456")
        self.assertTrue(svg.startswith("<svg") and 'fill="#fff"' in svg and "M4,4h1" in svg)


class WindowsSetupTests(Base):
    """WSL: the Windows port forward and firewall rule (Hyper-V rule under mirrored networking). Mocked: Windows is not touched."""

    NETSH = ("proxy Listen on ipv4:             Connect to ipv4:\nproxy\nproxy Address         Port        Address         Port\n"
             "proxy --------------- ----------  --------------- ----------\n")

    def test_port_forwards_reads_netsh_rows_for_the_port(self):
        out = ("Address         Port        Address         Port\n--------------- ----------  --------------- ----------\n"
               "192.168.1.5     8765        172.18.0.2      8765\n0.0.0.0         3000        172.18.0.2      3000\n"
               "10.0.0.4        8765        172.18.0.9      22\n")
        self.assertEqual(self.s.port_forwards(out, 8765), [("192.168.1.5", "172.18.0.2")])
        self.assertEqual(self.s.port_forwards("", 8765), [])

    def test_forward_script_replaces_old_forwards_and_opens_the_port(self):
        script = self.s.forward_script(8765, "192.168.1.5", "172.18.0.3", [("192.168.1.5", "172.18.0.2")])
        self.assertIn('Only the stored four-tuple', script)
        self.assertIn('if ($rows -contains $tuple)', script)
        self.assertNotIn("Where-Object Name -like", script)
        self.assertIn("portproxy add v4tov4 listenport=8765 listenaddress=192.168.1.5 connectport=8765 connectaddress=172.18.0.3", script)
        self.assertIn("New-NetFirewallRule -Name 'Mondocraft-8765'", script)
        self.assertIn("-Profile Private,Domain", script)
        self.assertNotIn("wslconfig", script.lower())
        self.assertIn("unowned port forward", script)

    def test_firewall_rule_covers_the_port_for_wsl_on_private_networks(self):
        script = self.s.firewall_script(8765)
        self.assertIn("-Name 'Mondocraft-8765'", script)
        self.assertIn("-LocalPorts 8765", script)
        self.assertIn(self.s.WSL_VM_CREATOR, script)
        self.assertIn("-Profiles Private,Domain", script)

    def _windows(self, mode, ps):
        import subprocess
        return (patch.object(self.s, "_is_wsl", return_value=True), patch.object(self.s, "_powershell", side_effect=ps),
                patch.object(self.s, "lan_address", return_value="172.18.0.3"),
                patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, mode + "\n", "")))

    def test_native_and_mirrored_https_setup_never_forward_local_control(self):
        import subprocess
        ps = lambda *a, **k: subprocess.CompletedProcess([], 0, 'rule\nhvrule\naddress=192.168.1.5\n', '')
        for mode in ('native', 'mirrored'):
            with patch.object(self.s, '_is_wsl', return_value=mode != 'native'), \
                    patch.object(sys, 'platform', 'win32' if mode == 'native' else 'linux'), \
                    patch.object(self.s, '_powershell', side_effect=ps), \
                    patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, mode, '')):
                state = self.s.windows_setup_state(9443, refresh=True)
                self.assertEqual(state['mode'], mode)
                self.assertTrue(state['forward'])
                self.assertTrue(state['firewall'])
                self.s.set_up_windows(9443)
            script = self.s.firewall_script(9443, native=mode == 'native')
            self.assertNotIn('portproxy add', script)
            self.assertNotIn('8765', script)
            self.assertNotIn("Where-Object Name -like", script)
            self.assertIn('-LocalPort' if mode == 'native' else '-LocalPorts', script)
        self.s._windows_state.clear()

    def test_forward_migration_requires_exact_ownership_and_refuses_conflicts(self):
        script = self.s.forward_script(9443, '192.168.1.5', '172.18.0.3', [('10.0.0.99', '172.18.0.99')])
        self.assertNotIn('10.0.0.99', script)
        self.assertIn('if ($rows -contains $tuple)', script)
        self.assertIn('Mondocraft TLS v1;192.168.1.5;9443;172.18.0.3;9443', script)
        self.assertIn('An unowned port forward', script)
        self.assertIn('$r.DisplayName', script)
        self.assertIn('$r.Direction', script)
        self.assertIn('$r.Action', script)
        self.assertIn('$a.LocalAddress', script)
        self.assertIn('$app.Program', script)
        self.assertIn('$svc.Service', script)

    def test_state_follows_wsls_address(self):
        import subprocess
        rows = {"now": "proxy 192.168.1.5     8765        172.18.0.3      8765\n",
                "old": "proxy 192.168.1.5     8765        172.18.0.2      8765\n", "none": ""}
        for case, forward, stale in (("now", True, False), ("old", False, True), ("none", False, False)):
            ps = lambda script, timeout=60: subprocess.CompletedProcess([], 0, "rule\naddress=192.168.1.5\n" + self.NETSH + rows[case], "")
            a, b, c, d = self._windows("nat", ps)
            with a, b, c, d:
                state = self.s.windows_setup_state(8765, refresh=True)
            self.assertEqual((state["mode"], state["address"], state["forward"], state["stale"], state["firewall"]),
                             ("nat", "192.168.1.5", forward, stale, True), case)

    def test_set_up_windows_adds_the_forward_through_the_admin_prompt(self):
        import subprocess
        calls = []
        def ps(script, timeout=60):
            calls.append(script)
            done = any("-Verb RunAs" in c for c in calls)
            return subprocess.CompletedProcess([], 0, ("rule\n" if done else "") + "address=192.168.1.5\n" + self.NETSH
                                               + ("proxy 192.168.1.5     8765        172.18.0.3      8765\n" if done else ""), "")
        a, b, c, d = self._windows("nat", ps)
        with a, b, c, d:
            state = self.s.set_up_windows(8765)
        elevated = next(x for x in calls if "-Verb RunAs" in x)
        script = base64.b64decode(elevated.split("'-EncodedCommand','")[1].split("'")[0]).decode("utf-16-le")
        self.assertIn("connectaddress=172.18.0.3", script)
        self.assertEqual((state["forward"], state["firewall"]), (True, True))

    def test_set_up_windows_says_so_when_the_prompt_was_declined(self):
        import subprocess
        ps = lambda script, timeout=60: subprocess.CompletedProcess([], 0, "address=192.168.1.5\n", "")
        a, b, c, d = self._windows("nat", ps)
        with a, b, c, d, self.assertRaises(ValueError):
            self.s.set_up_windows(8765)

    def test_network_state_gives_windows_address_once_the_forward_works(self):
        import subprocess
        self.s.save_config({"download_dir": str(self.tmp / "dl"), "lan_access": True})
        from types import SimpleNamespace
        port = 9443
        try:
            for done in (False, True):
                out = ("rule\n" if done else "") + "address=192.168.1.5\n" + self.NETSH \
                    + (f"proxy 192.168.1.5     {port}        172.18.0.3      {port}\n" if done else "")
                ps = lambda script, timeout=60: subprocess.CompletedProcess([], 0, out, "")
                self.s._windows_state.clear()
                a, b, c, d = self._windows("nat", ps)
                with a, b, c, d, patch.dict(self.s.LISTENER, tls=SimpleNamespace(server_port=port),
                                           hosts={"192.168.1.5", "127.0.0.1"}, identity=None):
                    st = self.s.network_state()
                self.assertEqual(st["url"], f"https://192.168.1.5:{port}" if done else "")
                self.assertNotIn("old", st["windows"])
        finally:
            self.s._windows_state.clear()
            self.s.save_config({"download_dir": str(self.tmp / "dl")})


if __name__ == "__main__":
    unittest.main()


class ProviderSetupTests(Base):
    """Options → API keys: one row per provider module; pasting a key makes that provider's models usable."""

    def setUp(self):
        super().setUp()
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        self.s.save_config({"download_dir": str(self.tmp / "dl")})
        bfl = self.s.PROVIDERS["bfl"]
        for p in (patch.object(bfl, "API_HOSTS", ("127.0.0.1",)),
                  patch.object(bfl, "BASE", f"http://127.0.0.1:{Base.srv.server_port}"),
                  patch.object(self.s, "KEYFILE", self.tmp / "secrets" / "wavespeed.enc"),
                  patch.object(self.s, "AUTOFILE", self.tmp / "secrets" / "wavespeed.auto"),
                  patch.object(self.s, "MACHINE_KEY", self.tmp / "secrets" / "machine.key"),
                  patch.object(self.s, "_session_key", None)):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.s.API_CONNECTIONS.unlink(missing_ok=True)
        self.s.save_config({"download_dir": str(self.tmp / "dl")})

    def test_providers_come_from_the_modules_present(self):
        import providers
        names = [m.KEY_NAME for m in providers.discover()]
        self.assertEqual(sorted(names), sorted(self.s.PROVIDERS))
        self.assertEqual(list(self.s.PROVIDERS)[0], "wavespeed")
        self.assertEqual([m.KEY_NAME for m in self.s.CREDIT_PROVIDERS], ["bfl"])
        rows = {r["name"]: r for r in self.s.provider_setup()}
        self.assertEqual(set(rows), set(names))
        self.assertEqual(rows["bfl"]["models"], sum(m["provider"] == "bfl" for m in self.s.MODELS.values()))
        self.assertEqual(rows["bfl"]["key"], "missing")

    def test_pasted_bfl_key_is_saved_checked_and_its_models_shown(self):
        r = self.s.save_provider_key("bfl", "  bfl-key  ")
        self.assertEqual(MOCK["credits_key"], "bfl-key")
        self.assertEqual(r["credits"], 250.0)
        self.assertEqual(r["balance_usd"], 2.5)
        bfl_models = [k for k, m in self.s.MODELS.items() if m["provider"] == "bfl"]
        self.assertEqual(r["added_models"], bfl_models)
        self.assertTrue(set(bfl_models) <= set(self.s.visible_models()))
        self.assertEqual({r["name"]: r["key"] for r in self.s.provider_setup()}["bfl"], "ready")
        self.assertEqual(self.s.provider_access(self.s.PROVIDERS["bfl"])[1], "bfl-key")
        # A second paste replaces the key and leaves the picker alone.
        self.assertEqual(self.s.save_provider_key("bfl", "new-key")["added_models"], [])
        self.assertEqual(len(self.s.list_api_connections()), 1)
        self.assertEqual(self.s.provider_access(self.s.PROVIDERS["bfl"])[1], "new-key")
        self.s.remove_provider_key("bfl")
        self.assertEqual(self.s.list_api_connections(), [])

    def test_rejected_key_is_saved_and_the_failure_reported(self):
        MOCK.update(credits_status=403, credits_payload={"detail": "Not authenticated"})
        r = self.s.save_provider_key("bfl", "bad")
        self.assertEqual(r["check_error"], "Balance check failed: Not authenticated")

    def test_pasted_wavespeed_key_needs_no_passphrase(self):
        self.s.store_key("old-key", "pass1234")
        r = self.s.save_provider_key("wavespeed", "ws-key")
        self.assertEqual(r["balance_usd"], 50.25)
        self.assertFalse(self.s.KEYFILE.exists())  # the passphrase copy held the old key
        self.assertTrue(self.s.remembered())
        self.assertEqual(self.s.get_key(), "ws-key")
        self.s._session_key = None
        self.s.auto_unlock()  # as at the next start
        self.assertEqual(self.s._session_key, "ws-key")

    def test_bad_input_is_refused(self):
        for name, key in (("nope", "k"), ("bfl", ""), ("bfl", "two words")):
            with self.assertRaises(ValueError):
                self.s.save_provider_key(name, key)

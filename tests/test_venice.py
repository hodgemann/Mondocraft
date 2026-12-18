"""Venice adapter protocol tests; no network or paid model calls.

Run: .venv/bin/python -m unittest discover -s tests -p test_venice.py
"""
import base64
import gzip
import json
import time
import unittest

from providers import ProviderError
from providers import venice


def reply(status=200, body=b"", headers=None):
    """A fake http whose answer is fixed; it records each call and fills response_headers like the real helper."""
    calls = []

    def http(method, url, **kwargs):
        calls.append(dict(kwargs, method=method, url=url))
        if kwargs.get("response_headers") is not None:
            kwargs["response_headers"].update(headers or {})
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()
    http.calls = calls
    return http


PNG = b"\x89PNG\r\n\x1a\nimage-bytes"


class VeniceImageCatalogTests(unittest.TestCase):
    def test_generate_and_edit_models_share_one_entry(self):
        m = venice.MODELS["venice-gpt-image-2"]
        self.assertEqual((m["label"], m["provider"], m["kind"]), ("GPT Image 2 on Venice", "venice", "image"))
        self.assertEqual((m["endpoint"], m["edit_endpoint"]), ("gpt-image-2", "gpt-image-2-edit"))
        self.assertEqual(m["max_refs"], m["venice"]["edit"]["constraints"]["maxInputImages"])
        self.assertNotIn("auto", m["aspects_edit"])   # Venice lists no auto for this edit model
        self.assertEqual([o["key"] for o in m["options"]], ["quality", "safe_mode"])
        self.assertFalse(m["seed"])   # GPT Image ignores seed
        self.assertFalse(m["needs_image"])
        self.assertTrue(m["remote_price"])
        self.assertFalse(m.get("default_visible"))

    def test_edit_limits_follow_venice_rules_without_max_input_images(self):
        def limit(constraints):
            return venice._edit_limit({"constraints": constraints})
        self.assertEqual(limit({"maxInputImages": 14, "combineImages": True}), 14)
        self.assertEqual(limit({"combineImages": True}), 3)
        self.assertEqual(limit({"combineImages": False}), 1)

    def test_edit_only_and_pixel_sized_models(self):
        edit = venice.MODELS["venice-firered-image-edit"]
        self.assertEqual((edit["label"], edit["needs_image"], edit["default_aspect"]), ("FireRed Edit on Venice", True, "auto"))
        pixels = venice.MODELS["venice-z-image-turbo"]
        self.assertEqual((pixels["aspects"], pixels["resolutions"], pixels["max_refs"]), (venice.PIXEL_ASPECTS, [], 0))
        self.assertTrue(pixels["seed"])
        self.assertTrue(venice.MODELS["venice-lustify-v8"]["negative"])
        self.assertFalse(pixels["negative"])

    def test_every_catalog_model_builds_requests_and_prices(self):
        venice._model_list.update(fetched=time.time(), models={})   # quotes read the catalog's prices
        for key, m in venice.MODELS.items():
            if m["kind"] != "image":
                continue
            p = dict(model=key, prompt="A ceramic bowl", options={})
            uses = ([] if m["needs_image"] else [0]) + ([1, m["max_refs"]] if m["max_refs"] else [])
            for n in uses:
                with self.subTest(key=key, refs=n):
                    path, body = venice.build_payload(p, ["https://example.com/ref.png"] * n, 0, venice.MODELS)
                    self.assertEqual((path, body.get("model") or body.get("modelId")),
                                     ("image/multi-edit", m["edit_endpoint"]) if n else ("image/generate", m["endpoint"]))
                    quote = venice.estimate_cost(None, "", "", m, p, n, 2)
                    self.assertGreater(quote["unit_list_usd"], 0)
                    self.assertEqual(quote["total_list_usd"], round(quote["unit_list_usd"] * 2, 6))


class VeniceImagePayloadTests(unittest.TestCase):
    def test_generate_states_every_choice(self):
        p = dict(model="venice-gpt-image-2", prompt=" A bowl ", aspect="16:9", resolution="2K", format="webp",
                 options={"quality": "medium", "safe_mode": True}, seed=5)
        self.assertEqual(venice.build_payload(p, [], 1, venice.MODELS), ("image/generate", {
            "model": "gpt-image-2", "prompt": "A bowl", "format": "webp", "safe_mode": True, "hide_watermark": True,
            "return_binary": True, "aspect_ratio": "16:9", "resolution": "2K", "quality": "medium"}))

    def test_content_filter_starts_off(self):
        _, body = venice.build_payload(dict(model="venice-nano-banana-3", prompt="A bowl"), [], 0, venice.MODELS)
        self.assertIs(body["safe_mode"], False)
        self.assertEqual((body["aspect_ratio"], body["resolution"]), ("1:1", "1K"))

    def test_reference_priority_follows_the_makers(self):
        prime = {k: m["priority_refs"] for k, m in venice.MODELS.items() if m.get("priority_refs")}
        self.assertEqual(prime, {"venice-nano-banana-pro": 6, "venice-nano-banana-3": 10})

    def test_pixel_sized_models_send_width_and_height(self):
        p = dict(model="venice-z-image-turbo", prompt="A bowl", aspect="16:9", seed="41", negative="blur")
        _, body = venice.build_payload(p, [], 1, venice.MODELS)
        self.assertEqual((body["width"], body["height"], body["seed"]), (1280, 720, 42))
        self.assertNotIn("aspect_ratio", body)
        self.assertNotIn("negative_prompt", body)   # Z-Image Turbo ignores it
        for aspect in venice.PIXEL_ASPECTS:
            w, h = venice.pixel_size(aspect, 8)
            self.assertTrue(w <= 1280 and h <= 1280 and w % 8 == 0 and h % 8 == 0, aspect)
        self.assertEqual(venice.pixel_size("1:1", 8), (1280, 1280))   # the largest size Venice accepts
        self.assertEqual(venice.pixel_size("2:3", 8), (848, 1280))
        _, body = venice.build_payload(dict(p, model="venice-lustify-v8"), [], 0, venice.MODELS)
        self.assertEqual(body["negative_prompt"], "blur")

    def test_seed_outside_venice_range_is_refused(self):
        p = dict(model="venice-z-image-turbo", prompt="A bowl", seed=999_999_999)
        with self.assertRaisesRegex(ProviderError, "seeds from"):
            venice.build_payload(p, [], 1, venice.MODELS)

    def test_reference_images_go_to_multi_edit(self):
        refs = ["https://example.com/a.png", "aW1hZ2U="]
        p = dict(model="venice-nano-banana-3", prompt="Put image 2 in image 1", aspect="auto", resolution="2K", options={})
        self.assertEqual(venice.build_payload(p, refs, 3, venice.MODELS), ("image/multi-edit", {
            "modelId": "nano-banana-3-edit", "prompt": "Put image 2 in image 1", "images": refs, "output_format": "png",
            "safe_mode": False, "resolution": "2K"}))
        _, body = venice.build_payload(dict(p, aspect="16:9"), refs, 0, venice.MODELS)
        self.assertEqual(body["aspect_ratio"], "16:9")

    def test_edit_falls_back_to_the_edit_models_own_choices(self):
        m = venice.MODELS["venice-qwen-image-3-pro"]
        edit = m["venice"]["edit"]["constraints"]
        p = dict(model="venice-qwen-image-3-pro", prompt="Recolor", aspect="auto", resolution="2K", options={})
        _, body = venice.build_payload(p, ["https://example.com/a.png"], 0, venice.MODELS)
        self.assertEqual(body["resolution"], "2K" if "2K" in edit.get("resolutions", []) else edit.get("defaultResolution"))
        with self.assertRaisesRegex(ProviderError, "at most 3"):
            venice.build_payload(p, ["https://example.com/a.png"] * 4, 0, venice.MODELS)

    def test_refusals_before_any_request(self):
        with self.assertRaisesRegex(ProviderError, "needs a source image"):
            venice.build_payload(dict(model="venice-firered-image-edit", prompt="Recolor"), [], 0, venice.MODELS)
        with self.assertRaisesRegex(ProviderError, "takes no reference images"):
            venice.build_payload(dict(model="venice-chroma", prompt="A bowl"), ["https://example.com/a.png"], 0, venice.MODELS)
        with self.assertRaisesRegex(ProviderError, "aspect ratio"):
            venice.build_payload(dict(model="venice-gpt-image-2", prompt="A bowl", aspect="auto"),
                                 ["https://example.com/a.png"], 0, venice.MODELS)
        with self.assertRaisesRegex(ProviderError, "needs a prompt"):
            venice.build_payload(dict(model="venice-chroma", prompt=" "), [], 0, venice.MODELS)


class VeniceImageJobTests(unittest.TestCase):
    def setUp(self):
        venice._results.clear()

    def test_image_is_kept_until_the_download_takes_it(self):
        http = reply(200, PNG, {"content-type": "image/png", "x-venice-is-content-violation": "false"})
        rid = venice.submit(http, "https://api.venice.ai/api/v1", "image/generate", {"model": "chroma"}, "secret")
        self.assertEqual((http.calls[0]["url"], http.calls[0]["key"]), ("https://api.venice.ai/api/v1/image/generate", "secret"))
        state, outputs = venice.poll(http, "", rid, "secret")
        self.assertEqual((state, outputs), ("completed", [f"venice:{rid}/0.png"]))
        self.assertEqual(venice.fetch_output(http, "", outputs[0], "secret"), (200, PNG))
        # kept until it expires, so a download that could not be saved can be retried
        self.assertEqual(venice.fetch_output(http, "", outputs[0], "secret"), (200, PNG))
        venice._keep("image-later", [[PNG, ".png"]], time.time() + venice.KEEP_RESULTS + 1)
        self.assertNotIn(rid, venice._results)
        for read in (lambda: venice.fetch_output(http, "", outputs[0], "secret"), lambda: venice.poll(http, "", rid, "secret")):
            with self.assertRaisesRegex(ProviderError, "no longer held") as err:
                read()
            self.assertTrue(err.exception.resubmit)   # a retry submits a new request
            self.assertFalse(err.exception.rejected)

    def test_the_bytes_decide_the_extension(self):
        webp = b"RIFF\x00\x00\x00\x00WEBPdata"
        rid = venice.submit(reply(200, webp, {"content-type": "image/png"}), "", "image/multi-edit", {}, "k")
        self.assertTrue(venice.poll(None, "", rid, "k")[1][0].endswith("/0.webp"))
        rid = venice.submit(reply(200, b"\xff\xd8jpeg", {}), "", "image/generate", {}, "k")
        self.assertTrue(venice.poll(None, "", rid, "k")[1][0].endswith("/0.jpg"))

    def test_hosted_results_are_downloaded_without_the_key(self):
        http = reply(200, b"video")
        self.assertEqual(venice.fetch_output(http, "base", "https://cdn.example/v.mp4", "secret", timeout=900), (200, b"video"))
        self.assertEqual(http.calls, [dict(method="GET", url="https://cdn.example/v.mp4", timeout=900)])

    def test_blocked_image_is_a_prompt_rejection(self):
        http = reply(200, PNG, {"x-venice-is-content-violation": "true"})
        with self.assertRaises(ProviderError) as err:
            venice.submit(http, "", "image/generate", {}, "k")
        self.assertTrue(err.exception.rejected)
        self.assertEqual(venice._results, {})

    def test_refusals_say_why_and_only_bad_requests_count_against_the_prompt(self):
        cases = {400: ("Prompt is too long", True), 422: ("violates the content policy", True),
                 401: ("rejected the API key", False), 402: ("Insufficient USD or Diem balance", False),
                 403: ("refused this model", False), 429: ("too many requests", False), 503: ("HTTP 503", False)}
        for status, (message, rejected) in cases.items():
            body = {"error": "Insufficient USD or Diem balance" if status == 402 else
                    "Your prompt violates the content policy" if status == 422 else "Prompt is too long"}
            with self.subTest(status=status), self.assertRaises(ProviderError) as err:
                venice.submit(reply(status, body), "", "image/generate", {}, "k")
            self.assertIn(message, str(err.exception))
            self.assertEqual(err.exception.rejected, rejected)

    def test_unread_images_are_dropped_after_a_while(self):
        venice._results["image-old"] = {"outputs": [[PNG, ".png"]], "time": time.time() - venice.KEEP_RESULTS - 1}
        venice.submit(reply(200, PNG), "", "image/generate", {}, "k")
        self.assertNotIn("image-old", venice._results)


class VenicePriceTests(unittest.TestCase):
    PRICES = {"quality": {"1K": {"low": .02, "high": .26}}, "resolutions": {"1K": .27},
              "inputImages": {"included": 1, "additional": .0092}}

    def setUp(self):
        venice._model_list.update(fetched=0.0, models={})

    def test_price_rules(self):
        self.assertEqual(venice.image_price(self.PRICES, "1K", "low"), .02)
        self.assertEqual(venice.image_price(self.PRICES, "1K", None), .27)
        self.assertEqual(venice.image_price(self.PRICES, "1K", "high", 3), .2784)
        self.assertEqual(venice.image_price({"generation": .01}, None, None), .01)
        self.assertEqual(venice.image_price({"inpaint": .04, "inputImages": {"included": 0, "additional": .00345}},
                                            None, None, 1), .04345)
        with self.assertRaisesRegex(ProviderError, "no price for 4K"):
            venice.image_price({"resolutions": {"1K": .1}}, "4K", None)

    def test_quotes_use_the_model_list_read_within_a_day(self):
        m = venice.MODELS["venice-gpt-image-2"]
        listed = {"data": [{"id": "gpt-image-2", "type": "image", "model_spec": {"pricing": {
            "quality": {"1K": {"low": {"usd": .5, "diem": .5}, "medium": {"usd": .6}, "high": {"usd": .7}}},
            "resolutions": {"1K": {"usd": .8}}}}}]}
        http = reply(200, listed)
        p = dict(resolution="1K", options={"quality": "low"})
        self.assertEqual(venice.estimate_cost(http, "https://api.venice.ai/api/v1", "k", m, p, 0, 1)["unit_list_usd"], .5)
        self.assertEqual(venice.estimate_cost(http, "https://api.venice.ai/api/v1", "k", m, p, 0, 1)["unit_list_usd"], .5)
        self.assertEqual([(c["url"], c.get("key")) for c in http.calls], [("https://api.venice.ai/api/v1/models?type=all", None)])

    def test_quotes_fall_back_to_the_catalog_and_wait_before_reading_again(self):
        m = venice.MODELS["venice-chroma"]
        http = reply(503, b"down")
        price = m["venice"]["generate"]["pricing"]["generation"]
        self.assertEqual(venice.estimate_cost(http, "", "k", m, {}, 0, 1)["unit_list_usd"], price)
        self.assertEqual(venice.estimate_cost(http, "", "k", m, {}, 0, 1)["unit_list_usd"], price)
        self.assertEqual(len(http.calls), 1)

    def test_quote_refuses_impossible_reference_counts(self):
        with self.assertRaisesRegex(ValueError, "at most"):
            venice.estimate_cost(None, "", "", venice.MODELS["venice-chroma"], {}, 1, 1)
        with self.assertRaisesRegex(ValueError, "source image"):
            venice.estimate_cost(None, "", "", venice.MODELS["venice-firered-image-edit"], {}, 0, 1)

    def test_saved_price_lists_seed_quotes_without_a_read(self):
        listed = {"data": [{"id": "chroma", "type": "image", "model_spec": {"pricing": {"generation": {"usd": .004}}}},
                           {"id": "not-offered", "type": "image", "model_spec": {"pricing": {"generation": {"usd": 1}}}}]}
        venice._read_model_list(reply(200, listed), "")
        saved = venice.price_lists()
        self.assertEqual(saved, {"chroma": {"generation": .004}})   # only the models Mondocraft offers
        venice._model_list.update(fetched=0.0, models={})   # a restart
        venice.remember_prices({}, time.time() - 3600, lists=json.loads(json.dumps(saved)))
        refuse = lambda *a, **k: self.fail("saved price lists must not be read again")
        m = venice.MODELS["venice-chroma"]
        self.assertEqual(venice.estimate_cost(refuse, "", "k", m, {}, 0, 1)["unit_list_usd"], .004)
        venice.remember_prices({}, time.time() - 7200, lists={"chroma": {"generation": 9}})   # older: ignored
        self.assertEqual(venice.estimate_cost(refuse, "", "k", m, {}, 0, 1)["unit_list_usd"], .004)
        venice.remember_prices({}, time.time())   # fal's two-argument call still works

    def test_daily_price_check_reports_default_prices(self):
        listed = {"data": [{"id": "chroma", "type": "image", "model_spec": {"pricing": {"generation": {"usd": .005}}}},
                           {"id": "firered-image-edit", "type": "inpaint", "model_spec": {"pricing": {"inpaint": {"usd": .03}}}}]}
        found = venice.live_unit_prices(reply(200, listed), "", "", {"m1": "chroma", "m2": "firered-image-edit"}.values())
        self.assertEqual(found, {"chroma": (.005, "image"), "firered-image-edit": (.03, "image")})


MP4 = b"\x00\x00\x00\x18ftypmp42video-bytes"
FRAME = "https://example.com/frame.png"


def replies(*answers):
    """A fake http that gives each answer in turn: (status, body, headers)."""
    calls, queue = [], list(answers)

    def http(method, url, **kwargs):
        calls.append(dict(kwargs, method=method, url=url))
        status, body, headers = queue.pop(0)
        if kwargs.get("response_headers") is not None:
            kwargs["response_headers"].update(headers)
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()
    http.calls = calls
    return http


class VeniceVideoCatalogTests(unittest.TestCase):
    def test_each_family_is_text_to_video_plus_a_first_frame(self):
        videos = {k: m for k, m in venice.MODELS.items() if m["kind"] == "video"}
        self.assertEqual(len(videos), 12)
        for key, m in videos.items():
            with self.subTest(key=key):
                text, frames = m["catalog_endpoints"]["text"], m["catalog_endpoints"]["frames"]
                self.assertTrue(text["id"].endswith(("text-to-video", "text-to-video-basic", "text-to-video-private")))
                self.assertEqual(frames["id"], m["venice"]["frames"]["id"])
                self.assertEqual(frames["required"], ["prompt", "image_url"])
                self.assertEqual((m["modes"], m["slots"]["frames"]), (["frames"], dict(kind="frames", field="image_url", max=1)))
                self.assertIn(m["default_duration"], frames["fields"]["duration"]["enum"] + text["fields"]["duration"]["enum"])
                self.assertEqual(m["label"][-10:], " on Venice")
                self.assertTrue(m["remote_price"])

    def test_frame_aspects_follow_the_frame_where_the_model_can(self):
        self.assertEqual(venice._frame_aspects({"aspect_ratios": []}), ["auto"])
        self.assertEqual(venice._frame_aspects({"aspect_ratios": ["adaptive", "16:9", "9:16"]}), ["auto", "16:9", "9:16"])
        self.assertEqual(venice._frame_aspects({"aspect_ratios": ["auto", "16:9"]}), ["auto", "16:9"])
        self.assertEqual(venice._frame_aspects({"aspect_ratios": ["16:9", "9:16"]}), ["16:9", "9:16"])

    def test_resolutions_sort_low_to_high_and_default_to_720p_or_the_lowest(self):
        self.assertEqual(sorted(["4k", "1080p", "720p", "480p"], key=venice._resolution_rank), ["480p", "720p", "1080p", "4k"])
        self.assertEqual(sorted(["1080p", "2k", "4k"], key=venice._resolution_rank), ["1080p", "2k", "4k"])
        self.assertEqual(venice._default_resolution(["480P", "768P", "1080P"]), "480P")
        self.assertEqual(venice._default_resolution(["1080p", "720p", "480p"]), "720p")
        self.assertEqual(venice._seconds(["5s", "10s", "Auto"]), [5, 10])

    def test_audio_switch_only_where_venice_takes_one(self):
        self.assertEqual([o["key"] for o in venice.MODELS["venice-wan-3-0"]["options"]], ["audio"])
        self.assertEqual(venice.MODELS["venice-kling-v4"]["options"], [])


class VeniceVideoPayloadTests(unittest.TestCase):
    def test_text_to_video_states_an_aspect_ratio(self):
        p = dict(model="venice-kling-v4", prompt=" A fox teapot steams ", duration="7.2", resolution="1080p", aspect="21:9")
        self.assertEqual(venice.build_payload(p, [], 0, venice.MODELS), ("video/queue", {
            "model": "kling-v4-text-to-video", "prompt": "A fox teapot steams", "duration": "8s", "resolution": "1080p",
            "aspect_ratio": "21:9"}))

    def test_first_frame_uses_the_image_to_video_model(self):
        p = dict(model="venice-kling-v4", prompt="It wakes up", aspect="auto")
        _, body = venice.build_payload(p, [FRAME], 0, venice.MODELS)
        self.assertEqual((body["model"], body["image_url"]), ("kling-v4-image-to-video", FRAME))
        self.assertNotIn("aspect_ratio", body)   # Venice refuses one from a model that lists none
        _, body = venice.build_payload(dict(p, model="venice-wan-3-0"), [FRAME], 0, venice.MODELS)
        self.assertEqual(body["aspect_ratio"], "adaptive")
        _, body = venice.build_payload(dict(p, model="venice-gemini-omni-flash-1-1", aspect="9:16"), [FRAME], 0, venice.MODELS)
        self.assertEqual(body["aspect_ratio"], "9:16")

    def test_local_frames_are_sent_as_data_urls(self):
        png = base64.b64encode(PNG).decode()
        _, body = venice.build_payload(dict(model="venice-veo3.1-fast", prompt="It wakes up"), [png], 0, venice.MODELS)
        self.assertEqual(body["image_url"], "data:image/png;base64," + png)
        with self.assertRaisesRegex(ProviderError, "PNG, JPEG or WebP"):
            venice.build_payload(dict(model="venice-veo3.1-fast", prompt="x"), [base64.b64encode(b"GIF89a").decode()], 0, venice.MODELS)

    def test_audio_choice_and_duration_snapping(self):
        p = dict(model="venice-wan-3-0", prompt="Rain", duration=12, options={"audio": False})
        _, body = venice.build_payload(p, [], 0, venice.MODELS)
        allowed = venice._seconds(venice.MODELS["venice-wan-3-0"]["venice"]["text"]["constraints"]["durations"])
        self.assertEqual(body["duration"], f"{min(allowed, key=lambda d: (abs(d - 12), d))}s")
        self.assertIs(body["audio"], False)
        _, body = venice.build_payload(dict(p, options={}), [], 0, venice.MODELS)
        self.assertIs(body["audio"], True)

    def test_refusals(self):
        with self.assertRaisesRegex(ProviderError, "one first-frame image"):
            venice.build_payload(dict(model="venice-kling-v4", prompt="x"), [FRAME, FRAME], 0, venice.MODELS)
        with self.assertRaisesRegex(ProviderError, "needs a prompt"):
            venice.build_payload(dict(model="venice-kling-v4", prompt=""), [], 0, venice.MODELS)
        with self.assertRaisesRegex(ProviderError, "aspect ratio"):
            venice.build_payload(dict(model="venice-kling-v4", prompt="x", aspect="4:3"), [], 0, venice.MODELS)


class VeniceVideoJobTests(unittest.TestCase):
    def setUp(self):
        venice._results.clear(); venice._downloads.clear(); venice._next_read.clear(); venice._quotes.clear()

    def queue(self, answer):
        return venice.submit(replies(answer), "https://api.venice.ai/api/v1", "video/queue",
                             {"model": "kling-v4-text-to-video", "prompt": "x"}, "secret")

    def test_finished_video_arrives_in_the_retrieve_body(self):
        rid = self.queue((200, {"model": "kling-v4-text-to-video", "queue_id": "4f6c-9a1b-77de"}, {}))
        self.assertEqual(rid, "video:kling-v4-text-to-video:4f6c-9a1b-77de")
        http = replies((200, {"status": "PROCESSING", "average_execution_time": 145000}, {"content-type": "application/json"}),
                       (200, MP4, {"content-type": "video/mp4"}))
        self.assertEqual(venice.poll(http, "https://api.venice.ai/api/v1", rid, "secret"), ("running", []))
        self.assertEqual(venice.poll(http, "https://api.venice.ai/api/v1", rid, "secret"), ("running", []))
        self.assertEqual(len(http.calls), 1)   # status reads are spaced out
        self.assertEqual((http.calls[0]["url"], http.calls[0]["body"]),
                         ("https://api.venice.ai/api/v1/video/retrieve", {"model": "kling-v4-text-to-video", "queue_id": "4f6c-9a1b-77de"}))
        venice._next_read[rid] = 0
        state, outputs = venice.poll(http, "https://api.venice.ai/api/v1", rid, "secret")
        self.assertEqual((state, outputs), ("completed", [f"venice:{rid}/0.mp4"]))
        self.assertEqual(venice.fetch_output(http, "", outputs[0], "secret"), (200, MP4))
        again = replies((200, MP4, {"content-type": "video/mp4"}))   # no longer held: Venice keeps it for a day
        self.assertEqual(venice.fetch_output(again, "https://api.venice.ai/api/v1", outputs[0], "secret", timeout=900), (200, MP4))
        self.assertEqual(again.calls[0]["url"], "https://api.venice.ai/api/v1/video/retrieve")

    def test_models_with_a_download_url_answer_retrieve_with_a_status(self):
        url = "https://downloads.example/v.mp4?sig=1"
        rid = self.queue((200, {"queue_id": "abcd-1234-ef", "download_url": url}, {}))
        http = replies((200, {"status": "COMPLETED"}, {"content-type": "application/json"}))
        self.assertEqual(venice.poll(http, "", rid, "secret"), ("completed", [url]))
        venice._downloads.clear()
        venice._next_read.clear()
        with self.assertRaisesRegex(ProviderError, "lost its download link"):
            venice.poll(replies((200, {"status": "COMPLETED"}, {})), "", rid, "secret")

    def test_busy_answers_wait_and_recorded_failures_end_the_job(self):
        rid = self.queue((200, {"queue_id": "abcd-1234-ef"}, {}))
        self.assertEqual(venice.poll(replies((503, b"busy", {})), "", rid, "k"), ("running", []))
        self.assertGreater(venice._next_read[rid] - time.time(), venice.VIDEO_READ_EVERY)
        policy = {"error": {"message": "Your prompt was rejected", "type": "provider_content_policy"},
                  "credits_refunded": True}
        failed = {"error": {"message": "Generation failed", "type": "internal_error"}, "credits_refunded": True}
        # (status, body, counts against the prompt, a retry submits a new request)
        for status, body, rejected, resubmit in ((422, policy, True, False), (404, policy, True, False),
                                                 (500, policy, True, False), (500, failed, False, True),
                                                 (404, failed, False, True), (401, policy, False, False)):
            venice._next_read.clear()
            with self.subTest(status=status, body=body["error"]["type"]), self.assertRaises(ProviderError) as err:
                venice.poll(replies((status, body, {})), "", rid, "k")
            self.assertEqual((err.exception.rejected, err.exception.resubmit), (rejected, resubmit))

    def test_queue_refusals(self):
        with self.assertRaisesRegex(ProviderError, "Insufficient"):
            self.queue((402, {"error": "Insufficient USD or Diem balance"}, {}))
        with self.assertRaisesRegex(ProviderError, "invalid video queue ID"):
            self.queue((200, {"queue_id": "../../etc"}, {}))

    def test_quotes_are_free_reads_reused_for_the_same_settings(self):
        m = venice.MODELS["venice-wan-3-0"]
        http = replies((200, {"quote": .55}, {}))
        p = dict(resolution="720p", duration=5, aspect="16:9", options={"audio": True})
        quote = venice.estimate_cost(http, "https://api.venice.ai/api/v1", "k", m, p, 0, 2)
        self.assertEqual((quote["unit_list_usd"], quote["total_list_usd"], quote["seconds"], quote["per_second_usd"]),
                         (.55, 1.1, 5, .11))
        self.assertEqual(http.calls[0]["body"], {"model": "wan-3-0-text-to-video", "duration": "5s", "resolution": "720p",
                                                 "aspect_ratio": "16:9", "audio": True})
        venice.estimate_cost(http, "https://api.venice.ai/api/v1", "k", m, p, 0, 1)
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(venice.QUOTE_MAX_AGE, 86400)   # the day's price, never a new request per settings change
        body = next(iter(venice._quotes))
        venice._quotes[body] = (.55, time.time() - venice.QUOTE_MAX_AGE + 60)   # quoted most of a day ago: reused
        venice.estimate_cost(http, "https://api.venice.ai/api/v1", "k", m, p, 0, 1)
        self.assertEqual(len(http.calls), 1)
        frames = venice.estimate_cost(replies((200, {"quote": .6}, {})), "", "k", m, p, 1, 1)
        self.assertEqual(frames["unit_list_usd"], .6)
        with self.assertRaisesRegex(ValueError, "at most 1"):
            venice.estimate_cost(None, "", "k", m, p, 2, 1)

    def test_daily_price_check_skips_videos(self):
        found = venice.live_unit_prices(reply(200, {"data": []}), "", "", ["kling-v4-text-to-video"])
        self.assertEqual(found, {})


class VeniceAccountTests(unittest.TestCase):
    def test_balance_adds_usd_diem_and_bundled_credits(self):
        http = reply(200, {"data": {"accessPermitted": True, "balances": {"USD": 5.25, "DIEM": 10.5, "BUNDLED_CREDITS": 2}}})
        self.assertEqual(venice.account_balance(http, "https://api.venice.ai/api/v1", "secret"), 17.75)
        self.assertEqual((http.calls[0]["url"], http.calls[0]["key"]), ("https://api.venice.ai/api/v1/api_keys/rate_limits", "secret"))
        with self.assertRaisesRegex(ProviderError, "rejected the API key"):
            venice.account_balance(reply(401, {"error": "Authentication failed"}), "", "bad")
        with self.assertRaisesRegex(ProviderError, "no usable amount"):
            venice.account_balance(reply(200, {"data": {"balances": {}}}), "", "k")

    def test_new_models_are_announced_once_per_name(self):
        def entry(model_id, kind, name, created):
            return {"id": model_id, "type": kind, "created": created, "model_spec": {"name": name}}
        listed = {"data": [entry("kling-v5-text-to-video", "video", "Kling 5", 1767225600),
                           entry("kling-v5-image-to-video", "video", "Kling 5", 1767225600),
                           entry("nano-banana-4", "image", "Nano Banana 4", 1767139200),
                           entry("nano-banana-4-edit", "inpaint", "Nano Banana 4", 1767139200),
                           entry("chat-model", "text", "Chat", 1767312000)]}
        http = reply(200, gzip.compress(json.dumps(listed).encode()))   # the list is asked for compressed
        found = venice.recent_models(http, "", "k")
        self.assertEqual([(m["id"], m["type"], m["date"]) for m in found],
                         [("kling-v5-text-to-video", "video", "2026-01-01"), ("nano-banana-4", "image", "2025-12-31")])
        self.assertTrue(all(m["provider"] == "venice" for m in found))
        self.assertEqual(http.calls[0]["headers"], {"Accept-Encoding": "gzip"})
        with self.assertRaisesRegex(ProviderError, "no models"):
            venice.recent_models(reply(200, b"\x1f\x8b broken"), "", "k")


if __name__ == "__main__":
    unittest.main()

"""Venice adapter protocol tests; no network or paid model calls.

Run: .venv/bin/python -m unittest discover -s tests -p test_venice.py
"""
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

    def test_pixel_sized_models_send_width_and_height(self):
        p = dict(model="venice-z-image-turbo", prompt="A bowl", aspect="16:9", seed="41", negative="blur")
        _, body = venice.build_payload(p, [], 1, venice.MODELS)
        self.assertEqual((body["width"], body["height"], body["seed"]), (1280, 720, 42))
        self.assertNotIn("aspect_ratio", body)
        self.assertNotIn("negative_prompt", body)   # Z-Image Turbo ignores it
        for aspect in venice.PIXEL_ASPECTS:
            w, h = venice.pixel_size(aspect, 8)
            self.assertTrue(w <= 1280 and h <= 1280 and w % 8 == 0 and h % 8 == 0, aspect)
        self.assertEqual(venice.pixel_size("1:1", 8), (1024, 1024))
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
        self.assertEqual(venice._results, {})   # handed over once, then dropped
        with self.assertRaisesRegex(ProviderError, "no longer held"):
            venice.fetch_output(http, "", outputs[0], "secret")
        with self.assertRaisesRegex(ProviderError, "no longer held"):
            venice.poll(http, "", rid, "secret")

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

    def test_daily_price_check_reports_default_prices(self):
        listed = {"data": [{"id": "chroma", "type": "image", "model_spec": {"pricing": {"generation": {"usd": .005}}}},
                           {"id": "firered-image-edit", "type": "inpaint", "model_spec": {"pricing": {"inpaint": {"usd": .03}}}}]}
        found = venice.live_unit_prices(reply(200, listed), "", "", {"m1": "chroma", "m2": "firered-image-edit"}.values())
        self.assertEqual(found, {"chroma": (.005, "image"), "firered-image-edit": (.03, "image")})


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

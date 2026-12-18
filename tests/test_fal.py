"""Fal adapter protocol tests; no network or paid model calls."""
import json
import unittest

from providers import ProviderError
from providers import fal


class FalTests(unittest.TestCase):
    def setUp(self):
        fal._prices.clear()   # each test reads its own mocked prices

    def test_kling_long_image_routes_layout_inputs_and_prices(self):
        key = "fal-kling4-long"
        model = fal.MODELS[key]
        ref = "https://example.com/product.png"
        page = dict(model=key, prompt="A shop", options={"style_image_url": ref})
        endpoint, body = fal.build_payload(page, [], 0, fal.MODELS)
        self.assertEqual(endpoint, "kling/v4/long-image")
        self.assertEqual(body, dict(prompt="A shop", skill="webpage", resolution="1K", style_image_url=ref))
        self.assertEqual(fal.estimate_cost(None, "", "", model, page, 0, 1)["unit_list_usd"], .552)
        shop = dict(page, resolution="2k", options={"skill": "ecommerce", "length": "long", "style_image_url": ref})
        _, body = fal.build_payload(shop, [ref], 0, fal.MODELS)
        self.assertEqual(body, dict(prompt="A shop", skill="ecommerce", resolution="2K", length="long", image_urls=[ref]))
        self.assertEqual(fal.estimate_cost(None, "", "", model, shop, 1, 2)["total_list_usd"], 1.73)
        with self.assertRaisesRegex(ProviderError, "product images"):
            fal.build_payload(shop, [], 0, fal.MODELS)
        replies = iter([{"status": "COMPLETED"}, {"image": {"url": ref}}])
        http = lambda *a, **kw: (200, json.dumps(next(replies)).encode())
        self.assertEqual(fal.poll(http, "", endpoint + "::request-id", ""), ("completed", [ref]))

    def test_ideogram_46_precise_edit_and_billing_tier(self):
        image = "https://example.com/source.png"
        reference = "https://example.com/support.png"
        box = {"x_min": 10, "y_min": 20, "x_max": 522, "y_max": 532}
        edit = dict(model="fal-ideogram46-edit", prompt="Change the color", aspect="16:9", resolution="4k",
                    options={"quality": "high", "edit_precision": "high", "context_window_box": json.dumps(box),
                             "background": "transparent"}, seed=17)
        endpoint, body = fal.build_payload(edit, [image, reference], 1, fal.MODELS)
        self.assertEqual(endpoint, "ideogram/v4.6/edit")
        self.assertEqual(body, dict(prompt="Change the color", image_url=image, reference_image_urls=[reference],
                                   edit_precision="high", image_size="auto", context_window_box=box,
                                   quality="high", num_images=1, enable_safety_checker=True, seed=18))
        est = fal.estimate_cost(None, "", "", fal.MODELS[edit["model"]], edit, 2, 1)
        self.assertEqual(est["unit_list_usd"], .60)
        self.assertTrue(est["upper_bound"])
        edit["options"] = {"edit_precision": "high", "context_window": "auto"}
        with self.assertRaisesRegex(ProviderError, "needs a mask"):
            fal.build_payload(edit, [image], 0, fal.MODELS)
        edit["options"]["mask_url"] = reference
        with self.assertRaisesRegex(ProviderError, "three supporting images"):
            fal.build_payload(edit, [image] * 5, 0, fal.MODELS)

    def test_ideogram_46_2k_rounding_stays_in_provider_price_tier(self):
        key = "fal-ideogram46"
        model = fal.MODELS[key]
        for aspect in model["aspects"][1:]:
            p = dict(model=key, aspect=aspect, resolution="2k", options={"quality": "very_low"})
            endpoint, body = fal.build_payload(p, [], 0, fal.MODELS)
            dimensions = body["image_size"]
            self.assertEqual(endpoint, "ideogram/v4.6")
            self.assertTrue(all(256 <= d <= 4096 and d % 32 == 0 for d in dimensions.values()))
            self.assertLessEqual(dimensions["width"] * dimensions["height"], 2048 ** 2)
            self.assertEqual(fal.estimate_cost(None, "", "", model, p, 0, 1)["unit_list_usd"], .008)
        with self.assertRaisesRegex(ProviderError, "supports up to 2K"):
            fal.build_payload(dict(p, resolution="4k"), [], 0, fal.MODELS)

    def test_seedream55_payloads_match_the_three_published_schemas(self):
        for key, operation, refs in (
                ("fal-seedream55", "text-to-image", []),
                ("fal-seedream55-edit", "edit", ["https://example.com/ref.png"] * 10),
                ("fal-seedream55-layers", "layerize", ["https://example.com/ref.png"])):
            m = fal.MODELS[key]
            p = dict(model=key, prompt="" if operation == "layerize" else "A ceramic bowl", options={})
            path, body = fal.build_payload(p, refs, 0, fal.MODELS)
            self.assertEqual(path, "bytedance/seedream/v5.5/" + operation)
            common = {"prompt", "image_size", "output_format", "watermark", "sync_mode", "enable_safety_checker"}
            allowed = (common | {"image_url", "max_images", "enable_text_recognition"} if operation == "layerize"
                       else common | {"num_images", "background"} | ({"image_urls"} if refs else set()))
            self.assertEqual(set(body), allowed)
            self.assertEqual(body["output_format"], "png")
            self.assertIs(body["sync_mode"], False)
            self.assertIs(body["enable_safety_checker"], True)
            self.assertIs(body["watermark"], False)
            self.assertEqual(m["released"], "2026-11-09")
            self.assertNotIn("priority_refs", m)
            self.assertFalse(m["default_visible"])
            if operation == "layerize":
                self.assertEqual((body["image_url"], body["max_images"], body["image_size"]), (refs[0], 30, "auto_1.5K"))
            else:
                self.assertEqual(body["num_images"], 1)  # app count remains independent jobs
            if operation == "edit":
                self.assertEqual((body["image_urls"], body["image_size"]), (refs, "auto_2K"))

    def test_seedream55_supported_dimensions_and_layer_tiers(self):
        for key in ("fal-seedream55", "fal-seedream55-edit"):
            m = fal.MODELS[key]
            refs = ["https://example.com/a.png"] if m["needs_image"] else []
            for resolution in m["resolutions"]:
                for aspect in m["aspects"]:
                    _, body = fal.build_payload(dict(model=key, prompt="A bowl", aspect=aspect, resolution=resolution,
                                                    options={"background": "transparent"}), refs, 0, fal.MODELS)
                    if aspect == "auto":
                        self.assertEqual(body["image_size"], {"1k": "auto_1K", "1.5k": "auto_1.5K", "2k": "auto_2K"}[resolution])
                    else:
                        w, h = body["image_size"].values()
                        self.assertTrue(921600 <= w * h <= 4624220)
                        self.assertTrue(1 / 16 <= w / h <= 16)
        for resolution, tier in (("auto", "auto"), ("1k", "auto_1K"), ("1.5k", "auto_1.5K"), ("2k", "auto_2K")):
            _, body = fal.build_payload(dict(model="fal-seedream55-layers", resolution=resolution,
                                            options={"max_images": "100", "enable_text_recognition": True}),
                                       ["https://example.com/a.png"], 0, fal.MODELS)
            self.assertEqual((body["image_size"], body["max_images"], body["enable_text_recognition"]), (tier, 100, True))

    def test_seedream55_rejects_invalid_inputs_before_submit(self):
        defaults = dict(model="fal-seedream55", prompt="A ceramic bowl")
        for changes, refs in (
                ({}, ["https://example.com/a.png"]),
                ({"model": "fal-seedream55-edit"}, []),
                ({"model": "fal-seedream55-edit"}, ["https://example.com/a.png"] * 11),
                ({"model": "fal-seedream55-layers"}, []),
                ({"model": "fal-seedream55-layers"}, ["https://example.com/a.png"] * 2),
                ({"resolution": "4k"}, []), ({"format": "webp"}, []),
                ({"options": {"background": "transparent"}, "format": "jpeg"}, []),
                ({"options": {"background": "invalid"}}, []),
                ({"options": {"watermark": "false"}}, []), ({"prompt": ""}, [])):
            with self.subTest(changes=changes, refs=len(refs)), self.assertRaises(ProviderError):
                fal.build_payload({**defaults, **changes}, refs, 0, fal.MODELS)
        for value in (1, 101, 2.5, "bad", float("nan"), float("inf")):
            with self.subTest(max_images=value), self.assertRaises(ProviderError):
                fal.build_payload(dict(model="fal-seedream55-layers", options={"max_images": value}),
                                  ["https://example.com/a.png"], 0, fal.MODELS)

    def test_seedream55_live_prices_include_every_reference_and_layer_cap(self):
        calls = []
        rate = .03
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            calls.append(url)
            return 200, json.dumps({"prices": [{"unit_price": rate, "unit": "units", "currency": "USD"}]}).encode()
        for key, n_refs, options, resolution, expected in (
                ("fal-seedream55", 0, {}, "1.5k", .03),
                ("fal-seedream55", 0, {}, "2k", .0405),
                ("fal-seedream55-edit", 2, {}, "1.5k", .054),
                ("fal-seedream55-edit", 2, {}, "2k", .0645),
                ("fal-seedream55-edit", 10, {}, "2k", .1605),
                ("fal-seedream55-layers", 1, {"max_images": "3"}, "1.5k", .102),
                ("fal-seedream55-layers", 1, {"max_images": "3"}, "2k", .1335),
                ("fal-seedream55-layers", 1, {"max_images": "3"}, "auto", .1335)):
            with self.subTest(key=key, resolution=resolution, n_refs=n_refs):
                m = fal.MODELS[key]
                q = fal.estimate_cost(http, fal.BASE, "k", m, dict(resolution=resolution, options=options), n_refs, 2)
                self.assertAlmostEqual(q["unit_list_usd"], expected)
                self.assertAlmostEqual(q["total_after_discount_usd"], expected * 2)
                self.assertTrue(calls[-1].endswith(m["endpoint"]))
                if key.endswith("layers"):
                    self.assertIn("Upper bound", q["note"])
        rate = .02  # a live price drop updates the quote
        fal._prices.clear()   # the next daily price check reads it
        q = fal.estimate_cost(http, fal.BASE, "k", fal.MODELS["fal-seedream55"], dict(resolution="2k"), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], .027)

    def test_seedream55_all_endpoints_reach_update_checks_and_every_layer_is_kept(self):
        import server
        endpoints = {fal.MODELS[key]["endpoint"] for key in fal.MODELS if key.startswith("fal-seedream55")}
        self.assertLessEqual(endpoints, set(server.provider_price_endpoints(fal).values()))
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            if "/models?" in url:
                return 200, json.dumps({"models": [{"endpoint_id": e, "metadata": {"category": "image-to-image",
                    "date": "2026-11-11", "display_name": e}} for e in sorted(endpoints)]}).encode()
            result = {"status": "COMPLETED"} if url.endswith("/status") else {"images": [
                {"url": f"https://example.com/{i}.png"} for i in range(100)], "layers": []}
            return 200, json.dumps(result).encode()
        self.assertEqual({m["id"] for m in fal.recent_models(http, fal.BASE, "k")}, endpoints)
        state, urls = fal.poll(http, fal.BASE, "bytedance/seedream/v5.5/layerize::abc", "k")
        self.assertEqual((state, len(urls)), ("completed", 100))
        self.assertEqual(urls[-1], "https://example.com/99.png")

    def test_image_endpoint_switches_for_references_and_sends_moderation(self):
        p = dict(model="fal-flux3-image", prompt="a fox", aspect="auto", resolution="1k", format="png",
                 options={"safety_tolerance": "4"})
        path, body = fal.build_payload(p, ["https://example.com/fox.png"], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3/edit-image")
        self.assertEqual(body["image_urls"], ["https://example.com/fox.png"])
        self.assertEqual(body["safety_tolerance"], 4)
        p["model"] = "fal-flux3-klein"
        p["options"] = {"enable_safety_checker": False}
        path, body = fal.build_payload(p, [], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3/klein/text-to-image")
        self.assertIs(body["enable_safety_checker"], False)
        self.assertEqual(body["image_size"], {"width": 1024, "height": 1024})

    def test_flux31_fast_uses_its_own_endpoints_tiers_and_release(self):
        key = "fal-flux31-fast"
        model = fal.MODELS[key]
        p = dict(model=key, prompt="a fox", aspect="16:9", resolution="2k", format="png", options={})
        path, body = fal.build_payload(p, [], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3.1/fast/text-to-image")
        self.assertEqual((body["aspect_ratio"], body["resolution"], body["output_format"]), ("16:9", "2k", "png"))
        self.assertIs(body["enable_prompt_expansion"], False)
        self.assertEqual(body["safety_tolerance"], 2)
        path, body = fal.build_payload(p, ["https://example.com/fox.png"], 0, fal.MODELS)
        self.assertEqual((path, body["image_urls"]),
                         ("blackforestlabs/flux-3.1/fast/edit-image", ["https://example.com/fox.png"]))
        self.assertEqual(model["resolutions"], ["1k", "2k", "4k"])
        self.assertEqual(model["released"], "2026-12-03")   # BFL's GA; the provider variant carries the base date
        self.assertNotIn("priority_refs", model)
        self.assertFalse(model.get("default_visible"))
        import server
        self.assertNotIn(key, server.DEFAULT_VISIBLE_MODELS)   # opt-in: enabled under Options → Models

        # Page price read 2026-12-04: "$0.015 at 1K, $0.04 at 2K, and $0.11 at 4K per image." The estimate
        # scales the pricing API's base rate by the tier ratios, so a live price drop updates the quote.
        def http(rate):
            def send(method, url, **kwargs):
                self.assertEqual(method, "GET")
                self.assertIn("blackforestlabs/flux-3.1/fast/", url)
                return 200, json.dumps({"prices": [{"unit_price": rate, "unit": "images", "currency": "USD"}]}).encode()
            return send
        for res, price in (("1k", .015), ("2k", .04), ("4k", .11)):
            q = fal.estimate_cost(http(.015), fal.BASE, "k", model,
                                  dict(resolution=res, aspect="1:1", options={}), 0, 1)
            self.assertAlmostEqual(q["unit_list_usd"], price)
        fal._prices.clear()   # the next daily price check reads the drop
        q = fal.estimate_cost(http(.01), fal.BASE, "k", model, dict(resolution="2k", aspect="1:1", options={}), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], round(.01 * .04 / .015, 6))

    def test_h3_and_flux_max_frame_routes(self):
        p = dict(model="fal-h3-max", prompt="walking", resolution="768P", duration=5, options={"enable_safety_checker": False})
        path, body = fal.build_payload(p, ["https://example.com/a.png", "https://example.com/b.png"], 0, fal.MODELS)
        self.assertEqual(path, "minimax/h3-max/image-to-video")
        self.assertEqual((body["image_url"], body["end_image_url"]),
                         ("https://example.com/a.png", "https://example.com/b.png"))
        self.assertIs(body["enable_safety_checker"], False)
        p.update(model="fal-flux3-max-video", resolution="720p")
        path, body = fal.build_payload(p, [f"https://example.com/{i}.png" for i in range(3)], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3-max/keyframes-to-video")
        self.assertEqual([x["frame_index"] for x in body["keyframes"]], [0, 60, 120])
        self.assertNotIn("enable_safety_checker", body)  # this endpoint has no such parameter

    def test_flux31_video_routes_the_three_endpoints(self):
        model = fal.MODELS["fal-flux31-video"]
        self.assertEqual(model["released"], "2026-12-09")   # BFL's general availability; the reseller carries it
        self.assertFalse(model.get("default_visible"))      # opt-in: enabled under Options → Models
        # No media: text-to-video, the aspect left to the model, safety tolerance at its default.
        path, body = fal.build_payload(dict(model="fal-flux31-video", prompt="a fox", resolution="720p",
                                            duration=5, options={}), [], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3.1/text-to-video")
        self.assertEqual(body, dict(prompt="a fox", resolution="720p", duration=5, safety_tolerance=2))
        # One image in Frames mode: the opening frame on image-to-video, the aspect sent.
        path, body = fal.build_payload(dict(model="fal-flux31-video", prompt="a fox", ref_mode="frames",
                                            aspect="16:9", resolution="1080p", duration=8,
                                            options={"safety_tolerance": 4}),
                                       ["https://example.com/a.png"], 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3.1/image-to-video")
        self.assertEqual(body["image_url"], "https://example.com/a.png")
        self.assertEqual((body["aspect_ratio"], body["duration"], body["safety_tolerance"]), ("16:9", 8, 4))
        # References mode: up to 8 Omni Reference images on reference-to-video.
        refs = [f"https://example.com/{i}.png" for i in range(8)]
        path, body = fal.build_payload(dict(model="fal-flux31-video", prompt="a fox", ref_mode="refs",
                                            resolution="2160p", duration=5, options={}), refs, 0, fal.MODELS)
        self.assertEqual(path, "blackforestlabs/flux-3.1/reference-to-video")
        self.assertEqual(body["image_urls"], refs)
        with self.assertRaisesRegex(ProviderError, "References mode"):
            fal.build_payload(dict(model="fal-flux31-video", prompt="a fox", ref_mode="frames", options={}),
                              refs[:2], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "at most 8"):
            fal.build_payload(dict(model="fal-flux31-video", prompt="a fox", ref_mode="refs", options={}),
                              refs + ["https://example.com/8.png"], 0, fal.MODELS)

    def test_flux31_video_estimate_scales_the_live_rate_by_the_list_tiers(self):
        def http(method, url, **kwargs):
            self.assertIn("/models/pricing?endpoint_id=", url)
            return 200, b'{"prices":[{"unit_price":0.06,"unit":"seconds","currency":"USD"}]}'
        model = fal.MODELS["fal-flux31-video"]
        # The pricing API's $0.06 is the promo-discounted 720p rate; the estimate scales it by the list tiers.
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-flux31-video", resolution="720p", aspect="auto",
                                   duration=5, options={}), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.30)
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-flux31-video", resolution="1080p", aspect="auto",
                                   duration=5, options={}), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], round(.06 * .22 / .12 * 5, 6))
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-flux31-video", resolution="1080p", aspect="auto",
                                   duration=5, options={}, ref_mode="refs"), 2, 1)
        self.assertAlmostEqual(q["unit_list_usd"], round(.06 * .23 / .13 * 5, 6))

    def test_kling45_routes_text_frames_and_a_draft_id(self):
        model = fal.MODELS["fal-kling45"]
        self.assertEqual(model["released"], "2026-12-14")
        self.assertFalse(model.get("default_visible"))
        self.assertEqual(model["aspects_refs"], [])
        path, body = fal.build_payload(dict(model="fal-kling45", prompt="a fox", aspect="16:9", resolution="1080p",
                                            duration=5, ref_mode="text", options={"enable_safety_checker": True}),
                                       [], 0, fal.MODELS)
        self.assertEqual(path, "kling/v4.5-preview/text-to-video")
        self.assertEqual(body, dict(prompt="a fox", aspect_ratio="16:9", resolution="1080p", duration=5,
                                    enable_safety_checker=True))
        path, body = fal.build_payload(dict(model="fal-kling45", prompt="", ref_mode="frames", resolution="480p",
                                            duration=5, options={}),
                                       ["https://example.com/a.png", "https://example.com/b.png"], 0, fal.MODELS)
        self.assertEqual(path, "kling/v4.5-preview/image-to-video")
        self.assertEqual((body["start_image_url"], body["end_image_url"]),
                         ("https://example.com/a.png", "https://example.com/b.png"))
        self.assertNotIn("prompt", body)
        path, body = fal.build_payload(dict(model="fal-kling45", prompt="ignored", ref_mode="draft", duration=8,
                                            api_inputs={"draft_id": "  abc  "}, options={}), [], 0, fal.MODELS)
        self.assertEqual((path, body), ("kling/v4.5-preview/draft-to-video", {"draft_id": "abc"}))
        with self.assertRaisesRegex(ProviderError, "reference slot 1"):
            fal.build_payload(dict(model="fal-kling45", prompt="a fox", ref_mode="frames", options={}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "Prompt is required"):
            fal.build_payload(dict(model="fal-kling45", prompt="  ", ref_mode="text", aspect="16:9",
                                   resolution="1080p", options={}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "52000"):
            fal.build_payload(dict(model="fal-kling45", prompt="x" * 52001, ref_mode="text", aspect="16:9",
                                   resolution="1080p", options={}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "takes no images"):
            fal.build_payload(dict(model="fal-kling45", prompt="a fox", ref_mode="text", aspect="16:9",
                                   resolution="1080p", options={}), ["https://example.com/a.png"], 0, fal.MODELS)

    def test_kling45_estimate_scales_480p_and_quotes_a_draft_at_1080p(self):
        def http(method, url, **kwargs):
            self.assertIn("/models/pricing?endpoint_id=", url)
            return 200, b'{"prices":[{"unit_price":0.197,"unit":"seconds","currency":"USD"}]}'
        model = fal.MODELS["fal-kling45"]
        page = dict(model="fal-kling45", resolution="480p", aspect="16:9", duration=5, ref_mode="text", options={})
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.245)   # 0.197 * (0.049/0.197) * 5
        page["resolution"] = "1080p"
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.985)   # 0.197 * 5
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-kling45", resolution="480p", duration=5, ref_mode="draft", options={}), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.985)
        fal._prices.clear()

        def images(method, url, **kwargs):
            return 200, b'{"prices":[{"unit_price":0.197,"unit":"images","currency":"USD"}]}'
        with self.assertRaisesRegex(ProviderError, "billing unit"):
            fal.estimate_cost(images, fal.BASE, "k", model, page, 0, 1)

    def test_kling45_poll_stashes_a_draft_id_once(self):
        rid = "kling/v4.5-preview/text-to-video::req1"
        replies = iter([{"status": "COMPLETED"},
                        {"video": {"url": "https://example.com/a.mp4"}, "draft_id": " draft-9 "}])
        http = lambda *a, **kw: (200, json.dumps(next(replies)).encode())
        self.assertEqual(fal.poll(http, "", rid, ""), ("completed", ["https://example.com/a.mp4"]))
        self.assertEqual(fal.take_draft(rid), "draft-9")
        self.assertIsNone(fal.take_draft(rid))

    def test_pixverse_v7_names_references_and_starts_unchecked(self):
        import base64
        import ref_tags
        import server
        key = "fal-pixverse-v7"
        model = fal.MODELS[key]
        self.assertEqual((model["label"], model["released"], model["ref_tag"]),
                         ("PixVerse V7 by fal", "2026-12-15", "@image{n}"))
        self.assertEqual(model["modes"], ["text", "frames", "refs"])
        self.assertEqual((model["default_resolution"], model["default_duration"], model["default_mode"]), ("720p", 5, "text"))
        self.assertFalse(model["default_visible"])
        self.assertNotIn(key, server.DEFAULT_VISIBLE_MODELS)
        self.assertTrue(model["prompt_optional"])
        self.assertEqual([o["default"] for o in model["options"]], [True, True])
        page = dict(model=key, prompt="a fox", aspect="16:9", resolution="720p", duration=5, ref_mode="text", options={})
        path, body = fal.build_payload(page, [], 0, fal.MODELS)
        self.assertEqual(path, "pixverse/v7/text-to-video")
        self.assertEqual(body, dict(prompt="a fox", aspect_ratio="16:9", resolution="720p", duration=5,
                                    generate_audio_switch=True, enable_safety_checker=True))
        path, body = fal.build_payload(dict(page, aspect="2:3", resolution="2k", duration=60,
                                            options={"generate_audio_switch": False, "enable_safety_checker": False},
                                            seed=5), [], 2, fal.MODELS)
        self.assertEqual(body["seed"], 7)
        self.assertIs(body["generate_audio_switch"], False)
        self.assertEqual((body["aspect_ratio"], body["resolution"], body["duration"]), ("2:3", "2k", 60))
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nimage").decode()
        path, body = fal.build_payload(dict(model=key, prompt="  ", ref_mode="frames", resolution="1080p", duration=3,
                                            options={}), [png], 0, fal.MODELS)
        self.assertEqual(path, "pixverse/v7/image-to-video")
        self.assertTrue(body["image_url"].startswith("data:image/png;base64,"))
        self.assertNotIn("prompt", body)
        self.assertNotIn("aspect_ratio", body)
        slots = [{"slot": 0, "url": "https://example.com/a.png"}, {"slot": 1, "url": "https://example.com/b.png"}]
        sent = ref_tags.convert("@image 1 meets @image2", model["ref_tag"], ref_tags.sent_slots(slots, model["max_refs"]))
        self.assertEqual(sent, "@image1 meets @image2")
        path, body = server.build_payload(dict(model=key, prompt="@image 1 meets @image2", ref_mode="refs", aspect="auto",
                                               resolution="480p", duration=5, refs=slots, options={},
                                               api_inputs={"videos": [" https://example.com/v.mp4 "],
                                                           "audios": ["https://example.com/a.mp3"]}),
                                          ["https://example.com/a.png", "https://example.com/b.png"], 0)
        self.assertEqual(path, "pixverse/v7/reference-to-video")
        self.assertEqual(body["prompt"], "@image1 meets @image2")
        self.assertEqual(body["image_references"], [
            {"image_url": "https://example.com/a.png", "ref_name": "image1"},
            {"image_url": "https://example.com/b.png", "ref_name": "image2"}])
        self.assertEqual(body["video_references"], [{"video_url": "https://example.com/v.mp4", "ref_name": "video1"}])
        self.assertEqual(body["audio_references"], [{"audio_url": "https://example.com/a.mp3", "ref_name": "audio1"}])
        self.assertNotIn("videos", body)
        self.assertNotIn("audios", body)
        path, body = fal.build_payload(dict(model=key, prompt="motion", ref_mode="refs", aspect="21:9", resolution="720p",
                                            duration=5, options={}, api_inputs={"videos": ["https://example.com/v.mp4"]}),
                                       [], 0, fal.MODELS)
        self.assertNotIn("image_references", body)
        self.assertEqual(body["aspect_ratio"], "21:9")
        long_prompt = "x" * 20000
        _, body = fal.build_payload(dict(page, prompt=long_prompt), [], 0, fal.MODELS)
        self.assertEqual(len(body["prompt"]), 20000)
        with self.assertRaisesRegex(ProviderError, "20000"):
            fal.build_payload(dict(page, prompt="x" * 20001), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "Prompt is required"):
            fal.build_payload(dict(page, prompt="  "), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "no images"):
            fal.build_payload(page, ["https://example.com/a.png"], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "reference slot 1"):
            fal.build_payload(dict(page, prompt="", ref_mode="frames"), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "at most 1 image"):
            fal.build_payload(dict(page, ref_mode="frames"), ["https://example.com/a.png", "https://example.com/b.png"], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "reference image or video"):
            fal.build_payload(dict(page, ref_mode="refs", aspect="auto",
                                   api_inputs={"audios": ["https://example.com/a.mp3"]}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "at most 5"):
            fal.build_payload(dict(page, ref_mode="refs", aspect="auto",
                                   api_inputs={"videos": ["https://example.com/v.mp4"] * 6}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "do not accept"):
            fal.build_payload(dict(page, ref_mode="refs", api_inputs={"draft_id": "abc"}),
                              ["https://example.com/a.png"], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "2147483647"):
            fal.build_payload(dict(page, seed=2147483647), [], 1, fal.MODELS)
        _, quiet = fal.build_payload(dict(page, seed="-1"), [], 3, fal.MODELS)
        self.assertNotIn("seed", quiet)

    def test_pixverse_v7_quote_is_output_seconds_and_reference_videos_add_more(self):
        import server
        from unittest.mock import patch
        def http(method, url, **kwargs):
            self.assertIn("/models/pricing?endpoint_id=", url)
            return 200, b'{"prices":[{"unit_price":0.07104,"unit":"seconds","currency":"USD"}]}'
        model = fal.MODELS["fal-pixverse-v7"]
        page = dict(model="fal-pixverse-v7", resolution="720p", aspect="16:9", duration=5, ref_mode="text", options={})
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.3552)   # 0.07104 * 5 at 720p
        self.assertNotIn("output_only", q)
        page["resolution"] = "1080p"
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.7104)
        page["resolution"] = "480p"
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.1776)
        page["resolution"] = "2k"
        q = fal.estimate_cost(http, fal.BASE, "k", model, page, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 1.332)
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-pixverse-v7", resolution="720p", aspect="auto", duration=5, ref_mode="refs",
                                   options={}, api_inputs={"videos": ["https://example.com/v.mp4"]}), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.3552)
        self.assertIs(q["output_only"], True)
        self.assertIn("output only", q["note"])
        with self.assertRaisesRegex(ValueError, "reference image or video"):
            fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-pixverse-v7", resolution="720p", aspect="auto", duration=5, ref_mode="refs",
                                   options={}, api_inputs={"audios": ["https://example.com/a.mp3"]}), 0, 1)
        with self.assertRaisesRegex(ValueError, "reference slot 1"):
            fal.estimate_cost(http, fal.BASE, "k", model,
                              dict(model="fal-pixverse-v7", resolution="720p", duration=5, ref_mode="frames", options={}), 0, 1)
        seen = {}
        real_estimate = fal.estimate_cost

        def fake(call_http, base, key, m, p, n_refs, count):
            seen["p"] = p
            return real_estimate(http, base, key, m, p, n_refs, count)

        with patch.object(server, "provider_access", return_value=(fal.BASE, "k")), \
                patch.object(fal, "estimate_cost", fake):
            quote = server.estimate_cost("fal-pixverse-v7", "720p", {}, 0, 1, duration=5, aspect="auto",
                                         ref_mode="refs", api_inputs={"videos": ["https://example.com/v.mp4"]})
        self.assertEqual(seen["p"]["api_inputs"]["videos"], ["https://example.com/v.mp4"])
        self.assertIs(quote["output_only"], True)
        fal._prices.clear()

        def images(method, url, **kwargs):
            return 200, b'{"prices":[{"unit_price":0.07104,"unit":"images","currency":"USD"}]}'
        with self.assertRaisesRegex(ProviderError, "billing unit"):
            fal.estimate_cost(images, fal.BASE, "k", model, page, 0, 1)

    def test_seedance26_routes_text_frames_and_references_and_starts_unchecked(self):
        import server
        key, root = "fal-seedance26", "bytedance/seedance-2.6/"
        model = fal.MODELS[key]
        self.assertEqual((model["label"], model["released"], model["ref_tag"]), ("Seedance 2.6 by fal", "2026-12-18", "@Image{n}"))
        self.assertEqual((model["modes"], model["mode_max"]), (["text", "frames", "refs"], {"text": 0, "frames": 2, "refs": 30}))
        self.assertEqual((model["resolutions"], model["default_resolution"]), (["720p", "1080p", "4k"], "720p"))
        self.assertEqual((model["min_duration"], model["max_duration"], model["default_duration"]), (4, 30, 5))
        self.assertEqual(model["aspects_text"], ["auto", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"])
        self.assertNotIn(key, server.DEFAULT_VISIBLE_MODELS)
        page = dict(model=key, prompt="a fox runs", ref_mode="text", aspect="21:9", resolution="4k", duration=30, options={})
        self.assertEqual(fal.build_payload(page, [], 0, fal.MODELS),
                         (root + "text-to-video", dict(prompt="a fox runs", aspect_ratio="21:9", resolution="4k",
                                                       duration="30", generate_audio=True)))
        with self.assertRaisesRegex(ProviderError, "Prompt is required"):
            fal.build_payload({**page, "prompt": " "}, [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "no images in text-to-video"):
            fal.build_payload(page, ["https://example.com/a.png"], 0, fal.MODELS)
        a, b = "https://example.com/a.png", "https://example.com/b.png"
        frames = {**page, "prompt": "", "ref_mode": "frames", "aspect": "auto", "duration": 2,
                  "options": {"generate_audio": False}}
        self.assertEqual(fal.build_payload(frames, [a, b], 0, fal.MODELS),
                         (root + "image-to-video", dict(image_url=a, end_image_url=b, resolution="4k", duration="4",
                                                        generate_audio=False)))
        with self.assertRaisesRegex(ProviderError, "reference slot 1"):
            fal.build_payload(frames, [], 0, fal.MODELS)
        video, audio = "https://example.com/v.mp4", "https://example.com/a.mp3"
        refs = {**page, "ref_mode": "refs", "aspect": "auto", "resolution": "720p", "duration": 5,
                "api_inputs": {"videos": [video], "audios": [audio]}}
        self.assertEqual(fal.build_payload(refs, [a], 0, fal.MODELS),
                         (root + "reference-to-video", dict(prompt="a fox runs", aspect_ratio="auto", image_urls=[a],
                                                            video_urls=[video], audio_urls=[audio], resolution="720p",
                                                            duration="5", generate_audio=True)))
        self.assertEqual(fal.build_payload({**refs, "api_inputs": {"audios": [audio]}}, [], 0, fal.MODELS)[1]["audio_urls"], [audio])
        with self.assertRaisesRegex(ProviderError, "reference image, video or audio"):
            fal.build_payload({**refs, "api_inputs": {}}, [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "at most 10"):
            fal.build_payload({**refs, "api_inputs": {"videos": [video] * 11}}, [], 0, fal.MODELS)

    def test_seedance26_quote_counts_output_tokens_per_resolution(self):
        def http(method, url, **kwargs):
            self.assertIn("/models/pricing?endpoint_id=bytedance/seedance-2.6/", url)
            return 200, b'{"prices":[{"unit_price":0.0226,"unit":"1000 tokens","currency":"USD"}]}'
        model = fal.MODELS["fal-seedance26"]
        page = dict(model="fal-seedance26", resolution="720p", aspect="16:9", duration=5, ref_mode="text", options={})
        # 1280 x 720 x 5 s x 24 / 1024 = 108,000 tokens
        for resolution, usd in (("720p", 2.4408), ("1080p", 6.0264), ("4k", 9.72)):
            q = fal.estimate_cost(http, fal.BASE, "k", model, {**page, "resolution": resolution}, 0, 2)
            self.assertAlmostEqual(q["unit_list_usd"], usd)
            self.assertAlmostEqual(q["total_list_usd"], usd * 2)
            self.assertNotIn("output_only", q)
        q = fal.estimate_cost(http, fal.BASE, "k", model,
                              {**page, "ref_mode": "refs", "api_inputs": {"videos": ["https://example.com/v.mp4"]}}, 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 1.4688)   # the video-input rate, $0.0136 at 720p
        self.assertIs(q["output_only"], True)
        with self.assertRaisesRegex(ValueError, "reference slot 1"):
            fal.estimate_cost(http, fal.BASE, "k", model, {**page, "ref_mode": "frames"}, 0, 1)
        fal._prices.clear()
        with self.assertRaisesRegex(ProviderError, "billing unit"):
            fal.estimate_cost(lambda *a, **kw: (200, b'{"prices":[{"unit_price":0.1,"unit":"seconds","currency":"USD"}]}'),
                              fal.BASE, "k", model, page, 0, 1)

    def test_pixverse_v7_rejects_a_bad_request_before_queueing(self):
        import server
        from unittest.mock import patch
        text = dict(model="fal-pixverse-v7", prompt="", ref_mode="text", aspect="16:9", resolution="720p",
                    duration=5, options={}, refs=[], count=1)
        with patch.object(server, "BATCHES", {}), patch.object(server, "JOBS", {}), \
                patch.object(server, "provider_access", return_value=("base", "key")), \
                patch.object(server, "save_dir", return_value="/tmp"), \
                patch.object(server.threading, "Thread") as thread:
            with self.assertRaisesRegex(ProviderError, "Prompt is required"):
                server.start_batch(text)
            with self.assertRaisesRegex(ProviderError, "reference image or video"):
                server.start_batch(dict(text, prompt="a fox", ref_mode="refs", aspect="auto",
                                        api_inputs={"audios": ["https://example.com/a.mp3"]}))
            with self.assertRaises(ValueError):
                server.start_batch(dict(text, prompt="a fox", ref_mode="frames"))
            with self.assertRaisesRegex(ProviderError, "2147483647"):
                server.start_batch(dict(text, prompt="a fox", seed=2147483647, count=2))
            batch = server.start_batch(dict(text, prompt="a fox"))
            self.assertEqual(batch["prompt"], "a fox")
            thread.return_value.start.assert_called_once()

    def test_h3_image_tiers_share_inputs(self):
        for key, root in (("fal-h3-image", "minimax/h3-image"), ("fal-h3-image-highspeed", "minimax/h3-image/highspeed")):
            p = dict(model=key, prompt="a fox", aspect="21:9", resolution="4k", format="png",
                     options={"enable_prompt_expansion": True})
            path, body = fal.build_payload(p, [], 0, fal.MODELS)
            self.assertEqual(path, root + "/text-to-image")
            self.assertIs(body["enable_prompt_expansion"], True)
            self.assertLessEqual(max(body["image_size"].values()), 7745)
            self.assertGreater(body["image_size"]["width"], 4096)   # not held to the 4096 cap of other fal models
            p["aspect"] = "auto"
            path, body = fal.build_payload(p, [f"https://example.com/{i}.png" for i in range(16)], 0, fal.MODELS)
            self.assertEqual(path, root + "/edit")
            self.assertEqual((body["image_size"], len(body["image_urls"])), ("auto", 16))
            self.assertNotIn("enable_prompt_expansion", body)   # text-to-image only
            self.assertNotIn(key, fal.DEFAULT_DISCOUNTS)
            self.assertFalse(fal.MODELS[key].get("default_visible"))

    def test_h3_image_estimate_needs_no_request(self):
        def http(*args, **kwargs):
            raise AssertionError("no request expected")
        m = fal.MODELS["fal-h3-image"]
        q = fal.estimate_cost(http, fal.BASE, "k", m, dict(resolution="1k", aspect="1:1", options={}), 0, 2)
        self.assertAlmostEqual(q["unit_list_usd"], round((1 * 2.30 + 1024 * 1024 / 773 * 3.80) / 1e6, 6))
        self.assertAlmostEqual(q["total_list_usd"], round(q["unit_list_usd"] * 2, 6))
        fast = fal.estimate_cost(http, fal.BASE, "k", fal.MODELS["fal-h3-image-highspeed"],
                                 dict(resolution="1k", aspect="1:1", options={}), 0, 1)
        self.assertGreater(fast["unit_list_usd"], q["unit_list_usd"])

    def test_ltx_requests_match_published_schemas_without_prompts(self):
        # fal's published input schemas, cut down to required fields and enums (None: free value).
        reframe = ["720p", "1080p", "720x720", "1080x1080", "720x900", "1080x1350", "900x720", "1350x1080",
                   "720x1280", "1080x1920", "1280x720", "1920x1080"]
        free = dict(video_url=None, enable_safety_checker=None)
        schemas = {
            "upscale": (["video_url", "resolution"], dict(free, resolution=["1080p", "4k", "8k"])),
            "hdr": (["video_url"], dict(free, output_colorspace=["acescg", "acescct", "srgb_linear", "aces2065-1"])),
            "reframe": (["video_url"], dict(free, aspect_ratio=["1:1", "4:5", "5:4", "9:16", "16:9"],
                                            resolution=reframe, placement=None)),
            "alpha-gen": (["video_url"], free),
        }
        for operation, (required, properties) in schemas.items():
            key = "fal-ltx25-" + operation
            m = fal.MODELS[key]
            p = dict(model=key, prompt="ignored", options={}, api_inputs={"video": "https://example.com/source.mp4"})
            path, body = fal.build_payload(p, [], 0, fal.MODELS)
            self.assertEqual(path, "lightricks/ltx-2.5/" + operation)
            self.assertLessEqual(set(required), set(body))
            self.assertLessEqual(set(body), set(properties))
            for name, value in body.items():
                if properties[name] is not None:
                    self.assertIn(value, properties[name])
            self.assertNotIn("prompt", body)
            self.assertNotIn("duration", body)
            self.assertFalse(m["default_visible"])
            import server
            self.assertNotIn(key, server.DEFAULT_VISIBLE_MODELS)
            self.assertEqual(m["released"], "2026-08-11")
            with self.assertRaises(ProviderError):
                fal.build_payload({**p, "api_inputs": {}}, [], 0, fal.MODELS)
            with self.assertRaises(ProviderError):
                fal.build_payload(p, ["https://example.com/a.png"], 0, fal.MODELS)

    def test_ltx_reframe_placement_and_dimensions(self):
        p = dict(model="fal-ltx25-reframe", resolution="1080x1920",
                 api_inputs={"video": "https://example.com/a.mp4", "placement": {"anchor": "top"}})
        _, body = fal.build_payload(p, [], 0, fal.MODELS)
        self.assertEqual(body["aspect_ratio"], "9:16")
        self.assertEqual(body["placement"], {"anchor": "top"})
        for placement in ({"anchor": "bad"}, {"x": 0.8, "y": 0, "width": 0.5}, {"x": -1, "y": 0}):
            with self.assertRaises(ProviderError):
                fal.build_payload({**p, "api_inputs": {**p["api_inputs"], "placement": placement}}, [], 0, fal.MODELS)
        with self.assertRaises(ProviderError):
            fal.build_payload({**p, "api_inputs": {**p["api_inputs"], "aspect_ratio": "16:9"}}, [], 0, fal.MODELS)

    def test_ltx_poll_keeps_every_output(self):
        for operation, result in (("hdr", {"video": {"url": "https://cdn/a.mp4"}, "exr_frames": {"url": "https://cdn/a.zip"}}),
                                  ("alpha-gen", {"matte_video": {"url": "https://cdn/m.mp4"},
                                                 "cutout_video": {"url": "https://cdn/c.mov"}})):
            def http(method, url, **kwargs):
                self.assertEqual(method, "GET")
                return 200, json.dumps({"status": "COMPLETED"} if url.endswith("/status") else result).encode()
            state, urls = fal.poll(http, fal.BASE, "lightricks/ltx-2.5/" + operation + "::abc", "k")
            self.assertEqual(state, "completed")
            self.assertEqual(urls, [item["url"] for item in result.values()])

    def test_server_accepts_promptless_video_and_validates_source_before_queueing(self):
        import server
        from unittest.mock import patch
        p = dict(model="fal-ltx25-hdr", prompt="", refs=[], count=1,
                 api_inputs={"video": "https://example.com/source.mp4"})
        with patch.object(server, "BATCHES", {}), patch.object(server, "JOBS", {}), \
                patch.object(server, "provider_access", return_value=("base", "key")), \
                patch.object(server, "save_dir", return_value="/tmp"), patch.object(server.threading, "Thread") as thread:
            batch = server.start_batch(p)
            self.assertEqual(batch["prompt"], "")
            thread.return_value.start.assert_called_once()
            with self.assertRaises(ProviderError):
                server.start_batch({**p, "api_inputs": {}})
            self.assertEqual(len(server.BATCHES), 1)

    def test_local_image_becomes_data_uri(self):
        ref = __import__("base64").b64encode(b"\x89PNG\r\n\x1a\nimage").decode()
        path, body = fal.build_payload(dict(model="fal-flux3-image", prompt="fox", aspect="1:1", resolution="1k"),
                                       [ref], 0, fal.MODELS)
        self.assertTrue(body["image_urls"][0].startswith("data:image/png;base64,"))

    def test_queue_submit_and_poll(self):
        calls = []
        def http(method, url, **kwargs):
            calls.append((method, url, kwargs["headers"]["Authorization"]))
            if method == "POST":
                return 200, json.dumps({"request_id": "abc-123"}).encode()
            if url.endswith("/status"):
                return 200, b'{"status":"COMPLETED"}'
            return 200, b'{"images":[{"url":"https://example.com/output.png"}]}'
        rid = fal.submit(http, fal.BASE, "blackforestlabs/flux-3/text-to-image", {"prompt": "fox"}, "secret")
        self.assertEqual(fal.poll(http, fal.BASE, rid, "secret"),
                         ("completed", ["https://example.com/output.png"]))
        self.assertTrue(all(auth == "Key secret" for _, _, auth in calls))
        self.assertTrue(all(url.startswith("https://queue.fal.run/") for _, url, _ in calls))
        # Status and result live under owner/app, without the endpoint's sub-path (fal_client's AppId).
        self.assertEqual([url for m, url, _ in calls if m == "GET"],
                         ["https://queue.fal.run/blackforestlabs/flux-3/requests/abc-123/status",
                          "https://queue.fal.run/blackforestlabs/flux-3/requests/abc-123"])
        calls.clear()
        fal.poll(http, fal.BASE, fal.submit(http, fal.BASE, "google/nano-banana-3/edit", {}, "secret"), "secret")
        self.assertEqual(calls[1][1], "https://queue.fal.run/google/nano-banana-3/requests/abc-123/status")
        self.assertEqual(fal._queue_app("workflows/owner/app/sub"), "workflows/owner/app")
        with self.assertRaises(ProviderError):
            fal.poll(http, fal.BASE, "https://evil.example/requests/abc", "secret")

    def test_recent_models_and_unit_price_are_free_reads(self):
        calls = []

        def http(method, url, **kw):
            calls.append((method, url))
            if "/models/pricing" in url:
                return 200, json.dumps({"prices": [{"endpoint_id": "a/new-image", "unit_price": 0.02, "unit": "image",
                                                    "currency": "USD"}]}).encode()
            return 200, json.dumps({"models": [
                {"endpoint_id": "a/new-image", "metadata": {"display_name": "New Image", "category": "text-to-image",
                                                            "date": "2026-11-07T00:00:00Z"}},
                {"endpoint_id": "a/chat", "metadata": {"display_name": "Chat", "category": "llm", "date": "2026-11-07T00:00:00Z"}},
                {"endpoint_id": "a/no-meta"}], "has_more": True}).encode()
        self.assertEqual(fal.recent_models(http, fal.BASE, "k"), [{"id": "a/new-image", "name": "New Image",
            "type": "text-to-image", "date": "2026-11-07T00:00:00Z", "provider": "fal"}])
        self.assertEqual(fal.live_unit_price(http, fal.BASE, "k", "a/new-image"), (0.02, "image"))
        self.assertTrue(all(m == "GET" for m, _ in calls))
        self.assertIn("sort=recent", calls[0][1])

    def test_prices_are_read_in_batches_of_fifty_and_reused_for_a_day(self):
        calls = []

        def http(method, url, **kw):
            calls.append(url)
            ids = url.split("endpoint_id=", 1)[1].split(",")
            return 200, json.dumps({"prices": [{"endpoint_id": e, "unit_price": 0.01, "unit": "image",
                                                "currency": "USD"} for e in ids]}).encode()
        endpoints = [f"a/model-{i}" for i in range(60)]
        found = fal.live_unit_prices(http, fal.BASE, "k", endpoints + endpoints[:5])
        self.assertEqual(len(found), 60)
        self.assertEqual(len(calls), 2)   # 60 endpoints: one request of 50 and one of 10
        self.assertEqual(fal.live_unit_price(http, fal.BASE, "k", "a/model-7"), (0.01, "image"))
        self.assertEqual(len(calls), 2)   # read within the day: no new request

    def test_a_refused_price_read_falls_back_to_the_last_known_price(self):
        ok = lambda method, url, **kw: (200, json.dumps({"prices": [
            {"endpoint_id": "a/m", "unit_price": 0.03, "unit": "image", "currency": "USD"}]}).encode())
        busy = lambda method, url, **kw: (429, json.dumps({"detail": "Too Many Requests"}).encode())
        with self.assertRaisesRegex(ProviderError, "Too Many Requests"):
            fal.live_unit_price(busy, fal.BASE, "k", "a/m")   # nothing known yet
        fal.live_unit_price(ok, fal.BASE, "k", "a/m")
        fal._prices["a/m"] = (0.03, "image", 0)   # fetched long ago
        self.assertEqual(fal.live_unit_price(busy, fal.BASE, "k", "a/m"), (0.03, "image"))

    def test_price_uses_live_base_rate_and_resolution_factor(self):
        def http(method, url, **kwargs):
            self.assertIn("/models/pricing?endpoint_id=", url)
            return 200, b'{"prices":[{"unit_price":0.035,"unit":"seconds","currency":"USD"}]}'
        q = fal.estimate_cost(http, fal.BASE, "secret", fal.MODELS["fal-h3-max"],
                              dict(resolution="768P", aspect="auto", duration=5), 0, 2)
        self.assertAlmostEqual(q["total_after_discount_usd"], 0.56)


    def test_seedream_us_payloads_match_the_published_schemas(self):
        for key, operation, refs in (
                ("fal-seedream5-pro-us", "text-to-image", []),
                ("fal-seedream5-pro-us-edit", "edit", ["https://example.com/ref.png"])):
            m = fal.MODELS[key]
            p = dict(model=key, prompt="A ceramic bowl", options={})
            path, body = fal.build_payload(p, refs, 0, fal.MODELS)
            self.assertEqual(path, "bytedance/seedream/v5/pro/us/" + operation)
            allowed = {"prompt", "image_size", "output_format", "sync_mode", "num_images", "watermark",
                       "enable_safety_checker", "enhance_prompt_mode"} | ({"background", "image_urls"} if refs else set())
            self.assertEqual(set(body), allowed)
            self.assertEqual(body["output_format"], "png")
            self.assertIs(body["sync_mode"], False)
            self.assertEqual(body["num_images"], 1)
            self.assertIs(body["watermark"], False)
            self.assertIs(body["enable_safety_checker"], True)
            self.assertEqual(body["enhance_prompt_mode"], "standard")
            self.assertEqual(m["released"], "2026-07-08")
            self.assertEqual(m["family"], "seedream-5-pro")
            self.assertEqual(m["base_price"], 0.0675)
            self.assertFalse(m["default_visible"])
            if operation == "edit":
                self.assertEqual(body["image_urls"], refs)
                self.assertEqual(body["image_size"], "auto_1.5K")   # edit defaults to auto
                self.assertEqual(body["background"], "opaque")
            else:
                self.assertEqual(body["image_size"], {"width": 1536, "height": 1536})   # 1:1 at 1.5k

    def test_seedream_us_dimensions_stay_inside_the_price_tier(self):
        m = fal.MODELS["fal-seedream5-pro-us"]
        for resolution in m["resolutions"]:
            tier = {"1k": 1024**2, "1.5k": 1536**2, "2k": 2048**2}[resolution]
            for aspect in m["aspects"]:
                _, body = fal.build_payload(dict(model="fal-seedream5-pro-us", prompt="A bowl",
                                                 aspect=aspect, resolution=resolution, options={}), [], 0, fal.MODELS)
                w, h = body["image_size"].values()
                self.assertTrue(921600 <= w * h <= tier, (aspect, resolution, w, h))
                self.assertTrue(w % 16 == 0 and h % 16 == 0 and min(w, h) >= 256)
            _, body = fal.build_payload(dict(model="fal-seedream5-pro-us-edit", prompt="A bowl", aspect="auto",
                                             resolution=resolution, options={}),
                                        ["https://example.com/a.png"], 0, fal.MODELS)
            self.assertEqual(body["image_size"], {"1k": "auto_1K", "1.5k": "auto_1.5K", "2k": "auto_2K"}[resolution])

    def test_seedream_us_transparent_needs_one_alpha_reference_and_png(self):
        base = dict(model="fal-seedream5-pro-us-edit", prompt="A bowl", options={"background": "transparent"})
        with self.assertRaisesRegex(ProviderError, "PNG"):
            fal.build_payload({**base, "format": "jpeg"}, ["https://example.com/a.png"], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "exactly one"):
            fal.build_payload(base, ["https://example.com/a.png"] * 2, 0, fal.MODELS)
        _, body = fal.build_payload(base, ["https://example.com/a.png"], 0, fal.MODELS)
        self.assertEqual(body["background"], "transparent")

    def test_seedream_us_rejects_invalid_inputs_before_submit(self):
        defaults = dict(model="fal-seedream5-pro-us", prompt="A ceramic bowl")
        for changes, refs in (
                ({}, ["https://example.com/a.png"]),
                ({"model": "fal-seedream5-pro-us-edit"}, []),
                ({"model": "fal-seedream5-pro-us-edit"}, ["https://example.com/a.png"] * 11),
                ({"resolution": "4k"}, []), ({"format": "webp"}, []), ({"prompt": ""}, []),
                ({"options": {"watermark": "false"}}, []),
                ({"options": {"enhance_prompt_mode": "turbo"}}, [])):
            with self.subTest(changes=changes, refs=len(refs)), self.assertRaises(ProviderError):
                fal.build_payload({**defaults, **changes}, refs, 0, fal.MODELS)

    def test_seedream_us_live_prices_double_above_1536_and_charge_extra_refs(self):
        rate = .0675
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            return 200, json.dumps({"prices": [{"unit_price": rate, "unit": "units", "currency": "USD"}]}).encode()
        for key, n_refs, resolution, expected in (
                ("fal-seedream5-pro-us", 0, "1.5k", .0675),
                ("fal-seedream5-pro-us", 0, "2k", .135),
                ("fal-seedream5-pro-us-edit", 1, "1.5k", .0675),
                ("fal-seedream5-pro-us-edit", 2, "1.5k", .072),
                ("fal-seedream5-pro-us-edit", 10, "2k", .1755)):
            with self.subTest(key=key, resolution=resolution, n_refs=n_refs):
                m = fal.MODELS[key]
                q = fal.estimate_cost(http, fal.BASE, "k", m, dict(resolution=resolution, options={}), n_refs, 2)
                self.assertAlmostEqual(q["unit_list_usd"], expected)
                self.assertAlmostEqual(q["total_after_discount_usd"], expected * 2)
        rate = .05   # a live price drop updates the quote
        fal._prices.clear()   # the next daily price check reads it
        q = fal.estimate_cost(http, fal.BASE, "k", fal.MODELS["fal-seedream5-pro-us"], dict(resolution="2k"), 0, 1)
        self.assertAlmostEqual(q["unit_list_usd"], .10)

    def test_hunyuan3d_maps_slots_to_named_views_and_defaults_best(self):
        key = "fal-hunyuan3d-36"
        m = fal.MODELS[key]
        self.assertEqual(m["released"], "2026-11-27")
        self.assertEqual(m["family"], "hunyuan-3d-3.6-image-to-3d")
        front, back, top = "https://example.com/f.png", "https://example.com/b.png", "https://example.com/t.png"
        p = dict(model=key, options={}, refs=[{"slot": 0}, {"slot": 1}, {"slot": 4}])
        path, body = fal.build_payload(p, [front, back, top], 0, fal.MODELS)
        self.assertEqual(path, "hunyuan-3d/v3.6/image-to-3d")
        self.assertEqual(body["image_url"], front)
        self.assertEqual(body["view_images"], [{"view": "back", "image_url": back}, {"view": "top", "image_url": top}])
        self.assertEqual(body["generate_type"], "Normal")
        self.assertEqual(body["face_count"], 2000000)
        self.assertIs(body["enable_pbr"], True)          # free upgrade, verified against the page price
        self.assertEqual(body["texture_resolution"], "8k")
        self.assertEqual(body["texture_format"], "png")
        # a gap (front + top only) keeps the top view in its own field
        _, body = fal.build_payload(dict(model=key, options={}, refs=[{"slot": 0}, {"slot": 4}]),
                                    [front, top], 0, fal.MODELS)
        self.assertEqual(body["view_images"], [{"view": "top", "image_url": top}])
        # callers without slot info fill views in order from the front
        _, body = fal.build_payload(dict(model=key, options={}), [front, back], 0, fal.MODELS)
        self.assertEqual(body["view_images"], [{"view": "back", "image_url": back}])

    def test_hunyuan3d_requires_a_front_view_and_valid_options(self):
        key = "fal-hunyuan3d-36"
        with self.assertRaisesRegex(ProviderError, "front view"):
            fal.build_payload(dict(model=key, options={}), [], 0, fal.MODELS)
        with self.assertRaisesRegex(ProviderError, "front view"):
            fal.build_payload(dict(model=key, options={}, refs=[{"slot": 1}]),
                              ["https://example.com/b.png"], 0, fal.MODELS)
        with self.assertRaises(ProviderError):
            fal.build_payload(dict(model=key, options={}), ["https://example.com/a.png"] * 9, 0, fal.MODELS)
        for options in ({"face_count": 2000001}, {"face_count": 999}, {"face_count": 1000.5},
                        {"generate_type": "bad"}, {"enable_pbr": "yes"}, {"texture_resolution": "16k"},
                        {"ao_strength": 1.5}):
            with self.subTest(options=options), self.assertRaises(ProviderError):
                fal.build_payload(dict(model=key, options=options), ["https://example.com/a.png"], 0, fal.MODELS)

    def test_hunyuan3d_estimate_scales_the_page_rate_by_views_and_type(self):
        rate = .02
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            return 200, json.dumps({"prices": [{"unit_price": rate, "unit": "units", "currency": "USD"}]}).encode()
        m = fal.MODELS["fal-hunyuan3d-36"]
        for n_refs, options, expected in ((1, {}, 1.40), (2, {}, 2.00),
                                          (1, {"generate_type": "Geometry"}, 0.60),
                                          (2, {"generate_type": "Geometry"}, 0.80)):
            with self.subTest(n_refs=n_refs, options=options):
                q = fal.estimate_cost(http, fal.BASE, "k", m, dict(options=options), n_refs, 1)
                self.assertAlmostEqual(q["unit_list_usd"], expected)
        rate = .01   # a live rate drop halves the estimate
        fal._prices.clear()   # the next daily price check reads it
        q = fal.estimate_cost(http, fal.BASE, "k", m, dict(options={}), 1, 1)
        self.assertAlmostEqual(q["unit_list_usd"], 0.70)

    def test_hunyuan3d_poll_keeps_the_glb_and_companion_files(self):
        result = {"model_glb": {"url": "https://cdn/model.glb"}, "model_obj_zip": {"url": "https://cdn/model.zip"},
                  "thumbnail": {"url": "https://cdn/thumb.png"}}
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            return 200, json.dumps({"status": "COMPLETED"} if url.endswith("/status") else result).encode()
        state, urls = fal.poll(http, fal.BASE, "hunyuan-3d/v3.6/image-to-3d::abc", "k")
        self.assertEqual(state, "completed")
        self.assertEqual(urls, ["https://cdn/model.glb", "https://cdn/model.zip", "https://cdn/thumb.png"])
        def empty(method, url, **kwargs):
            return 200, json.dumps({"status": "COMPLETED"} if url.endswith("/status") else {}).encode()
        with self.assertRaisesRegex(ProviderError, "3D files"):
            fal.poll(empty, fal.BASE, "hunyuan-3d/v3.6/image-to-3d::abc", "k")

    def test_new_endpoints_reach_update_checks_and_3d_category_is_watched(self):
        import server
        endpoints = {fal.MODELS[k]["endpoint"] for k in ("fal-hunyuan3d-36", "fal-seedream5-pro-us", "fal-seedream5-pro-us-edit")}
        self.assertLessEqual(endpoints, set(server.provider_price_endpoints(fal).values()))
        category = {"hunyuan-3d/v3.6/image-to-3d": "image-to-3d",
                    "bytedance/seedream/v5/pro/us/text-to-image": "text-to-image",
                    "bytedance/seedream/v5/pro/us/edit": "image-to-image"}
        def http(method, url, **kwargs):
            self.assertEqual(method, "GET")
            return 200, json.dumps({"models": [
                {"endpoint_id": e, "metadata": {"display_name": e, "category": category[e],
                                                "date": "2026-11-25T00:00:00Z"}} for e in sorted(endpoints)]}).encode()
        self.assertEqual({m["id"] for m in fal.recent_models(http, fal.BASE, "k")}, endpoints)


class NanoBanana3Tests(unittest.TestCase):
    def setUp(self):
        fal._prices.clear()

    """google/nano-banana-3 endpoints, schemas read 2026-12-08; no network or paid calls."""
    REF = "https://example.com/a.png"

    def build(self, key, refs=0, **p):
        p = dict(model=key, prompt=p.pop("prompt", "a fox"), **p)
        return fal.build_payload(p, [self.REF] * refs, 0, fal.MODELS)

    def test_catalog_entries_are_opt_in_with_the_google_release_date(self):
        import server
        keys = [k for k in fal.MODELS if k.startswith("fal-nano-banana3")]
        self.assertEqual(len(keys), 7)   # text-to-image and edit share one entry
        endpoints = {fal.MODELS[k][e] for k in keys for e in ("endpoint", "edit_endpoint")}
        self.assertEqual(endpoints, {"google/nano-banana-3", "google/nano-banana-3/edit", "google/nano-banana-3/upsample",
                                     "google/nano-banana-3/svg-layering", "google/nano-banana-3/segment",
                                     "google/nano-banana-3/layer-decomposition", "google/nano-banana-3/dense-perception",
                                     "google/nano-banana-3/video-to-image"})
        for k in keys:
            self.assertEqual(fal.MODELS[k]["released"], "2026-12-08")   # Gemini API changelog: GA 2026-12-08
            self.assertFalse(fal.MODELS[k]["default_visible"])
            self.assertNotIn(k, server.DEFAULT_VISIBLE_MODELS)
        # Google: up to 14 references, "Up to 10 images of objects with high-fidelity".
        for k in ("fal-nano-banana3", "fal-nano-banana3-svg", "fal-nano-banana3-video"):
            self.assertEqual((fal.MODELS[k]["max_refs"], fal.MODELS[k]["priority_refs"]), (14, 10))

    def test_generate_and_edit_routes(self):
        path, body = self.build("fal-nano-banana3")
        self.assertEqual(path, "google/nano-banana-3")
        self.assertEqual((body["resolution"], body["aspect_ratio"], body["output_format"]), ("1K", "auto", "png"))
        self.assertEqual((body["safety_tolerance"], body["thinking_level"], body["num_images"]), ("6", "high", 1))
        self.assertIs(body["sync_mode"], False)
        self.assertNotIn("image_urls", body)
        self.assertNotIn("system_prompt", body)
        path, body = self.build("fal-nano-banana3", 2, resolution="8k", aspect="8:1",
                                options={"mask_image_url": "https://example.com/m.png"})
        self.assertEqual((path, body["image_urls"], body["resolution"], body["aspect_ratio"]),
                         ("google/nano-banana-3/edit", [self.REF] * 2, "8K", "8:1"))
        self.assertEqual(body["mask_image_url"], "https://example.com/m.png")
        path, body = self.build("fal-nano-banana3", options={"video_url": "https://youtu.be/x"})
        self.assertEqual(path, "google/nano-banana-3/edit")   # video or PDF context alone goes to edit
        self.assertNotIn("image_urls", body)
        with self.assertRaisesRegex(ProviderError, "base image"):
            self.build("fal-nano-banana3", options={"mask_image_url": "https://example.com/m.png"})
        with self.assertRaisesRegex(ProviderError, "PNG"):
            self.build("fal-nano-banana3", format="jpeg", options={"background": "transparent"})
        with self.assertRaisesRegex(ProviderError, "1 to 6"):
            self.build("fal-nano-banana3", options={"safety_tolerance": 7})
        with self.assertRaisesRegex(ProviderError, "Prompt"):
            self.build("fal-nano-banana3", prompt=" ")

    def test_thinking_defaults_to_high(self):
        # High costs the same as medium on fal, so every endpoint with a thinking level starts at high.
        for k, m in fal.MODELS.items():
            for o in m.get("options") or []:
                if o["key"] == "thinking_level":
                    self.assertEqual(o["default"], "high", k)

    def test_video_to_image_needs_a_video(self):
        path, body = self.build("fal-nano-banana3-video", 1, options={"video_url": "https://youtu.be/abc"})
        self.assertEqual((path, body["video_url"], body["image_urls"], body["num_images"], body["output_format"]),
                         ("google/nano-banana-3/video-to-image", "https://youtu.be/abc", [self.REF], 1, "png"))
        self.assertEqual((body["safety_tolerance"], body["resolution"]), ("6", "1K"))
        self.assertNotIn("enable_image_search", body)   # not in this endpoint's schema
        _, body = self.build("fal-nano-banana3-video", options={"video_url": "https://example.com/v.mp4"})
        self.assertNotIn("image_urls", body)
        with self.assertRaisesRegex(ProviderError, "video URL"):
            self.build("fal-nano-banana3-video")
        with self.assertRaisesRegex(ProviderError, "Prompt"):
            self.build("fal-nano-banana3-video", prompt="", options={"video_url": "https://youtu.be/abc"})

    def test_tool_endpoints(self):
        path, body = self.build("fal-nano-banana3-upsample", 3, prompt="")
        self.assertEqual((path, body["image_urls"], body["resolution"]), ("google/nano-banana-3/upsample", [self.REF] * 3, "2K"))
        self.assertNotIn("aspect_ratio", body)
        self.assertNotIn("prompt", body)
        with self.assertRaisesRegex(ProviderError, "between 1 and 14"):
            self.build("fal-nano-banana3-upsample", 0, prompt="")
        path, body = self.build("fal-nano-banana3-svg", 1)
        self.assertEqual((path, body["prompt"], body["image_urls"]), ("google/nano-banana-3/svg-layering", "a fox", [self.REF]))
        self.assertNotIn("output_format", body)
        path, body = self.build("fal-nano-banana3-segment", 2, prompt="", options={"objects": "red car; the dog ;"})
        self.assertEqual((body["objects"], body["image_url"], body["marked_image_url"], body["placement"]),
                         (["red car", "the dog"], self.REF, self.REF, "original"))
        self.assertNotIn("prompt", body)
        with self.assertRaisesRegex(ProviderError, "Name the objects"):
            self.build("fal-nano-banana3-segment", 1, prompt="")
        self.build("fal-nano-banana3-segment", 1, prompt="the cup on the left")   # instructions alone are enough
        _, body = self.build("fal-nano-banana3-layers", 1, prompt="")
        self.assertEqual((body["num_layers"], body["thinking_level"], body["resolution"]), (4, "high", "2K"))
        _, body = self.build("fal-nano-banana3-layers", 1, prompt="", options={"layers": "sky; tree; bird"})
        self.assertEqual(body["layers"], ["sky", "tree", "bird"])
        self.assertNotIn("num_layers", body)
        with self.assertRaisesRegex(ProviderError, "3 to 6"):
            self.build("fal-nano-banana3-layers", 1, prompt="", options={"layers": "sky; tree"})
        path, body = self.build("fal-nano-banana3-perception", 1, prompt="", options={"task": "surface_normals"})
        self.assertEqual((path, body["task"], body["image_url"]), ("google/nano-banana-3/dense-perception", "surface_normals", self.REF))
        self.assertNotIn("target", body)

    def test_estimates_follow_token_rates_and_the_live_unit_price(self):
        def http(rate):
            def send(method, url, **kwargs):
                self.assertEqual(method, "GET")
                self.assertIn("google/nano-banana-3", url)
                return 200, json.dumps({"prices": [{"unit_price": rate, "unit": "units", "currency": "USD"}]}).encode()
            return send
        quote = lambda key, n, rate=1, **p: fal.estimate_cost(http(rate), fal.BASE, "k", fal.MODELS[key],
                                                              dict(options={}, **p), n, 1)
        out = {"1k": 1120, "2k": 1680, "4k": 3780, "8k": 11340}
        for res, tokens in out.items():
            q = quote("fal-nano-banana3", 0, resolution=res, prompt="")
            self.assertAlmostEqual(q["unit_list_usd"], round((tokens * 35.294 + 1.764) / 1e6, 6))
        q = quote("fal-nano-banana3", 2, resolution="2k", prompt="")
        self.assertAlmostEqual(q["unit_list_usd"], round((1680 * 35.294 + 2 * 1120 * 1.764 + 1.764) / 1e6, 6))
        q = quote("fal-nano-banana3-upsample", 3, resolution="4k")
        self.assertAlmostEqual(q["unit_list_usd"], round(3 * (3780 * 35.294 + 1120 * 1.764) / 1e6, 6))
        self.assertTrue(q["upper_bound"])
        q = fal.estimate_cost(http(1), fal.BASE, "k", fal.MODELS["fal-nano-banana3-layers"],
                              dict(options={"num_layers": 5}), 1, 1)
        self.assertAlmostEqual(q["unit_list_usd"], round((5 * 1680 * 35.294 + 1120 * 1.764) / 1e6, 6))
        q = quote("fal-nano-banana3-perception", 1, rate=.5)   # a fal price change scales the quote
        self.assertAlmostEqual(q["unit_list_usd"], round(.5 * (1680 * 35.294 + 1120 * 1.764) / 1e6, 6))

    def test_poll_keeps_layers_and_the_svg_with_its_preview(self):
        def run(result):
            replies = iter([{"status": "COMPLETED"}, result])
            http = lambda *a, **kw: (200, json.dumps(next(replies)).encode())
            return fal.poll(http, fal.BASE, "google/nano-banana-3/svg-layering::abc", "k")
        layers = [{"url": f"https://v3.fal.media/l{i}.png"} for i in range(4)]
        self.assertEqual(run({"layers": layers})[1], [x["url"] for x in layers])
        self.assertEqual(run({"svg": {"url": "https://v3.fal.media/a.svg"}, "preview_image": {"url": "https://v3.fal.media/a.png"}})[1],
                         ["https://v3.fal.media/a.svg", "https://v3.fal.media/a.png"])
        self.assertEqual(run({"image": {"url": "https://v3.fal.media/d.png"}, "task": "metric_depth"})[1],
                         ["https://v3.fal.media/d.png"])


if __name__ == "__main__":
    unittest.main()

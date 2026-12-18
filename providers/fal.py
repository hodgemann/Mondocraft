"""Curated fal image/video endpoints. Docs: https://fal.ai/docs/authentication (2026-11-06).

The saved connection is the Platform API at https://api.fal.ai/v1. Jobs use
https://queue.fal.run/<endpoint>; the platform URL is used for live prices.
"""
from __future__ import annotations

import base64
import json
import math
import re
import threading
import time
from urllib.parse import quote

from providers import IDEOGRAM_ASPECTS, IDEOGRAM_EDIT_OPTIONS, IDEOGRAM_QUALITY, ProviderError

KEY_NAME = "fal"
DISPLAY_NAME = "fal"
BASE = "https://api.fal.ai/v1"
API_HOSTS = ("api.fal.ai",)
KEY_PAGE = "https://fal.ai/dashboard/keys"
MODEL_OVERRIDES_FILE = "models_override_fal.json"
DEFAULT_DISCOUNTS = {}
ADVANCED_OPTIONS = {}
REF_FIELDS = ("image_urls", "image_url", "start_image_url", "end_image_url", "keyframes", "video_url",
              "reference_image_urls", "style_image_url", "subject_image_url", "mask_url", "view_images",
              "image_references", "video_references", "audio_references")
URL_TTL = None

IMAGE_ASPECTS = ["21:9", "2:1", "16:9", "3:2", "7:5", "4:3", "5:4", "1:1", "4:5", "3:4", "5:7", "2:3", "9:16", "1:2"]
VIDEO_ASPECTS = ["auto", "21:9", "2:1", "16:9", "4:3", "1:1", "3:4", "9:16"]

# https://fal.ai/models/ideogram/v4.6 and /edit, https://ideogram.ai/models/4.6/
def _ideogram46(edit=False):
    endpoint = "ideogram/v4.6" + ("/edit" if edit else "")
    options = [
        dict(key="quality", label="Quality", type="select", choices=IDEOGRAM_QUALITY, default="medium"),
        dict(key="background", label="Background", type="select", choices=["auto", "opaque", "transparent"], default="auto"),
        dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True),
    ]
    if edit:
        options += IDEOGRAM_EDIT_OPTIONS + [
            dict(key="context_window", label="Context window", type="select", choices=["none", "auto"], default="none"),
            dict(key="context_window_box", label="Context window box", type="text", default="",
                 placeholder='{"x_min":0,"y_min":0,"x_max":1024,"y_max":1024}'),
        ]
    else:
        options.append(dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=True))
    return dict(label="Ideogram 4.6" + (" Edit" if edit else "") + " by fal", provider=KEY_NAME,
                kind="image", image_style="ideogram46", endpoint=endpoint, edit_endpoint=endpoint if edit else "",
                released="2026-11-19", max_refs=5 if edit else 0, needs_image=edit,
                aspects=["auto"] + IMAGE_ASPECTS, default_aspect="auto" if edit else "1:1", resolutions=["1k", "2k", "4k"],
                default_resolution="2k", formats=[], seed=True, negative=False, sequential=False,
                count_per_request=1, remote_price=True, default_visible=False, options=options, ref_tag="image {n}")


# https://fal.ai/models/kling/v4/long-image and https://fal.ai/learn/tools/kling-image-4-prompting-guide
_KLING_LONG = dict(label="Kling Image V4 Long Image by fal", provider=KEY_NAME, kind="image",
                   image_style="kling-long", endpoint="kling/v4/long-image", edit_endpoint="",
                   released="2026-11-17", max_refs=3, aspects=["auto"], default_aspect="auto", no_aspect=True,
                   resolutions=["1k", "2k"], default_resolution="1k", formats=[], seed=False, negative=False,
                   sequential=False, count_per_request=1, remote_price=True, default_visible=False, ref_tag="@Image{n}",
                   options=[
                       dict(key="skill", label="Page type", type="select", choices=["webpage", "ecommerce"], default="webpage"),
                       dict(key="length", label="Page length", type="select", choices=["short", "medium", "long"], default="medium"),
                       dict(key="style_image_url", label="Style image URL", type="text", default=""),
                       dict(key="subject_image_url", label="Subject image URL", type="text", default=""),
                   ])
_KLING_LONG_PRICES = {"webpage": (.549, .596), "short": (.235, .282), "medium": (.470, .549), "long": (.784, .862)}


def _kling_long_payload(m, p, refs):
    opts = p.get("options") or {}
    skill = opts.get("skill", "webpage")
    res = p.get("resolution") or m["default_resolution"]
    if skill not in ("webpage", "ecommerce") or res not in m["resolutions"]:
        raise ProviderError("Choose a page type and resolution offered by Kling Long Image.")
    payload = dict(prompt=p.get("prompt") or "", skill=skill, resolution=res.upper())
    if skill == "ecommerce":
        if not 1 <= len(refs) <= m["max_refs"]:
            raise ProviderError("Add 1 to 3 product images for an ecommerce page.")
        length = opts.get("length", "medium")
        if length not in ("short", "medium", "long"):
            raise ProviderError("Choose a page length offered by Kling Long Image.")
        payload.update(length=length, image_urls=[_data_uri(ref) for ref in refs])
    else:
        if refs:
            raise ProviderError("Use the style and subject URL fields for a webpage.")
        for name in ("style_image_url", "subject_image_url"):
            if value := str(opts.get(name) or "").strip():
                payload[name] = _data_uri(value)
    return m["endpoint"], payload


def _ideogram46_payload(m, p, refs, job_index):
    opts = p.get("options") or {}
    edit = m["needs_image"]
    if not int(edit) <= len(refs) <= m["max_refs"]:
        raise ProviderError(f"{m['label']} needs one source image and accepts up to four supporting images." if edit
                            else f"{m['label']} does not take reference images.")
    aspect = p.get("aspect") or m["default_aspect"]
    res = p.get("resolution") or m["default_resolution"]
    quality = opts.get("quality", "medium")
    if aspect not in m["aspects"] or res not in m["resolutions"] or quality not in IDEOGRAM_QUALITY:
        raise ProviderError("Choose an aspect ratio, resolution and quality offered by Ideogram 4.6.")
    background = opts.get("background", "auto")
    if background not in ("auto", "opaque", "transparent"):
        raise ProviderError("Choose a background offered by Ideogram 4.6.")
    payload = dict(prompt=p.get("prompt") or "", image_size="auto", quality=quality, num_images=1,
                   enable_safety_checker=bool(opts.get("enable_safety_checker", True)))
    if edit:
        refs = [_data_uri(ref) for ref in refs]
        payload["image_url"] = refs[0]
        if len(refs) > 1:
            payload["reference_image_urls"] = refs[1:]
        mask = str(opts.get("mask_url") or "").strip()
        if mask:
            if len(refs) > 4:
                raise ProviderError("With a mask, Ideogram 4.6 accepts up to three supporting images.")
            payload["mask_url"] = _data_uri(mask)
        precision = opts.get("edit_precision", "regular")
        if precision not in ("regular", "high"):
            raise ProviderError("Choose an edit precision offered by Ideogram 4.6.")
        payload["edit_precision"] = precision
        if precision == "high":
            _ideogram_context(payload, opts)
        else:
            if background != "auto":
                payload["background"] = background
        explicit_size = not mask and precision == "regular"
    else:
        payload["enable_prompt_expansion"] = bool(opts.get("enable_prompt_expansion", True))
        if background != "auto":
            payload["background"] = background
        explicit_size = True
    if explicit_size and aspect != "auto":
        a, b = map(int, aspect.split(":"))
        side = {"1k": 1024, "2k": 2048, "4k": 4096}[res]
        if res == "4k" and quality == "very_low":
            raise ProviderError("Very low quality supports up to 2K.")
        # fal requires multiples of 32 and bills by area. Round down to stay within the selected tier.
        payload["image_size"] = dict(width=min(4096, int(side * math.sqrt(a / b) // 32) * 32),
                                     height=min(4096, int(side * math.sqrt(b / a) // 32) * 32))
    if p.get("seed") not in (None, ""):
        payload["seed"] = int(p["seed"]) + job_index
    return m["endpoint"], payload


def _ideogram_context(payload, opts):
    context = opts.get("context_window", "none")
    raw_box = opts.get("context_window_box")
    if context == "auto":
        if not payload.get("mask_url") or raw_box:
            raise ProviderError("Auto context needs a mask and cannot be combined with a context window box.")
        payload["context_window"] = context
    elif context != "none":
        raise ProviderError("Choose a context window offered by Ideogram 4.6.")
    if raw_box:
        names = ("x_min", "y_min", "x_max", "y_max")
        try:
            box = json.loads(raw_box) if isinstance(raw_box, str) else raw_box
            if not isinstance(box, dict) or set(box) != set(names) or any(type(box[k]) is not int for k in names):
                raise ValueError
            x, y, right, bottom = (box[k] for k in names)
            w, h = right - x, bottom - y
            if min(x, y) < 0 or min(w, h) < 256 or w * h > 2048**2 or max(w, h) > min(w, h) * 6:
                raise ValueError
        except ValueError:
            raise ProviderError("Enter a valid context window box.") from None
        payload["context_window_box"] = box


def _new_image_estimate(m, p, n_refs, count):
    if n_refs < 0 or n_refs > m["max_refs"]:
        raise ValueError("Reference count is outside the model's limits.")
    refs = ["https://example.com/reference.png"] * n_refs
    upper_bound = False
    if m["image_style"] == "kling-long":
        _, payload = _kling_long_payload(m, p, refs)
        tier = payload.get("length", "webpage")
        references = len(payload.get("image_urls", [])) + sum(k in payload for k in ("style_image_url", "subject_image_url"))
        unit = _KLING_LONG_PRICES[tier][payload["resolution"] == "2K"] + .003 * references
        note = "fal list price for the selected page settings and references."
    else:
        _, payload = _ideogram46_payload(m, p, refs, 0)
        size = payload["image_size"]
        quality = payload["quality"]
        source_size = size == "auto" and m["needs_image"]
        large = ((source_size and quality != "very_low") or
                 isinstance(size, dict) and size["width"] * size["height"] > 2048**2)
        small_prices = (.008, .03, .06, .22 if m["needs_image"] else .10)
        large_prices = (None, .06, .20 if m["needs_image"] else .12, .60 if m["needs_image"] else .20)
        unit = (large_prices if large else small_prices)[IDEOGRAM_QUALITY.index(quality)]
        upper_bound = source_size and large
        note = ("Upper bound: source-sized edits are quoted at the highest rate for this quality."
                if source_size and large else "fal list price for the selected size and quality.")
    return dict(unit_list_usd=round(unit, 6), count=count, total_list_usd=round(unit * count, 6),
                discount_pct=0, total_after_discount_usd=round(unit * count, 6), note=note,
                upper_bound=upper_bound)


def _image(label, text, edit, released, *, klein=False, family=None, resolutions=None):
    return dict(label=label, provider=KEY_NAME, kind="image", released=released, endpoint=text, edit_endpoint=edit,
                max_refs=10, aspects=IMAGE_ASPECTS, aspects_edit=["auto"] + IMAGE_ASPECTS,
                default_aspect="1:1", resolutions=resolutions or ["768sq", "1k", "1.5k", "2k", "4k"],
                default_resolution="1k", formats=["png", "jpeg", "webp"] if klein else ["jpeg", "png"],
                default_format="png", seed=klein, negative=False, sequential=False,
                count_per_request=1, remote_price=True, family=family,
                options=([dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=True),
                          dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True)] if klein else
                         [dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False),
                          dict(key="safety_tolerance", label="Safety tolerance (0 strictest, 4 least strict)",
                               label_key="Safety tolerance (0 strictest, {n} least strict)", label_vars={"n": 4},
                               type="number", default=2, minimum=0, maximum=4, step=1, send_default=True)]),
                ref_tag="image {n}", image_style="klein" if klein else "flux3")


# MiniMax H3 Image, standard and Highspeed. Both tiers take the same inputs (fal OpenAPI schemas read 2026-11-10):
# an exact image_size (655,360 to 20,000,000 pixels, sides up to 7745, aspect 1:3 to 3:1), up to 16 images on the
# edit endpoint ("auto" keeps the first image's aspect ratio), and prompt expansion on text-to-image only.
# fal bills them on MiniMax token usage, USD per million tokens from the model pages (2026-11-10). Highspeed lists
# no input-image rate; the standard rate stands in for it.
H3_IMAGE_TOKEN_RATES = {"standard": dict(text=2.30, image_in=1.50, image_out=3.80),
                        "highspeed": dict(text=2.30, image_in=1.50, image_out=7.60)}
H3_PIXELS_PER_TOKEN = 773      # fal's Highspeed sample: a 1536x2048 output used 4070 output image tokens
H3_EXPANDED_TEXT_TOKENS = 2738  # the same sample's input text tokens with prompt expansion on


def _h3_image(label, root, released, tier):
    return dict(label=label, provider=KEY_NAME, kind="image", released=released, endpoint=f"{root}/text-to-image",
                edit_endpoint=f"{root}/edit", max_refs=16, aspects=IMAGE_ASPECTS, aspects_edit=["auto"] + IMAGE_ASPECTS,
                default_aspect="1:1", resolutions=["1k", "2k", "4k"], default_resolution="1k",
                formats=["png", "jpeg", "webp"], default_format="png", seed=False, negative=False, sequential=False,
                count_per_request=1, remote_price=True,
                options=[dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False)],
                t2i_only_options=("enable_prompt_expansion",),
                ref_tag="Image {n}", image_style="h3", h3_tier=tier, max_side=7745)


# Schemas and prices: https://fal.ai/models/bytedance/seedream/v5.5/{operation}[/api], 2026-11-12.
# GET /models/pricing confirms $0.03 per unit for all three endpoints. Public pages specify
# $0.0405 at 2K and $0.012 per input image (per output for Edit, once per request for Layerize).
# Release: https://seed.bytedance.com/en/blog_list/visual, 2026-11-09.
# Maker guidance: https://seed.bytedance.com/en/seedream5_5; no first-N reference priority stated.
def _seedream55(operation):
    layers = operation == "layerize"
    edit = operation == "edit"
    endpoint = "bytedance/seedream/v5.5/" + operation
    options = [dict(key="watermark", label="Watermark", type="bool", default=False),
               dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True)]
    if layers:
        options += [dict(key="max_images", label="Maximum output images", type="number", default=30,
                         minimum=2, maximum=100, step=1, send_default=True),
                    dict(key="enable_text_recognition", label="Text recognition", type="bool", default=False)]
    else:
        options.append(dict(key="background", label="Background", type="select", default="auto",
                            choices=["auto", "opaque", "transparent"], help="Transparent requires PNG output."))
    return dict(label="Seedream 5.5" + (" Layerize" if layers else " Edit" if edit else "") + " by fal",
                provider=KEY_NAME, kind="image", released="2026-11-09", endpoint=endpoint,
                edit_endpoint=endpoint if layers or edit else "", image_style="seedream55", operation=operation,
                max_refs=1 if layers else 10 if edit else 0, needs_image=layers or edit,
                prompt_optional=layers, no_aspect=layers, default_visible=False,
                aspects=["auto"] if layers else (["auto"] if edit else []) + IMAGE_ASPECTS,
                aspects_edit=["auto"] + IMAGE_ASPECTS, default_aspect="auto" if layers or edit else "1:1",
                resolutions=(["auto"] if layers else []) + ["1k", "1.5k", "2k"],
                default_resolution="1.5k" if layers else "2k", formats=["png", "jpeg"], default_format="png",
                seed=False, negative=False, sequential=False, count_per_request=1, remote_price=True,
                options=options, ref_tag="image {n}")


# Seedream 5.0 Pro, US route: https://fal.ai/models/bytedance/seedream/v5/pro/us/text-to-image and /edit
# (schemas read 2026-12-01). The variant carries the base model's release, 2026-07-08. Page price: $0.0675
# per output up to 1536² pixels, double above; edit's first input image is free, each further one $0.0045.
def _seedream5_pro_us(operation):
    edit = operation == "edit"
    endpoint = "bytedance/seedream/v5/pro/us/" + operation
    options = [dict(key="watermark", label="Watermark", type="bool", default=False),
               dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True),
               dict(key="enhance_prompt_mode", label="Prompt enhancement", type="select",
                    choices=["standard", "fast"], default="standard")]
    if edit:
        options.append(dict(key="background", label="Background", type="select", default="opaque",
                            choices=["opaque", "transparent"],
                            help="Transparent needs exactly one reference image with an alpha channel, and PNG output."))
    return dict(label="Seedream 5.0 Pro" + (" Edit" if edit else "") + " by fal",
                provider=KEY_NAME, kind="image", released="2026-07-08", endpoint=endpoint,
                edit_endpoint=endpoint if edit else "", image_style="seedream-us", operation=operation,
                family="seedream-5-pro", base_price=0.0675,
                max_refs=10 if edit else 0, needs_image=edit, default_visible=False,
                aspects=(["auto"] if edit else []) + IMAGE_ASPECTS,
                aspects_edit=["auto"] + IMAGE_ASPECTS, default_aspect="auto" if edit else "1:1",
                resolutions=["1k", "1.5k", "2k"], default_resolution="1.5k",
                formats=["png", "jpeg"], default_format="png",
                seed=False, negative=False, sequential=False, count_per_request=1, remote_price=True,
                options=options, ref_tag="image {n}")


# Hunyuan 3D 3.6 image-to-3d: https://fal.ai/models/hunyuan-3d/v3.6/image-to-3d/api (schema read 2026-12-01).
# Tencent's launch 2026-11-27. Page price: Normal $1.40 single view / $2.00 multi-view, Geometry $0.60 / $0.80;
# the pricing API bills compute units at $0.02, so the estimate scales the page rate by the live unit price.
_HUNYUAN_3D_VIEWS = ["back", "left", "right", "top", "bottom", "left_front", "right_front"]


def _hunyuan3d_36():
    options = [
        dict(key="generate_type", label="Generate type", type="select", choices=["Normal", "Geometry"], default="Normal",
             help="Geometry builds the untextured shape; the texture options apply to Normal only."),
        dict(key="face_count", label="Face count", type="number", default=2000000, minimum=1000, maximum=2000000, step=1),
        dict(key="face_strict_mode", label="Face strict mode", type="bool", default=False),
        dict(key="enable_pbr", label="Enable pbr", type="bool", default=True),
        dict(key="texture_resolution", label="Texture resolution", type="select", choices=["2k", "4k", "8k"], default="8k"),
        dict(key="texture_format", label="Texture format", type="select", choices=["png", "jpeg", "jpg", "webp"], default="png"),
        dict(key="seamless_texture", label="Seamless texture", type="bool", default=False),
        dict(key="bake_lighting", label="Bake lighting", type="bool", default=False),
        dict(key="ao_strength", label="Ao strength", type="number", default=0, minimum=0, maximum=1, step="any",
             help="Ambient occlusion strength; multi-view generation only."),
    ]
    return dict(label="Hunyuan 3D 3.6 Image to 3D by fal", provider=KEY_NAME, kind="3d",
                endpoint="hunyuan-3d/v3.6/image-to-3d", released="2026-11-27",
                family="hunyuan-3d-3.6-image-to-3d", base_price=1.40,
                max_refs=8, needs_image=True, prompt_optional=True, no_aspect=True,
                aspects=["auto"], default_aspect="auto", resolutions=[], default_resolution=None,
                formats=[], seed=False, negative=False, sequential=False, count_per_request=1,
                remote_price=True, default_visible=False, options=options,
                slot_views=["front"] + _HUNYUAN_3D_VIEWS, view_names=_HUNYUAN_3D_VIEWS, priority_refs=1,
                ref_tag="image {n}")


# Nano Banana 3 (Google `gemini-nano-banana-3`, GA 2026-12-08 per https://aistudio.google.com/docs/changelog).
# Schemas: fal's published OpenAPI for google/nano-banana-3[/edit|/upsample|/svg-layering|/segment|
# /layer-decomposition|/dense-perception], read 2026-12-08. Google's image guide
# (https://aistudio.google.com/docs/image-generation, read 2026-12-08): "up to 14 reference images", of them
# "Up to 10 images of objects with high-fidelity", so slots 1-10 glow, as for Nano Banana 2.1.
# Billing (fal model pages, 2026-12-08): tokens at $1 per unit; input text and image $1.764, output text and
# thinking $8.823, output image $35.294 per million. Google's output image tokens per tier: 1K 1,120, 2K 1,680,
# 4K 3,780, 8K 11,340; an upsampled input image counts 1,120 input tokens.
NB3_ASPECTS = ["21:9", "16:9", "3:2", "4:3", "5:4", "1:1", "4:5", "3:4", "2:3", "9:16", "4:1", "1:4", "8:1", "1:8"]
NB3_RESOLUTIONS = ["1k", "2k", "4k", "8k"]
NB3_OUT_TOKENS = {"1k": 1120, "2k": 1680, "4k": 3780, "8k": 11340}
NB3_IN_IMAGE_TOKENS = 1120
NB3_RATES = dict(text_in=1.764, image_in=1.764, text_out=8.823, image_out=35.294)   # USD per million tokens
NB3_SPLIT = ";"   # list options (objects, layer descriptions) are typed as one line split on semicolons


def _nb3_thinking(default="high"):   # high costs the same as medium
    return dict(key="thinking_level", label="Thinking level", type="select",
                choices=["minimal", "medium", "high"], default=default)


def _nb3_safety():
    # Least strict by default, as for every other content filter (1.13.2).
    return dict(key="safety_tolerance", label="Safety tolerance (1 strictest, 6 least strict)",
                label_key="Safety tolerance (1 strictest, {n} least strict)", label_vars={"n": 6},
                type="number", default=6, minimum=1, maximum=6, step=1)


def _nb3(operation=None):
    """One Mondocraft model per fal endpoint family; text-to-image and edit share one entry, like FLUX."""
    root = "google/nano-banana-3"
    base = dict(provider=KEY_NAME, kind="image", released="2026-12-08", image_style="nb3",
                nb3_operation=operation or "generate", default_visible=False, negative=False, sequential=False,
                count_per_request=1, remote_price=True, ref_tag="image {n}", seed=True,
                aspects=["auto"] + NB3_ASPECTS, aspects_edit=["auto"] + NB3_ASPECTS, default_aspect="auto",
                resolutions=NB3_RESOLUTIONS, formats=[], default_format=None)
    if operation is None:
        options = [
            _nb3_thinking(),
            dict(key="background", label="Background", type="select", choices=["auto", "opaque", "transparent"],
                 default="auto", help="Transparent requires PNG output."),
            dict(key="enable_web_search", label="Web search", type="bool", default=False),
            dict(key="enable_image_search", label="Image search", type="bool", default=False),
            dict(key="limit_generations", label="One image per request", type="bool", default=True,
                 help="Ignores any number of images the prompt asks for."),
            _nb3_safety(),
            dict(key="system_prompt", label="System prompt", type="text", default="", placeholder=""),
            dict(key="mask_image_url", label="Mask image URL", type="text", default="",
                 help="White pixels are edited, black pixels are kept. Reference 1 is the base image."),
            dict(key="video_url", label="Video URL", type="text", default="",
                 help="Video file or YouTube link used as context."),
            dict(key="pdf_url", label="PDF URL", type="text", default=""),
        ]
        return dict(base, label="Nano Banana 3 by fal", endpoint=root, edit_endpoint=root + "/edit",
                    max_refs=14, priority_refs=10, default_resolution="1k", formats=["png", "jpeg", "webp"],
                    default_format="png", options=options, edit_only_options=("mask_image_url",))
    if operation == "video-to-image":
        options = [
            dict(key="video_url", label="Video URL", type="text", default="",
                 help="Video file (up to 15 MB) or YouTube link the image is made from."),
            _nb3_thinking(),
            dict(key="enable_web_search", label="Web search", type="bool", default=False),
            dict(key="limit_generations", label="One image per request", type="bool", default=True,
                 help="Ignores any number of images the prompt asks for."),
            _nb3_safety(),
            dict(key="system_prompt", label="System prompt", type="text", default="", placeholder=""),
        ]
        return dict(base, label="Nano Banana 3 Video to Image by fal", endpoint=root + "/video-to-image",
                    edit_endpoint=root + "/video-to-image", max_refs=14, priority_refs=10, default_resolution="1k",
                    formats=["png", "jpeg", "webp"], default_format="png", options=options)
    if operation == "upsample":
        return dict(base, label="Nano Banana 3 Upsample by fal", endpoint=root + "/upsample",
                    edit_endpoint=root + "/upsample", max_refs=14, needs_image=True, prompt_optional=True,
                    no_prompt=True, no_aspect=True, seed=False, aspects=["auto"], aspects_edit=["auto"],
                    resolutions=["2k", "4k", "8k"], default_resolution="2k", formats=["png", "jpeg", "webp"],
                    default_format="png", slot_labels=[], options=[_nb3_safety()])
    if operation == "svg-layering":
        return dict(base, label="Nano Banana 3 SVG Layering by fal", endpoint=root + "/svg-layering",
                    edit_endpoint=root + "/svg-layering", max_refs=14, priority_refs=10, default_resolution="1k",
                    options=[_nb3_thinking(), _nb3_safety(),
                             dict(key="system_prompt", label="System prompt", type="text", default="", placeholder="")])
    if operation == "segment":
        return dict(base, label="Nano Banana 3 Segment by fal", endpoint=root + "/segment",
                    edit_endpoint=root + "/segment", max_refs=2, needs_image=True, prompt_optional=True,
                    default_resolution="2k", slot_labels=["source", "marked"],
                    options=[dict(key="objects", label="Objects", type="text", default="", placeholder="",
                                  help="Up to 10, separated by semicolons. Each becomes its own transparent PNG."),
                             dict(key="placement", label="Placement", type="select", choices=["original", "centered"],
                                  default="original"),
                             _nb3_thinking(), _nb3_safety()])
    if operation == "layer-decomposition":
        return dict(base, label="Nano Banana 3 Layer Decomposition by fal", endpoint=root + "/layer-decomposition",
                    edit_endpoint=root + "/layer-decomposition", max_refs=1, needs_image=True, prompt_optional=True,
                    default_resolution="2k", slot_labels=["source"],
                    options=[dict(key="num_layers", label="Number of layers", type="number", default=4,
                                  minimum=3, maximum=6, step=1),
                             dict(key="layers", label="Layer descriptions", type="text", default="", placeholder="",
                                  help="3 to 6, separated by semicolons, background first. Replaces the number of layers."),
                             _nb3_thinking(), _nb3_safety()])
    if operation == "dense-perception":
        return dict(base, label="Nano Banana 3 Dense Perception by fal", endpoint=root + "/dense-perception",
                    edit_endpoint=root + "/dense-perception", max_refs=1, needs_image=True, prompt_optional=True,
                    default_resolution="2k", slot_labels=["source"],
                    options=[dict(key="task", label="Task", type="select",
                                  choices=["instance_segmentation", "metric_depth", "surface_normals"],
                                  default="instance_segmentation"),
                             dict(key="target", label="Target", type="text", default="", placeholder="",
                                  help="Object category for instance segmentation."),
                             _nb3_thinking(), _nb3_safety()])
    raise ValueError(operation)


def _nb3_list(value, label, low, high):
    items = [x.strip() for x in str(value or "").split(NB3_SPLIT) if x.strip()]
    if items and not low <= len(items) <= high:
        raise ProviderError(f"{label} takes {low} to {high} items separated by semicolons.")
    return items


def _nb3_payload(m: dict, p: dict, refs: list[str], job_index: int = 0) -> tuple[str, dict]:
    """One request per job, sync_mode off so the queue returns downloadable URLs. Validates every setting
    before any upload or paid submission."""
    op = m["nb3_operation"]
    opts = p.get("options") or {}
    if len(refs) > m["max_refs"] or (m.get("needs_image") and not refs):
        raise ProviderError(f"{m['label']} needs between {int(bool(m.get('needs_image')))} and {m['max_refs']} images.")
    payload = dict(sync_mode=False)
    for option in m["options"]:
        value = opts.get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "bool":
            if type(value) is not bool:
                raise ProviderError(f"{option['label']} must be true or false.")
        elif option["type"] == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{option['label']} must be a whole number.") from None
            if not math.isfinite(number) or not option["minimum"] <= number <= option["maximum"] or number != int(number):
                raise ProviderError(f"{option['label']} must be a whole number from {option['minimum']} to {option['maximum']}.")
            value = int(number)
        elif option.get("choices"):
            if value not in option["choices"]:
                raise ProviderError(f"Choose an offered {option['label'].lower()}.")
        else:
            value = str(value).strip()
        payload[option["key"]] = value
    payload["safety_tolerance"] = str(payload["safety_tolerance"])   # the schema's enum is "1".."6"
    res = p.get("resolution") or m["default_resolution"]
    if res not in m["resolutions"]:
        raise ProviderError("Choose a resolution offered by this model.")
    payload["resolution"] = res.upper()
    if not m.get("no_aspect"):
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect not in m["aspects"]:
            raise ProviderError("Choose an aspect ratio offered by this model.")
        payload["aspect_ratio"] = aspect
    if m["formats"]:
        fmt = p.get("format") or m["default_format"]
        if fmt not in m["formats"]:
            raise ProviderError("Choose a file format offered by this model.")
        payload["output_format"] = fmt
    refs = [_data_uri(ref) for ref in refs]
    prompt = (p.get("prompt") or "").strip()
    seed = p.get("seed") if m.get("seed") else None
    if seed not in (None, ""):
        payload["seed"] = int(seed) + job_index
    path = m["endpoint"]
    if op == "generate":
        if not prompt:
            raise ProviderError("Prompt is required.")
        for key in ("system_prompt", "mask_image_url", "video_url", "pdf_url"):
            if not payload[key]:
                del payload[key]
        if "mask_image_url" in payload and not refs:
            raise ProviderError("A mask needs the base image in reference slot 1.")
        for key in ("mask_image_url", "video_url", "pdf_url"):
            if key in payload:
                payload[key] = _data_uri(payload[key])
        if payload["background"] == "transparent" and payload["output_format"] != "png":
            raise ProviderError("Transparent requires PNG output.")
        payload.update(prompt=p.get("prompt"), num_images=1)
        if refs or "video_url" in payload or "pdf_url" in payload:
            path = m["edit_endpoint"]
            if refs:
                payload["image_urls"] = refs
    elif op == "video-to-image":
        if not prompt:
            raise ProviderError("Prompt is required.")
        if not payload["video_url"]:
            raise ProviderError("Add a video URL or YouTube link.")
        payload["video_url"] = _data_uri(payload["video_url"])
        if not payload["system_prompt"]:
            del payload["system_prompt"]
        payload.update(prompt=p.get("prompt"), num_images=1)
        if refs:
            payload["image_urls"] = refs
    elif op == "upsample":
        payload["image_urls"] = refs   # fal: "8K requires at least a 2K-tier input image"; it checks the input
    elif op == "svg-layering":
        if not prompt:
            raise ProviderError("Prompt is required.")
        if not payload["system_prompt"]:
            del payload["system_prompt"]
        payload["prompt"] = p.get("prompt")
        if refs:
            payload["image_urls"] = refs
    elif op == "segment":
        objects = _nb3_list(payload.pop("objects"), "Objects", 1, 10)
        if objects:
            payload["objects"] = objects
        payload["image_url"] = refs[0]
        if len(refs) > 1:
            payload["marked_image_url"] = refs[1]
        if prompt:
            payload["prompt"] = p.get("prompt")
        elif not objects and len(refs) < 2:
            raise ProviderError("Name the objects, add a marked image in slot 2, or write segmentation instructions.")
    elif op == "layer-decomposition":
        layers = _nb3_list(payload.pop("layers"), "Layer descriptions", 3, 6)
        if layers:
            payload["layers"] = layers
            del payload["num_layers"]
        payload["image_url"] = refs[0]
        if prompt:
            payload["prompt"] = p.get("prompt")
    else:   # dense-perception
        if not payload["target"]:
            del payload["target"]
        payload["image_url"] = refs[0]
        if prompt:
            payload["prompt"] = p.get("prompt")
    return path, payload


def _nb3_estimate(http, base, key, m, p, n_refs, count):
    """fal's token rates for the selected tier, scaled by the live price of a unit (listed at $1), so a fal price
    change moves the quote. Thinking tokens, the layered SVG text and search grounding are billed on top."""
    if n_refs < 0:
        raise ValueError("Reference count must be nonnegative.")
    _, payload = _nb3_payload(m, {**p, "prompt": "Price quote"}, ["https://example.com/ref.png"] * n_refs)
    rate, billing_unit = live_unit_price(http, base, key, m["endpoint"])
    if billing_unit != "units":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    op = m["nb3_operation"]
    out_tokens = NB3_OUT_TOKENS[payload["resolution"].lower()]
    outputs = (n_refs if op == "upsample" else
               len(payload.get("objects") or []) or 1 if op == "segment" else
               len(payload.get("layers") or []) or payload.get("num_layers", 1) if op == "layer-decomposition" else 1)
    prompt_tokens = max(1, len(p.get("prompt") or "") // 4) if op in ("generate", "svg-layering", "video-to-image") else 0
    usd = (outputs * out_tokens * NB3_RATES["image_out"] + n_refs * NB3_IN_IMAGE_TOKENS * NB3_RATES["image_in"]
           + prompt_tokens * NB3_RATES["text_in"]) / 1e6
    unit = round(rate * usd, 6)
    plural = lambda n, word: f"{n} {word}{'s' if n != 1 else ''}"
    what = {"upsample": plural(outputs, "upscaled image"), "segment": plural(outputs, "cutout"),
            "layer-decomposition": plural(outputs, "layer")}.get(op, "one image")
    inputs = f" plus {plural(n_refs, 'input image')}" if n_refs else ""
    if op == "upsample":
        note = f"Upper bound: {count} × {what} at fal's {payload['resolution']} token rate{inputs}."
    else:
        extra = ("SVG text, thinking and search tokens" if op == "svg-layering" else
                 "Video, thinking and search tokens" if op == "video-to-image" else "Thinking and search tokens")
        note = (f"Estimate: {count} × {what} at fal's {payload['resolution']} token rate{inputs}. "
                f"{extra} are billed on top.")
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note, upper_bound=op == "upsample")


def _video(label, endpoint, released, *, h3=False, turbo=False):
    max_refs = 2 if h3 else 10
    res = ["480P", "768P", "1080P"] if h3 else ["720p", "1080p"]
    options = ([dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True),
                dict(key="prompt_expansion_mode", label="Prompt expansion", type="select",
                     choices=["disabled", "balanced", "quality"], default="balanced")] if h3 else
               [dict(key="generate_audio", label="Generate audio", type="bool", default=True),
                dict(key="reasoning_level", label="Reasoning", type="select", choices=["low", "high"], default="high")])
    fields = dict(prompt=dict(type="string"), duration=dict(type="integer", minimum=2 if h3 else 5,
                                                              maximum=15 if h3 else 20),
                  resolution=dict(type="string", enum=res),
                  **{o["key"]: dict(type="boolean" if o["type"] == "bool" else "string") for o in options})
    return dict(label=label, provider=KEY_NAME, kind="video", endpoint=endpoint, released=released,
                modes=["frames"], catalog_endpoints={"text": dict(id=endpoint, required=["prompt"], fields=fields),
                                                     "frames": dict(id=endpoint, required=["prompt"], fields=fields)},
                slots={"frames": dict(kind="frames", field="image_url", max=max_refs, last=max_refs > 1)},
                mode_max={"frames": max_refs}, frames_max=max_refs, refs_max=0, refs_field=None,
                max_refs=max_refs, refs_hint="", aspects=["auto"] if h3 else VIDEO_ASPECTS,
                aspects_frames=["auto"] if h3 else VIDEO_ASPECTS, aspects_refs=["auto"],
                default_aspect="auto", resolutions=res, default_resolution=res[1] if h3 else res[0],
                durations=list(range(2 if h3 else 5, 16 if h3 else 21)), min_duration=2 if h3 else 5,
                max_duration=15 if h3 else 20, default_duration=5, formats=[], default_format=None,
                seed=True if not h3 else True, negative=False, sequential=False, count_per_request=1,
                options=options, needs_image=False, nsfw=False, remote_price=True,
                ref_tag="image {n}", video_style="h3" if h3 else "flux3max", turbo=turbo)


# FLUX 3.1 Video on fal (Black Forest Labs GA 2026-12-09): text-to-video, image-to-video (one opening frame)
# and reference-to-video (BFL's Omni Reference: 1-8 images, clips and audio in total). Schemas read 2026-12-10
# from https://fal.ai/api/openapi/queue/openapi.json?endpoint_id=blackforestlabs/flux-3.1/<endpoint>: 720p to
# 4K (1080p and up are generated at 720p and finished by the video upscaler), 5-20 seconds or auto, safety
# tolerance 0-4 default 2, and auto plus the eight aspect ratios. fal's endpoints serve the quality mode only;
# the reference-to-video schema also takes video_urls and audio_urls arrays, which the panel does not offer yet.
FLUX31_VIDEO_MAX_REFS = 8
FLUX31_VIDEO_ASPECTS = ["21:9", "2:1", "16:9", "4:3", "1:1", "3:4", "9:16", "9:21"]
FLUX31_VIDEO_RESOLUTIONS = ["720p", "1080p", "1440p", "2160p"]
# List prices per second read off the three model pages 2026-12-10: text-to-video and image-to-video
# $0.12/$0.22/$0.28/$0.41 at 720p/1080p/1440p/2160p, reference-to-video $0.13/$0.23/$0.30/$0.44 ("the price
# depends only on the selected resolution and the video length"). The pricing API's base rate is the 720p rate,
# promo-discounted during BFL's launch (50% off December 9-23, 2026), so the estimate scales the live rate by
# these list-price ratios; a price change or the promo ending moves the quote with it.
FLUX31_VIDEO_TIERS = {"720p": 1, "1080p": .22 / .12, "1440p": .28 / .12, "2160p": .41 / .12}
FLUX31_VIDEO_R2V_TIERS = {"720p": 1, "1080p": .23 / .13, "1440p": .30 / .13, "2160p": .44 / .13}


def _flux31_video_fields(**media) -> dict:
    """One FLUX 3.1 Video endpoint's inputs as the page reads them."""
    return dict(prompt=dict(type="string"),
                aspect_ratio=dict(type="string", enum=["auto"] + FLUX31_VIDEO_ASPECTS, default="auto"),
                resolution=dict(type="string", enum=FLUX31_VIDEO_RESOLUTIONS, default="720p"),
                duration=dict(type="integer", minimum=5, maximum=20),
                safety_tolerance=dict(type="integer", minimum=0, maximum=4, default=2),
                **media)


def _flux31_video():
    root = "blackforestlabs/flux-3.1"
    aspects = ["auto"] + FLUX31_VIDEO_ASPECTS
    return dict(label="FLUX 3.1 Video by fal", provider=KEY_NAME, kind="video",
                endpoint=root + "/text-to-video", released="2026-12-09", video_style="flux31",
                modes=["frames", "refs"],
                catalog_endpoints={"text": dict(id=root + "/text-to-video", required=["prompt"],
                                                fields=_flux31_video_fields()),
                                   "frames": dict(id=root + "/image-to-video", required=["prompt", "image_url"],
                                                  fields=_flux31_video_fields(image_url=dict(type="string"))),
                                   "refs": dict(id=root + "/reference-to-video", required=["prompt"],
                                                fields=_flux31_video_fields(
                                                    image_urls=dict(type="array", maxItems=FLUX31_VIDEO_MAX_REFS,
                                                                    items_type="string")))},
                slots={"frames": dict(kind="frames", field="image_url", max=1),
                       "refs": dict(kind="list", field="image_urls", max=FLUX31_VIDEO_MAX_REFS)},
                mode_max={"frames": 1, "refs": FLUX31_VIDEO_MAX_REFS},
                frames_max=1, refs_max=FLUX31_VIDEO_MAX_REFS, refs_field="image_urls",
                max_refs=FLUX31_VIDEO_MAX_REFS, refs_hint="",
                aspects=aspects, aspects_frames=aspects, aspects_refs=aspects, default_aspect="auto",
                resolutions=FLUX31_VIDEO_RESOLUTIONS, default_resolution="720p",
                durations=list(range(5, 21)), min_duration=5, max_duration=20, default_duration=5,
                formats=[], default_format=None, seed=False, negative=False, sequential=False,
                count_per_request=1,
                options=[dict(key="safety_tolerance", label="Safety tolerance (0 strictest, 4 least strict)",
                              label_key="Safety tolerance (0 strictest, {n} least strict)", label_vars={"n": 4},
                              type="number", default=2, minimum=0, maximum=4, step=1, send_default=True)],
                needs_image=False, nsfw=False, remote_price=True, ref_tag="image {n}")


def _flux31_video_mode(m: dict, p: dict) -> str:
    modes = m.get("modes", ["frames"])
    chosen = p.get("ref_mode")
    return chosen if chosen in modes else ("refs" if "refs" in modes else modes[0])


def _flux31_video_endpoint(m: dict, p: dict, n_refs: int) -> str:
    """The endpoint a request bills on: text-to-video without media, image-to-video for a single opening frame,
    reference-to-video for 1-8 Omni Reference images."""
    if not n_refs:
        return m["endpoint"]
    return ("blackforestlabs/flux-3.1/image-to-video" if _flux31_video_mode(m, p) != "refs" and n_refs == 1
            else "blackforestlabs/flux-3.1/reference-to-video")


def _flux31_video_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """FLUX 3.1 Video: text to video with no media, one opening image on image-to-video, or 1-8 reference
    images on reference-to-video (BFL's Omni Reference)."""
    mode = _flux31_video_mode(m, p)
    if mode == "frames" and len(refs) > 1:
        raise ProviderError(f"{m['label']} animates one start frame: use References mode for more images.")
    if len(refs) > FLUX31_VIDEO_MAX_REFS:
        raise ProviderError(f"{m['label']} accepts at most {FLUX31_VIDEO_MAX_REFS} reference images.")
    resolution = p.get("resolution") or m["default_resolution"]
    if resolution not in m["resolutions"]:
        raise ProviderError(f"{m['label']} does not offer the {resolution} resolution.")
    aspect = p.get("aspect") or m["default_aspect"]
    if aspect not in m["aspects_" + mode]:
        raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio here.")
    payload: dict = {"prompt": p["prompt"].strip(), "resolution": resolution, "duration": video_seconds(m, p)}
    if aspect != "auto":
        payload["aspect_ratio"] = aspect
    for option in m["options"]:
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{option['label']} must be a number.") from None
            if not option["minimum"] <= number <= option["maximum"] or number != int(number):
                raise ProviderError(f"{option['label']} must be a whole number from {option['minimum']} to {option['maximum']}.")
            value = int(number)
        payload[option["key"]] = value
    refs = [_data_uri(ref) for ref in refs]
    if len(refs) == 1 and mode != "refs":
        return "blackforestlabs/flux-3.1/image-to-video", {**payload, "image_url": refs[0]}
    if refs:
        return "blackforestlabs/flux-3.1/reference-to-video", {**payload, "image_urls": refs}
    return m["endpoint"], payload


# Schemas: https://fal.ai/models/lightricks/ltx-2.5/{operation}/api (2026-11-10).
# Base release: https://github.com/Lightricks/LTX-2/releases/tag/v1.2.0, 2026-08-11.
# These endpoints take only a source video, never a prompt or reference images.
def _ltx_video(label, operation):
    endpoint = "lightricks/ltx-2.5/" + operation
    resolutions = (["1080p", "4k", "8k"] if operation == "upscale" else
                   ["720p", "1080p", "720x720", "1080x1080", "720x900", "1080x1350",
                    "900x720", "1350x1080", "720x1280", "1080x1920", "1280x720", "1920x1080"]
                   if operation == "reframe" else [])
    fields = {"video": dict(type="string")}
    if resolutions:
        fields["resolution"] = dict(type="string", enum=resolutions)
    if operation == "reframe":
        fields["aspect_ratio"] = dict(type="string", enum=["1:1", "4:5", "5:4", "9:16", "16:9"])
        fields["placement"] = dict(type="object")
    options = [dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True)]
    if operation == "hdr":
        options.append(dict(key="output_colorspace", label="Output color space", type="select",
                            choices=["acescg", "acescct", "srgb_linear", "aces2065-1"], default="acescg"))
    for option in options:
        fields[option["key"]] = dict(type="boolean" if option["type"] == "bool" else "string")
    return dict(label=label + " by fal", provider=KEY_NAME, kind="video", endpoint=endpoint,
                released="2026-08-11", video_style="ltx25", ltx_operation=operation,
                default_visible=False, prompt_optional=True, no_prompt=True, no_aspect=True, modes=["edit"],
                catalog_endpoints={"edit": dict(id=endpoint, required=["video"], fields=fields)},
                slots={"edit": dict(kind="none", field=None, max=0)}, mode_max={"edit": 0},
                max_refs=0, frames_max=0, refs_max=0, refs_field=None, refs_hint="",
                aspects=[], aspects_edit=[], aspects_frames=[], aspects_refs=[], default_aspect=None,
                resolutions=resolutions, default_resolution="1080p" if resolutions else None,
                durations=[], default_duration=5, min_duration=1, max_duration=3600,
                formats=[], default_format=None, seed=False, negative=False, sequential=False,
                count_per_request=1, options=options, needs_image=False, nsfw=False,
                remote_price=False, ref_tag="image {n}")


def _ltx_payload(m, p, refs):
    if refs:
        raise ProviderError("This model takes a source video and no reference images.")
    extras = p.get("api_inputs") or {}
    if not isinstance(extras, dict) or set(extras) - {"video", "aspect_ratio", "placement"}:
        raise ProviderError("Unsupported source video inputs.")
    allowed = m["catalog_endpoints"]["edit"]["fields"]
    if set(extras) - set(allowed):
        raise ProviderError("Unsupported source video inputs.")
    video = extras.get("video")
    if not isinstance(video, str) or not video.startswith(("https://", "http://")):
        raise ProviderError("Choose a hosted source video or paste a video URL.")
    payload = {"video_url": video}
    for option in m["options"]:
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if option["type"] == "bool" and type(value) is not bool:
            raise ProviderError("Safety checker must be true or false.")
        if option.get("choices") and value not in option["choices"]:
            raise ProviderError("Choose an offered output color space.")
        payload[option["key"]] = value
    if m["resolutions"]:
        resolution = p.get("resolution") or m["default_resolution"]
        if resolution not in m["resolutions"]:
            raise ProviderError("Choose an offered resolution.")
        payload["resolution"] = resolution
    if m["ltx_operation"] == "reframe":
        aspect = extras.get("aspect_ratio") or "16:9"
        if aspect not in allowed["aspect_ratio"]["enum"]:
            raise ProviderError("Choose an offered aspect ratio.")
        if "x" in resolution:
            w, h = map(int, resolution.split("x"))
            a, b = map(int, aspect.split(":"))
            if "aspect_ratio" in extras and w * b != h * a:
                raise ProviderError("Resolution dimensions must match the aspect ratio.")
            if "aspect_ratio" not in extras:
                aspect = next(a for a in allowed["aspect_ratio"]["enum"]
                              if w * int(a.split(":")[1]) == h * int(a.split(":")[0]))
        payload["aspect_ratio"] = aspect
        placement = extras.get("placement")
        if placement is not None:
            if not isinstance(placement, dict):
                raise ProviderError("Placement must be a JSON object.")
            if "anchor" in placement:
                if set(placement) != {"anchor"} or placement["anchor"] not in (
                        "center", "top", "bottom", "left", "right", "top_left", "top_right", "bottom_left", "bottom_right"):
                    raise ProviderError("Choose a supported placement anchor.")
            else:
                if not {"x", "y"} <= set(placement) or set(placement) - {"x", "y", "width", "height"}:
                    raise ProviderError("Placement needs x and y, and optional width and height.")
                for key, value in placement.items():
                    if value is None and key in ("width", "height"):
                        continue
                    if type(value) not in (int, float) or not math.isfinite(value) or not (
                            0 <= value < 1 if key in ("x", "y") else 0 < value <= 1):
                        raise ProviderError("Placement coordinates are outside the supported range.")
                for origin, length in (("x", "width"), ("y", "height")):
                    if placement.get(length) is not None and placement[origin] + placement[length] > 1:
                        raise ProviderError("Placement must fit within the output frame.")
            payload["placement"] = placement
    return m["endpoint"], payload


# Kling 4.5 Preview, maker launch 2026-12-14 (https://kling.ai/blog/kling45preview-is-now-live-subscribers-get-early-access).
# Schemas: the three fal OpenAPI documents. Text requires a prompt (max 52,000 characters, the maker's limit).
# Frames take a start image in slot 1 and an optional end image in slot 2; an end image alone is not sent.
# Draft finishes a 480p result at 1080p and sends only draft_id. Resolution default is 1080p (480p is Draft Mode).
# Duration is 3–45 seconds, default 10; null ("read the prompt, else 30") is not sent — the duration box is.
# Page prices read 2026-12-14 from https://fal.ai/models/kling/v4.5-preview/text-to-video:
# each second costs $0.049 at 480p and $0.197 at 1080p. draft-to-video bills $0.197 a second at 1080p.
# The live unit is treated as that 1080p rate. 480p scales by 0.049/0.197. A draft quotes at the 1080p rate.
KLING45_ASPECTS = ["auto", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
KLING45_RESOLUTIONS = ["480p", "1080p"]
KLING45_TIERS = {"480p": 0.049 / 0.197, "1080p": 1}
KLING45_PROMPT_MAX = 52000


def _kling45():
    root = "kling/v4.5-preview"
    common = dict(duration=dict(type="integer", minimum=3, maximum=45, default=10),
                  resolution=dict(type="string", enum=KLING45_RESOLUTIONS, default="1080p"),
                  enable_safety_checker=dict(type="boolean", default=True))
    return dict(label="Kling 4.5 Preview by fal", provider=KEY_NAME, kind="video",
                endpoint=root + "/text-to-video", released="2026-12-14", video_style="kling45",
                modes=["text", "frames", "draft"], default_mode="text", prompt_optional=True, mode_aspects=True,
                catalog_endpoints={
                    "text": dict(id=root + "/text-to-video", required=["prompt"],
                                 fields=dict(prompt=dict(type="string", maxLength=KLING45_PROMPT_MAX),
                                             aspect_ratio=dict(type="string", enum=KLING45_ASPECTS, default="16:9"),
                                             **common)),
                    "frames": dict(id=root + "/image-to-video", required=[],
                                   fields=dict(prompt=dict(type="string", maxLength=KLING45_PROMPT_MAX),
                                               start_image_url=dict(type="string"),
                                               end_image_url=dict(type="string"), **common)),
                    "draft": dict(id=root + "/draft-to-video", required=["draft_id"],
                                  fields=dict(draft_id=dict(type="string")))},
                slots={"text": dict(kind="none", field=None, max=0),
                       "frames": dict(kind="frames", field="start_image_url", max=2, last=True),
                       "draft": dict(kind="none", field=None, max=0)},
                mode_max={"text": 0, "frames": 2, "draft": 0},
                frames_max=2, refs_max=0, refs_field=None, max_refs=2, refs_hint="",
                aspects=KLING45_ASPECTS, aspects_text=KLING45_ASPECTS,
                # No reference mode: text, a start frame, or a draft. The empty list is what the model list reports.
                aspects_frames=["auto"], aspects_draft=["auto"], aspects_refs=[], default_aspect="16:9",
                resolutions=KLING45_RESOLUTIONS, default_resolution="1080p",
                durations=list(range(3, 46)), min_duration=3, max_duration=45, default_duration=10,
                formats=[], default_format=None, seed=False, negative=False, sequential=False,
                count_per_request=1,
                options=[dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True)],
                needs_image=False, nsfw=False, remote_price=True, default_visible=False, ref_tag="@image_{n}")


def _kling45_mode(m: dict, p: dict) -> str:
    modes = m["modes"]
    chosen = p.get("ref_mode")
    return chosen if chosen in modes else (m.get("default_mode") or modes[0])


def _kling45_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """Text, a start frame (slot 1) with an optional end frame (slot 2), or a 480p draft id finished at 1080p.
    A draft sends only draft_id. Text and frames send the duration box, never null."""
    mode = _kling45_mode(m, p)
    endpoint = m["catalog_endpoints"][mode]["id"]
    if mode != "frames" and refs:
        raise ProviderError(f"{m['label']} takes no images in {'text-to-video' if mode == 'text' else 'draft'} mode.")
    if mode == "draft":
        draft_id = str((p.get("api_inputs") or {}).get("draft_id") or "").strip()
        if not draft_id:
            raise ProviderError("Paste a draft id.")
        return endpoint, {"draft_id": draft_id}
    prompt = (p.get("prompt") or "").strip()
    if mode == "text" and not prompt:
        raise ProviderError("Prompt is required.")
    if len(prompt) > KLING45_PROMPT_MAX:
        raise ProviderError(f"prompt must be text up to {KLING45_PROMPT_MAX} characters.")
    if mode == "frames":
        if not refs:
            raise ProviderError("Add a source image in reference slot 1.")
        if len(refs) > 2:
            raise ProviderError(f"{m['label']} accepts at most 2 images in frames mode.")
        payload: dict = {}
        if prompt:
            payload["prompt"] = prompt
        payload["start_image_url"] = _data_uri(refs[0])
        if len(refs) > 1:
            payload["end_image_url"] = _data_uri(refs[1])
    else:
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect not in m["aspects_text"]:
            raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
        payload = {"prompt": prompt, "aspect_ratio": aspect}
    resolution = p.get("resolution") or m["default_resolution"]
    if resolution not in KLING45_RESOLUTIONS:
        raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
    payload["resolution"] = resolution
    payload["duration"] = video_seconds(m, p)
    for option in m["options"]:
        if option["key"] != "enable_safety_checker":
            continue
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if type(value) is not bool:
            raise ProviderError("Safety checker must be true or false.")
        payload[option["key"]] = value
    return endpoint, payload


# PixVerse V7, maker launch 2026-12-15 (the maker's posts on 2026-12-14 name that day; the WaveSpeed copy uses it).
# Schemas: the three fal OpenAPI documents, read 2026-12-14. Text requires a prompt and an aspect (16:9 default).
# Frames take one start image and follow it, so there is no aspect; the prompt is optional. References take a
# prompt, up to 30 images, 5 videos and 5 audio clips, and need at least one image or video. Each reference is
# named image1, video1 or audio1 so the prompt can say @image1, @video1 or @audio1. fal's prompt text says
# "2048 UTF-8 encoded bytes" and sets no maxLength; the same sentence is on pixverse/v6/text-to-video. The maker
# and the WaveSpeed copy cap the prompt at 20,000 characters, so that is the limit sent here.
# Page prices read 2026-12-14 from https://fal.ai/models/pixverse/v7/text-to-video/llms.txt and the reference
# page: $0.03552 / $0.07104 / $0.14208 / $0.26640 a second at 480p / 720p / 1080p / 2K. Generated audio is free.
# The live unit is treated as the 720p rate (the default resolution). Reference videos add their own seconds at
# the same rate; image and audio references add nothing. A quote is the output seconds only.
PIXVERSE7_ASPECTS = ["16:9", "4:3", "3:2", "21:9", "1:1", "9:16", "3:4", "2:3"]
PIXVERSE7_RESOLUTIONS = ["480p", "720p", "1080p", "2k"]
PIXVERSE7_TIERS = {"480p": 0.5, "720p": 1, "1080p": 2, "2k": 3.75}
PIXVERSE7_PROMPT_MAX = 20000
PIXVERSE7_SEED_MAX = 2147483647  # the maker's range, as WaveSpeed's schema states it; fal's schema gives no range


def _pixverse_v7():
    root = "pixverse/v7"
    prompt = dict(type="string", maxLength=PIXVERSE7_PROMPT_MAX)
    # Audio is included at no charge. fal's schema default is false; on is the same price, so it is the default,
    # and the bool is sent because leaving it out would use fal's false.
    common = dict(resolution=dict(type="string", enum=PIXVERSE7_RESOLUTIONS, default="720p"),
                  duration=dict(type="integer", minimum=3, maximum=60, default=5),
                  generate_audio_switch=dict(type="boolean", default=True),
                  enable_safety_checker=dict(type="boolean", default=True),
                  seed=dict(type="integer", minimum=0, maximum=PIXVERSE7_SEED_MAX))
    options = [dict(key="generate_audio_switch", label="Generate audio", type="bool", default=True),
               dict(key="enable_safety_checker", label="Safety checker", type="bool", default=True)]
    return dict(label="PixVerse V7 by fal", provider=KEY_NAME, kind="video",
                endpoint=root + "/text-to-video", released="2026-12-15", video_style="pixverse7",
                modes=["text", "frames", "refs"], default_mode="text", explicit_modes=True,
                prompt_optional=True, mode_aspects=True,
                catalog_endpoints={
                    "text": dict(id=root + "/text-to-video", required=["prompt"],
                                 fields=dict(prompt=prompt,
                                             aspect_ratio=dict(type="string", enum=PIXVERSE7_ASPECTS, default="16:9"),
                                             **common)),
                    "frames": dict(id=root + "/image-to-video", required=["image_url"],
                                   fields=dict(prompt=prompt, image_url=dict(type="string"), **common)),
                    "refs": dict(id=root + "/reference-to-video", required=["prompt"],
                                 fields=dict(prompt=prompt,
                                             aspect_ratio=dict(type="string", enum=["auto", *PIXVERSE7_ASPECTS],
                                                               default="auto"),
                                             videos=dict(type="array", maxItems=5),
                                             audios=dict(type="array", maxItems=5),
                                             **common))},
                slots={"text": dict(kind="none", field=None, max=0),
                       "frames": dict(kind="frames", field="image_url", max=1, last=False),
                       "refs": dict(kind="list", field="image_references", max=30)},
                mode_max={"text": 0, "frames": 1, "refs": 30},
                frames_max=1, refs_max=30, refs_field="image_references", max_refs=30, refs_hint="",
                aspects=PIXVERSE7_ASPECTS, aspects_text=PIXVERSE7_ASPECTS, aspects_frames=["auto"],
                aspects_refs=["auto", *PIXVERSE7_ASPECTS], default_aspect="16:9",
                resolutions=PIXVERSE7_RESOLUTIONS, default_resolution="720p",
                durations=list(range(3, 61)), min_duration=3, max_duration=60, default_duration=5,
                formats=[], default_format=None, seed=True, negative=False, sequential=False,
                count_per_request=1, options=options,
                needs_image=False, nsfw=False, remote_price=True, default_visible=False, ref_tag="@image{n}")


def _pixverse7_mode(m: dict, p: dict) -> str:
    modes = m["modes"]
    chosen = p.get("ref_mode")
    return chosen if chosen in modes else (m.get("default_mode") or modes[0])


def _pixverse7_bool(m: dict, p: dict, key: str) -> bool:
    option = next(item for item in m["options"] if item["key"] == key)
    value = (p.get("options") or {}).get(key, option["default"])
    if type(value) is not bool:
        raise ProviderError(f"{option['label']} must be true or false.")
    return value


def _pixverse7_urls(value, label: str, limit: int) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or len(value) > limit or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ProviderError(f"{label} needs a list of at most {limit} URLs.")
    return [item.strip() for item in value]


def _pixverse7_seed(p: dict, job_index: int):
    seed = p.get("seed")
    if seed in (None, "", -1, "-1"):
        return None
    try:
        number = int(seed)
    except (TypeError, ValueError):
        raise ProviderError(f"Seed must be a whole number from 0 to {PIXVERSE7_SEED_MAX}.") from None
    number += job_index
    if number < 0 or number > PIXVERSE7_SEED_MAX:
        raise ProviderError(f"Seed must be a whole number from 0 to {PIXVERSE7_SEED_MAX}.")
    return number


def _pixverse7_payload(m: dict, p: dict, refs: list[str], job_index: int = 0) -> tuple[str, dict]:
    """Text, one start frame, or named image, video and audio references.
    Reference names follow the order sent: image1, video1, audio1. A prompt of @image N becomes @imageN."""
    mode = _pixverse7_mode(m, p)
    endpoint = m["catalog_endpoints"][mode]["id"]
    prompt = (p.get("prompt") or "").strip()
    if mode != "frames" and not prompt:
        raise ProviderError("Prompt is required.")
    if len(prompt) > PIXVERSE7_PROMPT_MAX:
        raise ProviderError(f"prompt must be text up to {PIXVERSE7_PROMPT_MAX} characters.")
    if mode == "text":
        if refs:
            raise ProviderError(f"{m['label']} takes no images in text-to-video mode.")
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect not in m["aspects_text"]:
            raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
        payload: dict = {"prompt": prompt, "aspect_ratio": aspect}
    elif mode == "frames":
        if not refs:
            raise ProviderError("Add a source image in reference slot 1.")
        if len(refs) > 1:
            raise ProviderError(f"{m['label']} accepts at most 1 image in frames mode.")
        payload = {"image_url": _data_uri(refs[0])}
        if prompt:
            payload["prompt"] = prompt
    else:
        inputs = p.get("api_inputs") or {}
        if not isinstance(inputs, dict):
            raise ProviderError("Additional API inputs must be a JSON object.")
        unknown = set(inputs) - {"videos", "audios"}
        if unknown:
            raise ProviderError(f"{m['label']} references do not accept {', '.join(sorted(unknown))}.")
        videos = _pixverse7_urls(inputs.get("videos"), "Reference videos", 5)
        audios = _pixverse7_urls(inputs.get("audios"), "Reference audio clips", 5)
        if len(refs) > m["refs_max"]:
            raise ProviderError(f"{m['label']} accepts at most {m['refs_max']} images in references mode.")
        if not refs and not videos:
            raise ProviderError("Add a reference image or video.")
        aspect = p.get("aspect") or "auto"
        if aspect not in m["aspects_refs"]:
            raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
        payload = {"prompt": prompt, "aspect_ratio": aspect}
        if refs:
            payload["image_references"] = [{"image_url": _data_uri(url), "ref_name": f"image{i + 1}"}
                                           for i, url in enumerate(refs)]
        if videos:
            payload["video_references"] = [{"video_url": url, "ref_name": f"video{i + 1}"}
                                           for i, url in enumerate(videos)]
        if audios:
            payload["audio_references"] = [{"audio_url": url, "ref_name": f"audio{i + 1}"}
                                           for i, url in enumerate(audios)]
    resolution = p.get("resolution") or m["default_resolution"]
    if resolution not in PIXVERSE7_RESOLUTIONS:
        raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
    payload["resolution"] = resolution
    payload["duration"] = video_seconds(m, p)
    payload["generate_audio_switch"] = _pixverse7_bool(m, p, "generate_audio_switch")
    payload["enable_safety_checker"] = _pixverse7_bool(m, p, "enable_safety_checker")
    seed = _pixverse7_seed(p, job_index)
    if seed is not None:
        payload["seed"] = seed
    return endpoint, payload


def _pixverse7_estimate(http, base: str, key: str, m: dict, p: dict, n_refs: int, count: int) -> dict:
    """Quote output seconds at the mode's endpoint. The live unit is the 720p per-second rate.
    Reference-video seconds are billed on top and are not in this quote."""
    mode = _pixverse7_mode(m, p)
    limit = m["mode_max"][mode]
    if n_refs < 0 or n_refs > limit:
        raise ValueError(f"{m['label']} accepts at most {limit} images in {mode} mode.")
    if mode == "frames" and n_refs != 1:
        raise ValueError("Add a source image in reference slot 1.")
    inputs = p.get("api_inputs") or {}
    if not isinstance(inputs, dict):
        raise ValueError("Additional API inputs must be a JSON object.")
    videos = inputs.get("videos") or []
    if mode == "refs":
        if not isinstance(videos, list):
            raise ValueError("Reference videos needs a list of at most 5 URLs.")
        if n_refs == 0 and not videos:
            raise ValueError("Add a reference image or video.")
    aspects = m["aspects_text"] if mode == "text" else m["aspects_refs"] if mode == "refs" else ["auto"]
    if mode != "frames":
        aspect = p.get("aspect") or (m["default_aspect"] if mode == "text" else "auto")
        if aspect not in aspects:
            raise ValueError("Choose an aspect ratio and resolution offered by this model.")
    res = p.get("resolution") or m["default_resolution"]
    if res not in PIXVERSE7_TIERS:
        raise ValueError("Choose an aspect ratio and resolution offered by this model.")
    endpoint = m["catalog_endpoints"][mode]["id"]
    rate, billing_unit = live_unit_price(http, base, key, endpoint)
    if billing_unit != "seconds":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    seconds = video_seconds(m, p)
    unit = round(rate * PIXVERSE7_TIERS[res] * seconds, 6)
    note = f"Estimate: {count} × {seconds} s at fal's current base rate, adjusted for {res}."
    quote = dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                 total_after_discount_usd=round(unit * count, 6), note=note,
                 seconds=seconds, per_second_usd=round(unit / seconds, 6))
    if mode == "refs" and videos:
        quote["output_only"] = True
        quote["note"] = note + " Reference videos add their own seconds at the same rate; this quote is the output only."
    return quote


def _kling45_estimate(http, base: str, key: str, m: dict, p: dict, n_refs: int, count: int) -> dict:
    """Quote the mode's own endpoint. The live unit is the 1080p per-second rate; 480p scales by 0.049/0.197.
    A draft is billed at that endpoint's 1080p rate for the duration shown. No generation is sent."""
    mode = _kling45_mode(m, p)
    if n_refs < 0 or n_refs > (m["frames_max"] if mode == "frames" else 0):
        raise ValueError(f"{m['label']} accepts at most {m['frames_max'] if mode == 'frames' else 0} images.")
    if mode == "frames" and n_refs < 1:
        raise ValueError("Add a source image in reference slot 1.")
    if mode == "text":
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect not in m["aspects_text"]:
            raise ValueError("Choose an aspect ratio and resolution offered by this model.")
    if mode == "draft":
        res, factor = "1080p", KLING45_TIERS["1080p"]
    else:
        res = p.get("resolution") or m["default_resolution"]
        if res not in KLING45_TIERS:
            raise ValueError("Choose an aspect ratio and resolution offered by this model.")
        factor = KLING45_TIERS[res]
    endpoint = m["catalog_endpoints"][mode]["id"]
    rate, billing_unit = live_unit_price(http, base, key, endpoint)
    if billing_unit != "seconds":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    seconds = video_seconds(m, p)
    unit = round(rate * factor * seconds, 6)
    note = f"Estimate: {count} × {seconds} s at fal's current base rate, adjusted for {res}."
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note,
                seconds=seconds, per_second_usd=round(unit / seconds, 6))


# Seedance 2.6 on fal (ByteDance release 2026-12-18, confirmed by the user). Schemas: the three fal OpenAPI documents,
# read 2026-12-18 (https://fal.ai/api/openapi/queue/openapi.json?endpoint_id=bytedance/seedance-2.6/<endpoint>).
# Text needs a prompt and takes auto or six aspect ratios. Frames take a start image and an optional end image, follow
# the image (aspect always auto) and need no prompt. References take up to 30 images, 10 videos and 10 audio clips
# (50 files in all), named @Image1, @Video1 and @Audio1 in upload order. 4-30 seconds; fal's "auto" length is not
# offered because a quote needs a length. 720p, 1080p and 4K. Generated audio costs the same, so it is on.
# Billing (model pages read 2026-12-18): per 1,000 tokens, tokens = width x height x seconds x 24 / 1024; $0.0226 at
# 720p, $0.0248 at 1080p and $0.0100 at 4K. With a video input, $0.0136 / $0.0148 / $0.0062 and the input seconds
# count too. The pricing API's unit is the 720p rate, so the tiers scale it and a price change moves the quote.
SEEDANCE26_ASPECTS = ["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"]
SEEDANCE26_RESOLUTIONS = ["720p", "1080p", "4k"]
SEEDANCE26_PIXELS = {"720p": 1280 * 720, "1080p": 1920 * 1080, "4k": 3840 * 2160}
SEEDANCE26_TIERS = {"720p": 1, "1080p": .0248 / .0226, "4k": .0100 / .0226}
SEEDANCE26_VIDEO_TIERS = {"720p": .0136 / .0226, "1080p": .0148 / .0226, "4k": .0062 / .0226}
SEEDANCE26_LIMITS = {"images": 30, "videos": 10, "audios": 10}   # fal's 50-file total is their sum


def _seedance26():
    root = "bytedance/seedance-2.6"
    common = dict(resolution=dict(type="string", enum=SEEDANCE26_RESOLUTIONS, default="720p"),
                  duration=dict(type="integer", minimum=4, maximum=30, default=5),
                  generate_audio=dict(type="boolean", default=True))
    aspects = ["auto", *SEEDANCE26_ASPECTS]
    return dict(label="Seedance 2.6 by fal", provider=KEY_NAME, kind="video",
                endpoint=root + "/text-to-video", released="2026-12-18", video_style="seedance26",
                modes=["text", "frames", "refs"], default_mode="text", explicit_modes=True,
                prompt_optional=True, mode_aspects=True,
                catalog_endpoints={
                    "text": dict(id=root + "/text-to-video", required=["prompt"],
                                 fields=dict(prompt=dict(type="string"),
                                             aspect_ratio=dict(type="string", enum=aspects, default="auto"), **common)),
                    "frames": dict(id=root + "/image-to-video", required=["image_url"],
                                   fields=dict(prompt=dict(type="string"), image_url=dict(type="string"),
                                               end_image_url=dict(type="string"), **common)),
                    "refs": dict(id=root + "/reference-to-video", required=[],
                                 fields=dict(prompt=dict(type="string"),
                                             aspect_ratio=dict(type="string", enum=aspects, default="auto"),
                                             videos=dict(type="array", maxItems=SEEDANCE26_LIMITS["videos"]),
                                             audios=dict(type="array", maxItems=SEEDANCE26_LIMITS["audios"]),
                                             **common))},
                slots={"text": dict(kind="none", field=None, max=0),
                       "frames": dict(kind="frames", field="image_url", max=2, last=True),
                       "refs": dict(kind="list", field="image_urls", max=SEEDANCE26_LIMITS["images"])},
                mode_max={"text": 0, "frames": 2, "refs": SEEDANCE26_LIMITS["images"]},
                frames_max=2, refs_max=SEEDANCE26_LIMITS["images"], refs_field="image_urls",
                max_refs=SEEDANCE26_LIMITS["images"], refs_hint="",
                aspects=aspects, aspects_text=aspects, aspects_frames=["auto"], aspects_refs=aspects,
                default_aspect="auto", resolutions=SEEDANCE26_RESOLUTIONS, default_resolution="720p",
                durations=list(range(4, 31)), min_duration=4, max_duration=30, default_duration=5,
                formats=[], default_format=None, seed=False, negative=False, sequential=False,
                count_per_request=1,
                options=[dict(key="generate_audio", label="Generate audio", type="bool", default=True)],
                needs_image=False, nsfw=False, remote_price=True, default_visible=False, ref_tag="@Image{n}",
                # The same model as WaveSpeed's Seedance 2.6. Default settings (720p, 5 s): 108,000 tokens at
                # $0.0226 per 1,000 = $2.4408, the model page's list price read 2026-12-18.
                family="seedance-2.6",
                base_price=round(SEEDANCE26_PIXELS["720p"] * 5 * 24 / 1024 / 1000 * .0226, 6))


def _seedance26_media(m: dict, p: dict, mode: str, n_refs: int, error=ProviderError) -> tuple[list[str], list[str]]:
    """The reference videos and audio clips of a references request, checked against fal's limits."""
    if mode != "refs":
        return [], []
    inputs = p.get("api_inputs") or {}
    if not isinstance(inputs, dict):
        raise error("Additional API inputs must be a JSON object.")
    unknown = set(inputs) - {"videos", "audios"}
    if unknown:
        raise error(f"{m['label']} references do not accept {', '.join(sorted(unknown))}.")
    try:
        videos = _pixverse7_urls(inputs.get("videos"), "Reference videos", SEEDANCE26_LIMITS["videos"])
        audios = _pixverse7_urls(inputs.get("audios"), "Reference audio clips", SEEDANCE26_LIMITS["audios"])
    except ProviderError as e:
        raise error(str(e)) from None
    if not n_refs and not videos and not audios:
        raise error("Add a reference image, video or audio clip.")
    return videos, audios


def _seedance26_check(m: dict, p: dict, mode: str, n_refs: int, error=ProviderError) -> tuple[str, str]:
    """The mode's image count, aspect and resolution, as a generation and a quote both check them."""
    if n_refs > m["mode_max"][mode]:
        raise error(f"{m['label']} takes no images in text-to-video mode." if mode == "text" else
                    f"{m['label']} accepts at most {m['mode_max'][mode]} images in {mode} mode.")
    if mode == "frames" and not n_refs:
        raise error("Add a source image in reference slot 1.")
    aspect = "auto" if mode == "frames" else p.get("aspect") or "auto"
    resolution = p.get("resolution") or m["default_resolution"]
    if aspect not in m["aspects_" + mode] or resolution not in SEEDANCE26_RESOLUTIONS:
        raise error("Choose an aspect ratio and resolution offered by this model.")
    return aspect, resolution


def _seedance26_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """Text, a start frame with an optional end frame, or reference images, videos and audio clips."""
    mode = _pixverse7_mode(m, p)
    endpoint = m["catalog_endpoints"][mode]["id"]
    aspect, resolution = _seedance26_check(m, p, mode, len(refs))
    videos, audios = _seedance26_media(m, p, mode, len(refs))
    prompt = (p.get("prompt") or "").strip()
    if mode == "text" and not prompt:
        raise ProviderError("Prompt is required.")
    payload: dict = {"prompt": prompt} if prompt else {}
    refs = [_data_uri(ref) for ref in refs]
    if mode == "frames":
        payload["image_url"] = refs[0]
        if len(refs) > 1:
            payload["end_image_url"] = refs[1]
    else:
        payload["aspect_ratio"] = aspect
    if refs and mode == "refs":
        payload["image_urls"] = refs
    if videos:
        payload["video_urls"] = videos
    if audios:
        payload["audio_urls"] = audios
    payload.update(resolution=resolution, duration=str(video_seconds(m, p)),
                   generate_audio=_pixverse7_bool(m, p, "generate_audio"))
    return endpoint, payload


def _seedance26_estimate(http, base: str, key: str, m: dict, p: dict, n_refs: int, count: int) -> dict:
    """Output tokens at the mode's endpoint: the resolution's 16:9 frame area x seconds x 24 / 1024, priced by the
    live 720p unit scaled to the tier. With reference videos the cheaper video-input rate applies and their own
    seconds are billed on top, so the quote is the output only."""
    mode = _pixverse7_mode(m, p)
    if n_refs < 0:
        raise ValueError("Image count cannot be negative.")
    _, resolution = _seedance26_check(m, p, mode, n_refs, ValueError)
    videos, _ = _seedance26_media(m, p, mode, n_refs, ValueError)
    endpoint = m["catalog_endpoints"][mode]["id"]
    rate, billing_unit = live_unit_price(http, base, key, endpoint)
    if billing_unit != "1000 tokens":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    seconds = video_seconds(m, p)
    tokens = SEEDANCE26_PIXELS[resolution] * seconds * 24 / 1024
    factor = (SEEDANCE26_VIDEO_TIERS if videos else SEEDANCE26_TIERS)[resolution]
    unit = round(rate * factor * tokens / 1000, 6)
    note = f"Estimate: {count} × {seconds} s at fal's current token rate for {resolution}."
    quote = dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                 total_after_discount_usd=round(unit * count, 6), note=note,
                 seconds=seconds, per_second_usd=round(unit / seconds, 6))
    if videos:
        quote["output_only"] = True
        quote["note"] = note + " Reference videos add their own seconds; this quote is the output only."
    return quote


MODELS = {
    "fal-kling4-long": _KLING_LONG,
    "fal-ideogram46": _ideogram46(),
    "fal-ideogram46-edit": _ideogram46(edit=True),
    "fal-seedream55": _seedream55("text-to-image"),
    "fal-seedream55-edit": _seedream55("edit"),
    "fal-seedream55-layers": _seedream55("layerize"),
    "fal-seedream5-pro-us": _seedream5_pro_us("text-to-image"),
    "fal-seedream5-pro-us-edit": _seedream5_pro_us("edit"),
    "fal-hunyuan3d-36": _hunyuan3d_36(),
    **{"fal-ltx25-" + operation: _ltx_video(label, operation) for operation, label in (
        ("upscale", "LTX 2.5 Upscale"), ("hdr", "LTX 2.5 SDR to HDR"),
        ("reframe", "LTX 2.5 Reframe"), ("alpha-gen", "LTX 2.5 Alpha Gen"))},
    "fal-h3-max": _video("H3 Max by fal", "minimax/h3-max/image-to-video", "2026-08-23", h3=True),
    "fal-h3-max-turbo": _video("H3 Max Turbo by fal", "minimax/h3-max-turbo/image-to-video", "2026-09-02", h3=True, turbo=True),
    "fal-flux3-max-video": _video("FLUX 3 Max by fal", "blackforestlabs/flux-3-max/text-to-video", "2026-10-16"),
    "fal-flux31-video": _flux31_video(),
    "fal-kling45": _kling45(),
    "fal-pixverse-v7": _pixverse_v7(),
    "fal-seedance26": _seedance26(),
    # FLUX 3.1 Image Fast: fal's fast-mode endpoints of Black Forest Labs' 2026-12-03 release, so they carry the
    # base model's date. Published OpenAPI schemas read 2026-12-04: aspect_ratio and the 1K/2K/4K resolution
    # tiers, prompt expansion off by default, safety tolerance 0-4 default 2, and up to 10 reference images on
    # edit ("the first controls auto aspect ratio"). No quality mode here: fast is a separate endpoint.
    "fal-flux31-fast": _image("FLUX 3.1 Image Fast on fal", "blackforestlabs/flux-3.1/fast/text-to-image",
                              "blackforestlabs/flux-3.1/fast/edit-image", "2026-12-03",
                              resolutions=["1k", "2k", "4k"]),
    "fal-flux3-image": _image("FLUX 3 Image on fal", "blackforestlabs/flux-3/text-to-image",
                              "blackforestlabs/flux-3/edit-image", "2026-10-01", family="flux-3-image"),
    "fal-flux3-klein": _image("FLUX 3 Klein on fal", "blackforestlabs/flux-3/klein/text-to-image",
                              "blackforestlabs/flux-3/klein/edit-image", "2026-10-14", klein=True, family="flux-3-klein"),
    "fal-h3-image": _h3_image("H3 Image by fal", "minimax/h3-image", "2026-11-10", "standard"),
    "fal-h3-image-highspeed": _h3_image("H3 Image Highspeed by fal", "minimax/h3-image/highspeed", "2026-11-10", "highspeed"),
    "fal-nano-banana3": _nb3(),
    "fal-nano-banana3-video": _nb3("video-to-image"),
    "fal-nano-banana3-upsample": _nb3("upsample"),
    "fal-nano-banana3-svg": _nb3("svg-layering"),
    "fal-nano-banana3-segment": _nb3("segment"),
    "fal-nano-banana3-layers": _nb3("layer-decomposition"),
    "fal-nano-banana3-perception": _nb3("dense-perception"),
}

# FLUX 3.1 Image Fast page price (model page read 2026-12-04): "$0.015 at 1K, $0.04 at 2K, and $0.11 at 4K per
# image. The price depends only on the selected resolution; aspect ratio does not change it." estimate_cost scales
# the pricing API's $0.015 base rate by these tiers, so a live price change keeps the tier ratios.
MODELS["fal-flux31-fast"].update(price_base=.015, price_tiers={"1k": .015, "2k": .04, "4k": .11})


def _data_uri(value: str) -> str:
    if value.startswith(("https://", "http://", "data:")):
        return value
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        raise ProviderError("Invalid local reference image.") from None
    mime = ("image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else
            "image/jpeg" if raw.startswith(b"\xff\xd8") else
            "image/webp" if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP" else None)
    if not mime:
        raise ProviderError("fal needs a PNG, JPEG, or WebP reference image.")
    return f"data:{mime};base64,{value}"


def _dimensions(aspect: str, tier: str, max_side: int = 4096) -> dict:
    area = {"768sq": 768 * 768, "1k": 1024**2, "1.5k": 1536**2,
            "2k": 2048**2, "4k": 4096**2}[tier]
    a, b = (int(v) for v in aspect.split(":"))
    limit = max_side // 16 * 16
    width = min(limit, max(256, round(math.sqrt(area * a / b) / 16) * 16))
    height = min(limit, max(256, round(width * b / a / 16) * 16))
    return {"width": width, "height": height}


def _us_dimensions(aspect: str, tier: str) -> dict:
    """Seedream Pro US bills by total pixels ($0.0675 up to 1536², double above): round down so the chosen
    tier never crosses its price boundary, and stay inside the API's 921600–4624220 pixel area."""
    area = {"1k": 1024**2, "1.5k": 1536**2, "2k": 2048**2}[tier]
    a, b = (int(v) for v in aspect.split(":"))
    width = max(256, int(math.sqrt(area * a / b) // 16) * 16)
    height = max(256, int(math.sqrt(area * b / a) // 16) * 16)
    return {"width": width, "height": height}


def build_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    m = models[p["model"]]
    if m.get("image_style") == "kling-long":
        return _kling_long_payload(m, p, refs)
    if m.get("image_style") == "ideogram46":
        return _ideogram46_payload(m, p, refs, job_index)
    if m.get("video_style") == "ltx25":
        return _ltx_payload(m, p, refs)
    if m.get("video_style") == "flux31":
        return _flux31_video_payload(m, p, refs)
    if m.get("video_style") == "kling45":
        return _kling45_payload(m, p, refs)
    if m.get("video_style") == "pixverse7":
        return _pixverse7_payload(m, p, refs, job_index)
    if m.get("video_style") == "seedance26":
        return _seedance26_payload(m, p, refs)
    if m.get("image_style") == "seedream55":
        return _seedream55_payload(m, p, refs)
    if m.get("image_style") == "seedream-us":
        return _seedream_us_payload(m, p, refs)
    if m.get("image_style") == "nb3":
        return _nb3_payload(m, p, refs, job_index)
    if m.get("kind") == "3d":
        return _hunyuan3d_payload(m, p, refs)
    if len(refs) > m["max_refs"]:
        raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} images.")
    refs = [_data_uri(ref) for ref in refs]
    opts = {}
    for option in m["options"]:
        if refs and option["key"] in m.get("t2i_only_options", ()):
            continue
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{option['label']} must be a number.") from None
            if not option["minimum"] <= number <= option["maximum"] or number != int(number):
                raise ProviderError(f"{option['label']} must be a whole number from {option['minimum']} to {option['maximum']}.")
            value = int(number)
        opts[option["key"]] = value
    payload = {"prompt": p["prompt"], **opts}
    if m["kind"] == "image":
        path = m["edit_endpoint"] if refs else m["endpoint"]
        if refs:
            payload["image_urls"] = refs
        if m["image_style"] == "flux3":
            payload.update(aspect_ratio=p.get("aspect") or m["default_aspect"],
                           resolution=p.get("resolution") or m["default_resolution"])
        elif m["image_style"] == "h3" and refs and (p.get("aspect") or "auto") == "auto":
            payload["image_size"] = "auto"   # keeps the first image's aspect ratio
        else:
            aspect = p.get("aspect") or m["default_aspect"]
            if aspect == "auto":
                aspect = m["default_aspect"]
            payload["image_size"] = _dimensions(aspect, p.get("resolution") or m["default_resolution"],
                                                m.get("max_side", 4096))
        payload["output_format"] = p.get("format") or m["default_format"]
    else:
        path = m["endpoint"]
        payload.update(duration=video_seconds(m, p), resolution=p.get("resolution") or m["default_resolution"])
        if m["video_style"] == "h3":
            if refs:
                payload["image_url"] = refs[0]
            if len(refs) == 2:
                payload["end_image_url"] = refs[1]
        else:
            payload["aspect_ratio"] = p.get("aspect") or "auto"
            if len(refs) == 1 or len(refs) == 2:
                path = "blackforestlabs/flux-3-max/image-to-video"
                payload["image_url"] = refs[0]
                if len(refs) == 2:
                    payload["end_image_url"] = refs[1]
            elif len(refs) > 2:
                path = "blackforestlabs/flux-3-max/keyframes-to-video"
                end = payload["duration"] * 24
                payload["keyframes"] = [{"frame_index": round(i * end / (len(refs) - 1)), "image_url": ref}
                                        for i, ref in enumerate(refs)]
    if m.get("seed") and p.get("seed") not in (None, ""):
        payload["seed"] = int(p["seed"]) + job_index
    return path, payload


def _seedream55_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """One generation per job; sync_mode stays off so the queue returns downloadable URLs."""
    if len(refs) > m["max_refs"] or (m["needs_image"] and not refs):
        raise ProviderError(f"{m['label']} needs between {int(m['needs_image'])} and {m['max_refs']} images.")
    layers = m["operation"] == "layerize"
    prompt = p.get("prompt") or ""
    if not layers and not prompt.strip():
        raise ProviderError("Prompt is required.")
    resolution = p.get("resolution") or m["default_resolution"]
    aspect = p.get("aspect") or m["default_aspect"]
    if resolution not in m["resolutions"] or aspect not in m["aspects"]:
        raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
    fmt = p.get("format") or m["default_format"]
    if fmt not in m["formats"]:
        raise ProviderError("Choose a file format offered by this model.")
    payload = dict(prompt=prompt, output_format=fmt, sync_mode=False)
    for option in m["options"]:
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "bool" and type(value) is not bool:
            raise ProviderError(f"{option['label']} must be true or false.")
        if option["type"] == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{option['label']} must be a whole number.") from None
            if not math.isfinite(number) or not option["minimum"] <= number <= option["maximum"] or number != int(number):
                raise ProviderError(f"{option['label']} must be a whole number from {option['minimum']} to {option['maximum']}.")
            value = int(number)
        if option.get("choices") and value not in option["choices"]:
            raise ProviderError(f"Choose an offered {option['label'].lower()}.")
        payload[option["key"]] = value
    if payload.get("background") == "transparent" and fmt != "png":
        raise ProviderError("Transparent requires PNG output.")
    tier = {"auto": "auto", "1k": "auto_1K", "1.5k": "auto_1.5K", "2k": "auto_2K"}[resolution]
    payload["image_size"] = tier if layers or aspect == "auto" else _dimensions(aspect, resolution)
    if layers:
        payload["image_url"] = _data_uri(refs[0])
    else:
        payload["num_images"] = 1
        if refs:
            payload["image_urls"] = [_data_uri(ref) for ref in refs]
    return m["endpoint"], payload


def _seedream_us_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """One generation per job; sync_mode stays off so the queue returns downloadable URLs."""
    if len(refs) > m["max_refs"] or (m["needs_image"] and not refs):
        raise ProviderError(f"{m['label']} needs between {int(m['needs_image'])} and {m['max_refs']} images.")
    prompt = p.get("prompt") or ""
    if not prompt.strip():
        raise ProviderError("Prompt is required.")
    resolution = p.get("resolution") or m["default_resolution"]
    aspect = p.get("aspect") or m["default_aspect"]
    if resolution not in m["resolutions"] or aspect not in m["aspects"]:
        raise ProviderError("Choose an aspect ratio and resolution offered by this model.")
    fmt = p.get("format") or m["default_format"]
    if fmt not in m["formats"]:
        raise ProviderError("Choose a file format offered by this model.")
    payload = dict(prompt=prompt, output_format=fmt, sync_mode=False, num_images=1)
    for option in m["options"]:
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "bool" and type(value) is not bool:
            raise ProviderError(f"{option['label']} must be true or false.")
        if option.get("choices") and value not in option["choices"]:
            raise ProviderError(f"Choose an offered {option['label'].lower()}.")
        payload[option["key"]] = value
    if payload.get("background") == "transparent":
        if fmt != "png":
            raise ProviderError("Transparent requires PNG output.")
        if len(refs) != 1:
            raise ProviderError("Transparent needs exactly one reference image with an alpha channel.")
    payload["image_size"] = ({"1k": "auto_1K", "1.5k": "auto_1.5K", "2k": "auto_2K"}[resolution]
                             if aspect == "auto" else _us_dimensions(aspect, resolution))
    if refs:
        payload["image_urls"] = [_data_uri(ref) for ref in refs]
    return m["endpoint"], payload


def _hunyuan3d_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """Slot 1 is the front view; each further slot names one extra view. Only verified schema fields are
    sent, before any paid submission."""
    if not refs:
        raise ProviderError(f"{m['label']} needs a front view in reference slot 1.")
    if len(refs) > m["max_refs"]:
        raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    payload = {}
    for option in m["options"]:
        value = (p.get("options") or {}).get(option["key"], option["default"])
        if value is None:
            value = option["default"]
        if option["type"] == "bool" and type(value) is not bool:
            raise ProviderError(f"{option['label']} must be true or false.")
        if option["type"] == "number":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{option['label']} must be a number.") from None
            if not math.isfinite(number) or not option["minimum"] <= number <= option["maximum"]:
                raise ProviderError(f"{option['label']} must be from {option['minimum']} to {option['maximum']}.")
            if option.get("step") == 1:
                if number != int(number):
                    raise ProviderError(f"{option['label']} must be a whole number.")
                value = int(number)
            else:
                value = number
        if option.get("choices") and value not in option["choices"]:
            raise ProviderError(f"Choose an offered {option['label'].lower()}.")
        payload[option["key"]] = value
    # Named views keep their own slot (params["refs"] carries it); callers without slot info, such as
    # price quotes, fill the views in order from the front.
    slots = [r.get("slot") for r in (p.get("refs") or [])]
    if len(slots) == len(refs) and all(isinstance(s, int) and 0 <= s <= len(m["view_names"]) for s in slots):
        views = dict(zip(slots, refs))
    else:
        views = dict(enumerate(refs))
    if 0 not in views:
        raise ProviderError(f"{m['label']} needs a front view in reference slot 1.")
    payload["image_url"] = _data_uri(views[0])
    extra = [{"view": m["view_names"][s - 1], "image_url": _data_uri(url)} for s, url in sorted(views.items()) if s]
    if extra:
        payload["view_images"] = extra
    return m["endpoint"], payload


def video_seconds(m: dict, p: dict) -> int:
    try:
        value = math.ceil(float(p.get("duration")))
    except (TypeError, ValueError, OverflowError):
        value = m["default_duration"]
    return max(m["min_duration"], min(m["max_duration"], value))


def _json_response(status: int, raw: bytes, what: str) -> dict:
    try:
        data = json.loads(raw)
    except ValueError:
        raise ProviderError(f"fal {what} returned invalid JSON.") from None
    if status >= 400:
        detail = data.get("detail") or data.get("error") or f"HTTP {status}"
        if isinstance(detail, list):
            detail = "; ".join(str(x.get("msg", x)) for x in detail)
        if isinstance(detail, dict):
            detail = detail.get("message") or str(detail)
        raise ProviderError(f"fal {what}: {detail}", rejected=status in (400, 422))
    return data


def _auth(key: str) -> dict:
    return {"Authorization": f"Key {key}"}


def check_key(http, base: str, key: str) -> None:
    status, raw = http("GET", f"{base}/models/pricing?endpoint_id=minimax/h3-max/image-to-video",
                       headers=_auth(key), timeout=15)
    data = _json_response(status, raw, "key check")
    if not data.get("prices"):
        raise ProviderError("fal key check returned no model prices.")


PRICE_MAX_AGE = 86400     # seconds a fetched fal price is reused: prices are read at most once a day per endpoint
PRICE_BATCH = 50          # endpoint IDs per pricing request, fal's documented maximum
_prices: dict[str, tuple[float, str, float]] = {}   # endpoint -> (USD per unit, unit, time fetched)
_prices_lock = threading.Lock()


def _parse_price(item: dict) -> tuple[float, str]:
    if item.get("currency") != "USD":
        raise ProviderError("fal did not return a USD price for this model.")
    price = float(item["unit_price"])
    if not math.isfinite(price) or price < 0:
        raise ProviderError("fal returned an unusable price.")
    return price, str(item.get("unit") or "")


def live_unit_prices(http, base: str, key: str, endpoints) -> dict[str, tuple[float, str]]:
    """fal's current base price for many endpoints in as few requests as fal allows (50 IDs each):
    https://fal.ai/docs/platform-apis/v1/models/pricing.md (read 2026-12-08). A free read; nothing is generated."""
    wanted = list(dict.fromkeys(endpoints))
    found = {}
    for i in range(0, len(wanted), PRICE_BATCH):
        ids = ",".join(quote(e, safe="/") for e in wanted[i:i + PRICE_BATCH])
        status, raw = http("GET", f"{base}/models/pricing?endpoint_id={ids}", headers=_auth(key), timeout=30)
        chunk = wanted[i:i + PRICE_BATCH]
        for item in _json_response(status, raw, "price check").get("prices") or []:
            if isinstance(item, dict) and len(chunk) == 1 and "endpoint_id" not in item:
                item = {**item, "endpoint_id": chunk[0]}
            if isinstance(item, dict) and item.get("endpoint_id") in chunk:
                try:
                    found[item["endpoint_id"]] = _parse_price(item)
                except (ProviderError, KeyError, TypeError, ValueError):
                    continue
    now = time.time()
    with _prices_lock:
        _prices.update({e: (p, u, now) for e, (p, u) in found.items()})
    return found


def live_unit_price(http, base: str, key: str, endpoint: str) -> tuple[float, str]:
    """fal's base price for one endpoint: (USD per unit, unit). Reuses a price fetched within the last day, and
    falls back to the last known price when fal refuses the read (for example with Too Many Requests)."""
    with _prices_lock:
        cached = _prices.get(endpoint)
    if cached and time.time() - cached[2] < PRICE_MAX_AGE:
        return cached[0], cached[1]
    try:
        found = live_unit_prices(http, base, key, [endpoint])
    except Exception:
        if cached:
            return cached[0], cached[1]
        raise
    if endpoint not in found:
        if cached:
            return cached[0], cached[1]
        raise ProviderError("fal did not return a USD price for this model.")
    return found[endpoint]


def remember_prices(prices: dict[str, tuple[float, str]], fetched: float) -> None:
    """Seed the cache from prices saved by an earlier run, so a restart does not read them again."""
    with _prices_lock:
        for endpoint, (price, unit) in prices.items():
            if endpoint not in _prices or _prices[endpoint][2] < fetched:
                _prices[endpoint] = (price, unit, fetched)


NEW_MODEL_CATEGORIES = re.compile(r"image|video|3d")  # Mondocraft makes images, videos and 3D; skip LLM, audio, training


def recent_models(http, base: str, key: str) -> list[dict]:
    """fal's most recently published active image and video models (one page, newest first), from Model Search:
    https://fal.ai/docs/platform-apis/v1/models.md (read 2026-11-07). Each is {id, name, type, date, provider}."""
    status, raw = http("GET", f"{base}/models?sort=recent&status=active&limit=50", headers=_auth(key), timeout=30)
    data = _json_response(status, raw, "model list")
    if not isinstance(data.get("models"), list):
        raise ProviderError("fal returned an invalid model list.")
    out = []
    for item in data["models"]:
        meta = item.get("metadata") if isinstance(item, dict) else None
        model_id = item.get("endpoint_id") if isinstance(item, dict) else None
        if not isinstance(meta, dict) or not isinstance(model_id, str) or \
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", model_id):
            continue
        category = str(meta.get("category") or "")
        if NEW_MODEL_CATEGORIES.search(category):
            out.append({"id": model_id, "name": str(meta.get("display_name") or model_id), "type": category,
                        "date": str(meta.get("date") or ""), "provider": KEY_NAME})
    return out


def estimate_cost(http, base: str, key: str, m: dict, p: dict, n_refs: int, count: int) -> dict:
    if m.get("video_style") == "kling45":
        return _kling45_estimate(http, base, key, m, p, n_refs, count)
    if m.get("video_style") == "pixverse7":
        return _pixverse7_estimate(http, base, key, m, p, n_refs, count)
    if m.get("video_style") == "seedance26":
        return _seedance26_estimate(http, base, key, m, p, n_refs, count)
    if m.get("image_style") in ("kling-long", "ideogram46"):
        return _new_image_estimate(m, p, n_refs, count)
    if m.get("video_style") == "ltx25":
        raise ProviderError("Pricing requires the source video duration and dimensions.")
    if m.get("image_style") == "seedream55":
        return _seedream55_estimate(http, base, key, m, p, n_refs, count)
    if m.get("image_style") == "seedream-us":
        return _seedream_us_estimate(http, base, key, m, p, n_refs, count)
    if m.get("image_style") == "nb3":
        return _nb3_estimate(http, base, key, m, p, n_refs, count)
    if m.get("kind") == "3d":
        return _hunyuan3d_estimate(http, base, key, m, p, n_refs, count)
    if n_refs < 0 or n_refs > m["max_refs"]:
        raise ValueError(f"{m['label']} accepts at most {m['max_refs']} images.")
    res = p.get("resolution") or m["default_resolution"]
    aspect = p.get("aspect") or m["default_aspect"]
    if res not in m["resolutions"] or aspect not in (m["aspects_edit"] if n_refs and m["kind"] == "image" else m["aspects"]):
        raise ValueError("Choose an aspect ratio and resolution offered by this model.")
    if m.get("image_style") == "h3":
        return _h3_image_estimate(m, p, res, aspect, n_refs, count)
    if m["kind"] == "image":
        endpoint = m["edit_endpoint"] if n_refs else m["endpoint"]
    elif m["video_style"] == "flux3max" and n_refs:
        endpoint = "blackforestlabs/flux-3-max/" + ("keyframes-to-video" if n_refs > 2 else "image-to-video")
    elif m["video_style"] == "flux31":
        endpoint = _flux31_video_endpoint(m, p, n_refs)
    else:
        endpoint = m["endpoint"]
    rate, billing_unit = live_unit_price(http, base, key, endpoint)
    if m["kind"] == "video":
        if billing_unit != "seconds":
            raise ProviderError("fal changed this model's billing unit; its price needs review.")
        if m["video_style"] == "h3":
            factor = {"480P": 1, "768P": 1.6, "1080P": 3.2}[res]
        elif m["video_style"] == "flux31":
            factor = (FLUX31_VIDEO_R2V_TIERS if endpoint.endswith("/reference-to-video")
                      else FLUX31_VIDEO_TIERS)[res]
        else:
            factor = {"720p": 1, "1080p": 29 / 17}[res]
        seconds = video_seconds(m, p)
        unit = round(rate * factor * seconds, 6)
        note = f"Estimate: {count} × {seconds} s at fal's current base rate, adjusted for {res}."
    else:
        base_rate = m.get("price_base") or (.009 if m["image_style"] == "klein" else .048)
        tiers = m.get("price_tiers") or (
            {"768sq": .008, "1k": .009, "1.5k": .011, "2k": .014, "4k": .036} if m["image_style"] == "klein" else
            {"768sq": .041, "1k": .048, "1.5k": .07, "2k": .10, "4k": .607})
        unit = round(rate * tiers[res] / base_rate, 6)
        note = f"Estimate: {count} × fal's current {res} image rate."
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note,
                **({"seconds": seconds, "per_second_usd": round(unit / seconds, 6)} if m["kind"] == "video" else {}))


def _seedream55_estimate(http, base, key, m, p, n_refs, count):
    # Validate exactly the same settings as a generation, without uploading or submitting anything.
    if n_refs < 0:
        raise ValueError("Reference count must be nonnegative.")
    _, payload = _seedream55_payload(m, {**p, "prompt": "Price quote"}, ["https://example.com/ref.png"] * n_refs)
    rate, billing_unit = live_unit_price(http, base, key, m["endpoint"])
    if billing_unit != "units":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    resolution = p.get("resolution") or m["default_resolution"]
    layers = m["operation"] == "layerize"
    size = payload["image_size"]
    high = (size["width"] * size["height"] > 2610000 if isinstance(size, dict) else resolution in ("2k", "auto"))
    output_rate = rate * (1.35 if high else 1)
    unit = round(output_rate * payload["max_images"] + .012 if layers else output_rate + .012 * n_refs, 6)
    note = (f"Upper bound: {count} × {payload['max_images']} output images plus one input fee per request."
            + (" Auto resolution uses the 2K rate as its upper bound." if resolution == "auto" else "")
            if layers else f"{count} × fal's current output rate plus {n_refs} input-image fees per output.")
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note)


def _seedream_us_estimate(http, base, key, m, p, n_refs, count):
    # Validate exactly the same settings as a generation, without uploading or submitting anything.
    if n_refs < 0:
        raise ValueError("Reference count must be nonnegative.")
    _, payload = _seedream_us_payload(m, {**p, "prompt": "Price quote"}, ["https://example.com/ref.png"] * n_refs)
    rate, billing_unit = live_unit_price(http, base, key, m["endpoint"])
    if billing_unit != "units":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    resolution = p.get("resolution") or m["default_resolution"]
    size = payload["image_size"]
    high = size["width"] * size["height"] > 1536**2 if isinstance(size, dict) else resolution == "2k"
    extra = max(0, n_refs - 1)   # edit's first input image is free
    unit = round(rate * (2 if high else 1) + .0045 * extra, 6)
    note = (f"{count} × fal's current output rate"
            + (f" plus {extra} extra input-image fee{'s' if extra != 1 else ''} per output." if extra else "."))
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note)


def _hunyuan3d_estimate(http, base, key, m, p, n_refs, count):
    _, payload = _hunyuan3d_payload(m, p, ["https://example.com/ref.png"] * n_refs)
    rate, billing_unit = live_unit_price(http, base, key, m["endpoint"])
    if billing_unit != "units":
        raise ProviderError("fal changed this model's billing unit; its price needs review.")
    multi = "view_images" in payload
    normal = payload["generate_type"] == "Normal"
    page = (2.00 if multi else 1.40) if normal else (0.80 if multi else 0.60)
    unit = round(rate * page / 0.02, 6)   # page rates at the pricing API's $0.02 compute unit
    note = (f"Estimate: {count} × fal's current rate for {'multi-view' if multi else 'single-view'} "
            f"{payload['generate_type']} generation.")
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note=note)


def _h3_image_estimate(m: dict, p: dict, res: str, aspect: str, n_refs: int, count: int) -> dict:
    """MiniMax H3 Image is billed per token: output pixels, reference images (counted at 1 MP each) and prompt text
    (with expansion on, the expanded prompt). Read from the rate table above; no request is sent."""
    rates = H3_IMAGE_TOKEN_RATES[m["h3_tier"]]
    if n_refs and aspect == "auto":
        pixels = 2048 * 2048   # "auto" fits the first image's shape within a 2048x2048 area
    else:
        size = _dimensions(m["default_aspect"] if aspect == "auto" else aspect, res, m["max_side"])
        pixels = size["width"] * size["height"]
    options = p.get("options") or {}
    expand = not n_refs and bool(options.get("enable_prompt_expansion", False))
    text = H3_EXPANDED_TEXT_TOKENS if expand else max(1, len(p.get("prompt") or "") // 4)
    tokens_in = n_refs * 1024 * 1024 / H3_PIXELS_PER_TOKEN
    unit = round((text * rates["text"] + tokens_in * rates["image_in"]
                  + pixels / H3_PIXELS_PER_TOKEN * rates["image_out"]) / 1e6, 6)
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6),
                note=f"Estimate: {count} × {res} image from fal's MiniMax token rates.")


_RID = re.compile(r"^([a-z0-9-]+(?:/[a-z0-9.-]+)+)::([a-zA-Z0-9-]+)$")


def submit(http, base: str, path: str, payload: dict, key: str) -> str:
    status, raw = http("POST", f"https://queue.fal.run/{path}", body=payload, headers=_auth(key), timeout=60)
    data = _json_response(status, raw, "submit")
    rid = data.get("request_id")
    if not isinstance(rid, str) or not _RID.fullmatch(f"{path}::{rid}"):
        raise ProviderError("fal submit returned no valid request ID.")
    return f"{path}::{rid}"


FAL_APP_NAMESPACES = ("workflows", "comfy")


def _queue_app(endpoint: str) -> str:
    """The app an endpoint belongs to: status and result live at owner/app/requests/ID, without the endpoint's
    sub-path (google/nano-banana-3/edit polls google/nano-banana-3), as fal_client's AppId builds them."""
    parts = endpoint.split("/")
    return "/".join(parts[:3] if parts[0] in FAL_APP_NAMESPACES else parts[:2])


_drafts: dict[str, str] = {}
_drafts_lock = threading.Lock()


def take_draft(rid: str) -> str | None:
    """The draft id a completed Kling 480p result reported, once. A second take is empty. Poll itself stays a
    (state, urls) pair so every caller that unpacks two values keeps working."""
    with _drafts_lock:
        return _drafts.pop(rid, None)


def poll(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    match = _RID.fullmatch(rid)
    if not match:
        raise ProviderError("Invalid fal request ID.")
    endpoint, request = match.groups()
    url = f"https://queue.fal.run/{_queue_app(endpoint)}/requests/{request}"
    status, raw = http("GET", url + "/status", headers=_auth(key), timeout=30)
    data = _json_response(status, raw, "status")
    state = data.get("status")
    if state in ("IN_QUEUE", "IN_PROGRESS"):
        return "running", []
    if state != "COMPLETED":
        raise ProviderError(f"fal request failed: {data.get('error') or state or 'unknown status'}",
                            rejected=state in ("FAILED", "CANCELED"))
    status, raw = http("GET", url, headers=_auth(key), timeout=30)
    data = _json_response(status, raw, "result")
    # Nano Banana 3: layer decomposition returns "layers"; SVG layering returns "svg" and a PNG "preview_image".
    media = data.get("images") or data.get("layers") or [data[name] for name in ("svg", "preview_image", "image", "video", "exr_frames", "matte_video", "cutout_video",
                                                           "model_glb", "model_obj_zip", "thumbnail") if data.get(name)]
    urls = [item.get("url") for item in media if isinstance(item, dict) and item.get("url")]
    if not urls:
        raise ProviderError("fal result contained no downloadable images, video or 3D files.")
    draft_id = data.get("draft_id")
    if isinstance(draft_id, str) and draft_id.strip():
        with _drafts_lock:
            _drafts[rid] = draft_id.strip()
    return "completed", urls


def account_balance(http, base: str, key: str):
    # The API key preset cannot read /account/billing (requires billing:usage:read).
    return None

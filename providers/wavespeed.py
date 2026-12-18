"""WaveSpeed model catalog and provider defaults.

This module is the single source for WaveSpeed model schemas, list prices, and
provider settings. The app loads it through server.py; another provider can
supply its own catalog and API adapter without changing these defaults.
"""
from __future__ import annotations

import json
import math
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from providers import IDEOGRAM_ASPECTS, IDEOGRAM_EDIT_OPTIONS, IDEOGRAM_QUALITY

BASE = os.environ.get("WAVESPEED_BASE_URL", "https://api.wavespeed.ai/api/v3").rstrip("/")
KEY_ENV = "WAVESPEED_API_KEY"
KEY_NAME = "wavespeed"
REFURLS_FILE = "refurls.json"
MODEL_OVERRIDES_FILE = "models_override.json"
MACHINE_KEY_FILE = "machine.key"
URL_TTL = 7 * 24 * 3600 - 3600  # hosted files last 7 days; stop trusting them an hour early
MAX_PARALLEL = 64
POLL_SECONDS = 1.5
JOB_TIMEOUT = 15 * 60
VIDEO_TIMEOUT = 45 * 60
SITE = os.environ.get("MONDOCRAFT_SITE", "https://wavespeed.ai/models").rstrip("/")
DISPLAY_NAME = "WaveSpeed"
KEY_PAGE = "https://wavespeed.ai/accesskey"  # where an account creates API keys; linked beside the key field
NSFW_GROUP = "Spicy"  # WaveSpeed's name for its models that allow NSFW output (flagged nsfw=True)
ADVANCED_OPTIONS = {
    "startup_check_enabled": dict(type="bool", label="Check WaveSpeed models when the app starts", default=True,
                                  help="Reads public model pages and compares the API model list with the last successful check."),
    "base_url": dict(type="url", label="API address", default=BASE, api_destination=True,
                     help="Where generation and price requests are sent."),
    "site_url": dict(type="url", label="Model pages address", default=SITE,
                     help="Used by the optional startup check."),
}
WATCH_SEQUENTIAL = ["bytedance/seedream-v5.0-pro/sequential", "bytedance/seedream-v5.0-pro-sequential",
                    "bytedance/seedream-v5.0-pro/edit-sequential"]
WATCH_4K = ["bytedance/seedream-v5.0-pro", "bytedance/seedream-v5.0-pro/edit"]
DEFAULT_DISCOUNTS = {"gpt2": 5, "seedream5-pro": 10, "nano-banana-pro": 10, "qwen3-pro": 0, "seedream45-seq": 0}


from providers import ProviderError  # noqa: E402  (re-exported: server uses provider.ProviderError)

# --------------------------------------------------------------------------
# Model registry. Sent to the browser, so the GUI is driven entirely by this.
# Schemas verified against WaveSpeed's model pages on 2026-11-01 (qwen3-pro re-checked 2026-11-02). If WaveSpeed
# changes a field, edit it here (or drop overrides into models_override.json).
#   t2i / edit      endpoint paths (edit is used whenever reference images exist)
#   aspects         aspect-ratio choices ("auto" = omit, let the model decide)
#   aspects_edit    optional narrower list when reference images are present
#   resolutions     "1k"/"2k"/"4k" style tiers (sequential model turns them into pixels)
#   size_max        longest side in pixels for models whose size field is "width*height"; the tier is
#                   scaled down to fit it. edit_size_max replaces it when reference images are present,
#                   because the generate and edit endpoints of one model can accept different maxima.
#   formats         output_format choices; empty = model has no such field
#   options         extra per-model controls, sent as-is in the payload
#   seed            model accepts "seed" (-1 = random)
#   negative        model accepts "negative_prompt"
#   sequential      one request yields up to max_count images (max_images)
#   edit_image_field   payload field for reference images; "image" and "sref" take the first image only
#   edit_extra_field   field for the images after the first when edit_image_field takes one
#   edit_omit       payload fields the edit endpoint does not accept (dropped when reference images exist)
# --------------------------------------------------------------------------
# USD list prices per image, read from WaveSpeed's model pages 2026-11-01 (the pages say the
# final charge prevails, and some show temporary discounts that are NOT applied here).
#   key         option whose value selects the table row (None = tables are keyed by resolution only)
#   free_refs / extra_ref   edit calls include this many input images, each further one costs extra_ref
#   per_image   price is per output image of ONE request (sequential model) instead of per request
PRICES = {
    "gpt2": dict(key="quality", free_refs=1, extra_ref=0.012,
        t2i={"low": {"1k": .01, "2k": .02, "4k": .03}, "medium": {"1k": .06, "2k": .10, "4k": .18}, "high": {"1k": .22, "2k": .40, "4k": .72}},
        edit={"low": {"1k": .02, "2k": .03, "4k": .04}, "medium": {"1k": .07, "2k": .11, "4k": .19}, "high": {"1k": .23, "2k": .41, "4k": .73}}),
    "seedream5-pro": dict(key=None, free_refs=1, extra_ref=0.003,
        t2i={"1k": .045, "1.5k": .045, "2k": .09}, edit={"1k": .045, "1.5k": .045, "2k": .09}),
    "nano-banana-pro": dict(key=None, free_refs=99, extra_ref=0,
        t2i={"1k": .14, "2k": .14, "4k": .24}, edit={"1k": .14, "2k": .14, "4k": .24}),
    "qwen3-pro": dict(key=None, free_refs=0, extra_ref=0.003,   # Qwen Image 3.0 *Pro* (the standard tier is deliberately not offered)
        t2i={"1k": .04, "2k": .075}, edit={"1k": .04, "2k": .075}),
    "seedream45-seq": dict(key=None, free_refs=99, extra_ref=0, per_image=True,
        t2i={"1k": .04, "2k": .04, "4k": .04}, edit={"1k": .04, "2k": .04, "4k": .04}),
    # Spicy: WaveSpeed lists the same base price as the matching standard image-to-video endpoint.
    "seedance25-spicy": dict(per_second={"480p": .18, "720p": .36, "1080p": .90, "4k": 1.80}),
    "seedance20-spicy": dict(per_second={"480p": .12, "720p": .24, "1080p": .60, "4k": 1.20}),
    "wan3-spicy": dict(per_second={"480p": .05, "720p": .10, "1080p": .20}),
}
A10 = ["1:1", "3:2", "2:3", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]
A15 = ["1:1", "1:2", "2:1", "1:3", "3:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "9:21", "21:9"]
MODELS = {
    "gpt2": dict(
        label="GPT Image 2", t2i="openai/gpt-image-2/text-to-image", edit="openai/gpt-image-2/edit",
        max_refs=16, aspects=A15, resolutions=["1k", "2k", "4k"], default_aspect="5:4", default_resolution="1k",
        formats=["png", "jpeg", "webp"], seed=False, negative=False, sequential=False,
        options=[dict(key="quality", label="Quality", type="select", choices=["low", "medium", "high"], default="low")]),
    "seedream5-pro": dict(
        label="Seedream 5.0 Pro", t2i="bytedance/seedream-v5.0-pro", edit="bytedance/seedream-v5.0-pro/edit",
        max_refs=10, aspects=A15, resolutions=["1k", "1.5k", "2k"], default_aspect="3:2", default_resolution="1.5k",
        formats=["jpeg", "png"], seed=False, negative=False, sequential=False,
        options=[dict(key="prompt_optimization_mode", label="Prompt optimization", type="select",
                      choices=["standard", "fast"], default="standard")]),
    "nano-banana-pro": dict(
        label="Nano Banana Pro", t2i="google/nano-banana-pro/text-to-image", edit="google/nano-banana-pro/edit",
        max_refs=14, aspects=A10, resolutions=["1k", "2k", "4k"], default_aspect="5:4", default_resolution="2k",
        formats=["png", "jpeg"], seed=False, negative=False, sequential=False, options=[]),
    "qwen3-pro": dict(
        label="Qwen Image 3.0 Pro", t2i="alibaba/qwen-image-3.0-pro/text-to-image", edit="alibaba/qwen-image-3.0-pro/edit",
        max_refs=3, aspects=["auto"] + A15,
        resolutions=["1k", "2k"], default_aspect="5:4", default_resolution="1k", formats=[], seed=True, negative=False, sequential=False,
        options=[dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False)]),
    "seedream45-seq": dict(
        label="Seedream 4.5 Sequential", t2i="bytedance/seedream-v4.5/sequential",
        edit="bytedance/seedream-v4.5/edit-sequential", max_refs=10,
        aspects=["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"], resolutions=["1k", "2k", "4k"],
        default_aspect="4:3", default_resolution="4k", formats=[], seed=False, negative=False, sequential=True, max_count=15, options=[]),
}


def _default_format(formats: list[str]) -> str | None:
    """PNG wherever an image model offers it, then JPEG, then the model's first format."""
    return next((f for f in ("png", "jpeg") if f in formats), formats[0] if formats else None)


for _m in MODELS.values():
    _m["default_format"] = _default_format(_m["formats"])


# Endpoint paths and input fields below were checked against GET /api/v3/models on 2026-11-05.
def _image(label: str, t2i: str, edit: str, *, max_refs: int, aspects: list[str] | None = None,
           resolutions: list[str] | None = None, default_resolution: str | None = None,
           formats: list[str] | None = None, seed: bool = False, negative: bool = False,
           options: list[dict] | None = None, size_max: int | None = None,
           edit_size_max: int | None = None,
           size_map: dict[str, str] | None = None, edit_image_field: str = "images",
           variants: dict[str, tuple[str, str]] | None = None,
           t2i_only_options: tuple[str, ...] = (), edit_only_options: tuple[str, ...] = (),
           default_aspect: str = "1:1", count_per_request: int = 1, aspects_edit: list[str] | None = None,
           edit_extra_field: str | None = None, edit_omit: tuple[str, ...] = ()) -> dict:
    """Image families from the WaveSpeed model selector, using its API catalog schemas."""
    resolutions = resolutions if resolutions is not None else []
    formats = formats if formats is not None else []
    return dict(label=label, t2i=t2i, edit=edit, max_refs=max_refs, aspects=aspects or A15,
                resolutions=resolutions, default_aspect=default_aspect,
                default_resolution=default_resolution or (resolutions[0] if resolutions else None),
                formats=formats, default_format=_default_format(formats),
                seed=seed, negative=negative, sequential=False, options=options or [],
                size_max=size_max, edit_size_max=edit_size_max, size_map=size_map,
                edit_image_field=edit_image_field,
                variants=variants, t2i_only_options=t2i_only_options, edit_only_options=edit_only_options,
                count_per_request=count_per_request, remote_price=True,
                **({"aspects_edit": aspects_edit} if aspects_edit else {}),
                edit_extra_field=edit_extra_field, edit_omit=edit_omit)


_NB_ASPECTS = A10 + ["1:4", "4:1", "1:8", "8:1"]
_FMT = ["jpeg", "png", "webp"]
_NB_FMT = ["png", "jpeg"]
_SEARCH = [dict(key="enable_web_search", label="Web search", type="bool", default=False),
           dict(key="enable_image_search", label="Image search", type="bool", default=False)]
_EXPAND = [dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False)]
# WaveSpeed's content filter is an opt-in request control: every model accepts it without its schema declaring it.
# Every WaveSpeed model shows it, off by default, and every request sends the choice (see build_payload).
CONTENT_FILTER = dict(key="enable_content_filter", label="Content filter", type="bool", default=False,
                      every_endpoint=True)


def _mai27(flash=False):
    # WaveSpeed's edit endpoints follow the source shape and return about 1 MP.
    # 1k stays the default here: unlike Ideogram 4.6 below, WaveSpeed charges four times more at 2k
    # ($0.035 / $0.14, Flash $0.0103 / $0.041 per image, model pages read 2026-11-21).
    tier = "-flash" if flash else ""
    root = f"microsoft/mai-image-2.7{tier}"
    return _image("MAI Image 2.7" + (" Flash" if flash else ""), root + "/text-to-image", root + "/edit",
                  max_refs=5, aspects=IDEOGRAM_ASPECTS + ["21:9", "9:21", "4:1", "1:4"],
                  aspects_edit=["auto"], resolutions=["1k", "2k"], edit_omit=("aspect_ratio", "resolution"))


def _kling_image4(image_set=False):
    # https://wavespeed.ai/models/kwaivgi/kling-image-v4.0/{edit,image-set}
    endpoint = "kwaivgi/kling-image-v4.0/" + ("image-set" if image_set else "edit")
    minimum, maximum, default = (2, 10, 4) if image_set else (1, 9, 1)
    model = _image(
        "Kling Image 4.0 " + ("Image Set" if image_set else "Edit"),
        endpoint if image_set else "", endpoint, max_refs=10,
        aspects=["auto", "1:1", "3:2", "2:3", "3:4", "4:3", "9:16", "16:9", "21:9"],
        default_aspect="auto", resolutions=["2k", "4k", "8k"], formats=["png", "jpeg", "webp"],
        options=[dict(key="num_images", label="Images per request", type="number", step=1,
                      minimum=minimum, maximum=maximum, default=default, send_default=True)],
    )
    return dict(model, needs_image=not image_set, prompt_required=True)


MODELS.update({
    # WaveSpeed's price tables (model pages read 2026-11-21) charge the same for 1k and 2k at every quality
    # tier on both endpoints: text-to-image $0.008 / $0.03 / $0.06 / $0.10 and edit $0.008 / $0.03 / $0.06 /
    # $0.22 for very_low / low / medium / high, 4k $0.06 / $0.12 / $0.20 and $0.06 / $0.20 / $0.60. So 2k is
    # the default; 4k costs more and stays opt-in, and very_low is capped at 2k by the provider.
    "ideogram46": dict(_image("Ideogram 4.6", "ideogram-ai/ideogram-v4.6", "ideogram-ai/ideogram-v4.6/edit",
                         max_refs=5, edit_image_field="image", edit_extra_field="reference_images",
                         aspects=IDEOGRAM_ASPECTS, aspects_edit=["auto"] + IDEOGRAM_ASPECTS,
                         resolutions=["1k", "2k", "4k"], default_resolution="2k",
                         options=[dict(key="quality", label="Quality", type="select", choices=IDEOGRAM_QUALITY, default="medium"),
                                  dict(key="background", label="Background", type="select", choices=["opaque", "transparent"], default="opaque"),
                                  *_EXPAND, *IDEOGRAM_EDIT_OPTIONS],
                         t2i_only_options=("enable_prompt_expansion", "background"),
                         edit_only_options=("edit_precision", "mask_url")), image_style="ideogram46"),
    "mai-image27": _mai27(),
    "mai-image27-flash": _mai27(flash=True),
    "kling-image4-edit": _kling_image4(),
    "kling-image4-set": _kling_image4(image_set=True),
    "bria-rmbg3": dict(_image("Bria RMBG 3.0", "", "bria/remove-background-3.0",
                             max_refs=1, aspects=["auto"], default_aspect="auto", edit_image_field="image"),
                       needs_image=True, prompt_optional=True, no_prompt=True, no_aspect=True),
    "seedream55": _image("Seedream 5.5", "bytedance/seedream-v5.5", "bytedance/seedream-v5.5/edit",
                          max_refs=10, resolutions=["1k", "1.5k", "2k"], default_resolution="1.5k",
                          default_aspect="3:2", formats=["png", "jpeg"],
                          options=[dict(key="background", label="Background", type="select",
                                        choices=["auto", "transparent", "opaque"], default="auto",
                                        help="Transparent requires PNG output.")]),
    "seedream55-layers": _image("Seedream 5.5 Layer Decomposition", "", "bytedance/seedream-v5.5/layer-decomposition",
                                 max_refs=1, aspects=["auto"], default_aspect="auto",
                                 resolutions=["1k", "1.5k", "2k"], default_resolution="1.5k", formats=["png", "jpeg"],
                                 edit_image_field="image",
                                 options=[dict(key="max_images", label="Maximum output images", type="number",
                                               minimum=2, maximum=100, step=1, default=5, send_default=True,
                                               help="Includes the base image and layers. Billed per image; check the total before generating.")]),
    "seedream5-flash": _image("Seedream 5 Flash", "bytedance/seedream-v5.0-flash", "bytedance/seedream-v5.0-flash/edit",
                              max_refs=10, resolutions=["1k", "1.5k", "2k"], default_resolution="2k", formats=["jpeg", "png"]),
    "seedream5-lite": _image("Seedream 5 Lite", "bytedance/seedream-v5.0-lite", "bytedance/seedream-v5.0-lite/edit",
                             max_refs=10, resolutions=["1k", "2k", "4k"], default_resolution="4k", formats=["jpeg", "png"], size_max=16384),
    "seedream45": _image("Seedream 4.5", "bytedance/seedream-v4.5", "bytedance/seedream-v4.5/edit",
                          max_refs=10, resolutions=["1k", "2k", "4k"], default_resolution="4k", size_max=16384),
    "gpt26": _image("GPT Image 2.6", "openai/gpt-image-2.6-flare/text-to-image", "openai/gpt-image-2.6-flare/edit",
                     max_refs=16, resolutions=["1k", "2k", "4k"], formats=["png", "jpeg", "webp"],
                     options=[dict(key="variant", label="Variant", type="select", choices=["Flare", "Sunburst"], default="Sunburst",
                                   help="Sunburst: higher fidelity, takes longer. Flare: faster. Same price."),
                              dict(key="quality", label="Quality", type="select",
                                   choices=["low", "medium", "high", "xhigh", "max"], default="low"),
                              dict(key="complexity", label="Complexity", type="select",
                                   choices=["low", "medium", "high"], default="high",
                                   help="How much the model plans before drawing. Higher improves layout on detailed prompts and takes longer; the price stays the same."),
                              dict(key="mask_image", label="Mask image URL (edit)", type="text", default="",
                                   help="Optional. White areas of the mask are edited; the rest of the first reference stays. Use a mask or a markup image, not both."),
                              dict(key="markup_image", label="Markup image URL (edit)", type="text", default="",
                                   help="Optional. A transparent PNG of circles, arrows or notes drawn over the first reference to show where and how to edit it.")],
                     variants={"Flare": ("openai/gpt-image-2.6-flare/text-to-image", "openai/gpt-image-2.6-flare/edit"),
                               "Sunburst": ("openai/gpt-image-2.6-sunburst/text-to-image", "openai/gpt-image-2.6-sunburst/edit")},
                     edit_only_options=("mask_image", "markup_image")),
    "gpt25": _image("GPT Image 2.5", "openai/gpt-image-2.5-flare/text-to-image", "openai/gpt-image-2.5-flare/edit",
                     max_refs=16, resolutions=["1k", "2k", "4k"], formats=["png", "jpeg", "webp"],
                     options=[dict(key="variant", label="Variant", type="select", choices=["Flare", "Sunburst"], default="Sunburst",
                                   help="Sunburst: higher fidelity, takes longer. Flare: faster. Same price."),
                              dict(key="quality", label="Quality", type="select",
                                   choices=["low", "medium", "high", "xhigh", "max"], default="low"),
                              dict(key="mask_image", label="Mask image URL (edit)", type="text", default="",
                                   help="Optional. White areas of the mask are edited; the rest of the first reference stays.")],
                     variants={"Flare": ("openai/gpt-image-2.5-flare/text-to-image", "openai/gpt-image-2.5-flare/edit"),
                               "Sunburst": ("openai/gpt-image-2.5-sunburst/text-to-image", "openai/gpt-image-2.5-sunburst/edit")},
                     edit_only_options=("mask_image",)),
    "gpt15": _image("GPT Image 1.5", "openai/gpt-image-1.5/text-to-image", "openai/gpt-image-1.5/edit",
                     max_refs=10, aspects=["1:1", "2:3", "3:2"], formats=["jpeg", "png"],
                     size_map={"1:1": "1024*1024", "2:3": "1024*1536", "3:2": "1536*1024"},
                     options=[dict(key="quality", label="Quality", type="select",
                                   choices=["low", "medium", "high"], default="low"),
                              dict(key="background", label="Background", type="select",
                                   choices=["opaque", "transparent", "auto"], default="opaque"),
                              dict(key="input_fidelity", label="Input fidelity", type="select",
                                   choices=["low", "high"], default="high")],
                     edit_only_options=("input_fidelity",)),
    # Nano Banana 3 (Google gemini-nano-banana-3, GA 2026-12-08:
    # https://blog.google/innovation-and-ai/models-and-research/gemini-models/nano-banana-3/).
    # Schemas from the WaveSpeed model pages, read 2026-12-08:
    # https://wavespeed.ai/models/google/nano-banana-3/text-to-image and /edit.
    # Google's image guide (https://aistudio.google.com/docs/image-generation) allows 14 reference images,
    # 10 of them high-fidelity objects, and native 1K–8K with the same 14 ratios WaveSpeed lists. Edit leaves
    # aspect_ratio off when the choice is auto, so the output follows the input image. 1k is the default:
    # WaveSpeed's page prices 2k higher ($0.07 against $0.05 at 1k).
    "nano-banana3": _image("Nano Banana 3", "google/nano-banana-3/text-to-image", "google/nano-banana-3/edit",
                            max_refs=14, aspects=_NB_ASPECTS, aspects_edit=["auto"] + _NB_ASPECTS,
                            resolutions=["1k", "2k", "4k", "8k"], default_resolution="1k", formats=_NB_FMT,
                            options=[dict(key="background", label="Background", type="select",
                                          choices=["auto", "transparent", "opaque"], default="auto",
                                          help="Transparent requires PNG output."),
                                     *_SEARCH]),
    "nano-banana21": _image("Nano Banana 2.1", "google/nano-banana-2.1/text-to-image", "google/nano-banana-2.1/edit",
                             max_refs=14, aspects=_NB_ASPECTS, resolutions=["1k", "2k", "4k"],
                             formats=_NB_FMT, options=_SEARCH),
    "nano-banana2": _image("Nano Banana 2", "google/nano-banana-2/text-to-image", "google/nano-banana-2/edit",
                            max_refs=14, aspects=_NB_ASPECTS, resolutions=["0.5k", "1k", "2k", "4k"],
                            default_resolution="0.5k", formats=_NB_FMT, options=_SEARCH),
    "nano-banana2-lite": _image("Nano Banana 2 Lite", "google/nano-banana-2-lite/text-to-image", "google/nano-banana-2-lite/edit",
                                 max_refs=14, aspects=_NB_ASPECTS, formats=_NB_FMT),
    "nano-banana": _image("Nano Banana", "google/nano-banana/text-to-image", "google/nano-banana/edit",
                           max_refs=10, aspects=A10, formats=_NB_FMT),
    "minimax-h3": _image("MiniMax H3", "wavespeed-ai/minimax-h3/text-to-image", "wavespeed-ai/minimax-h3/image-edit",
                          max_refs=9, resolutions=["1k", "1.5k", "2k"], formats=_FMT, seed=True),
    "p-h3": _image("P-H3 Image", "wavespeed-ai/p-h3-image/text-to-image", "wavespeed-ai/p-h3-image/edit",
                    max_refs=9, resolutions=["1k", "1.5k", "2k", "3k", "4k"], formats=_FMT, seed=True),
    "qwen3": _image("Qwen Image 3.0", "alibaba/qwen-image-3.0/text-to-image", "alibaba/qwen-image-3.0/edit",
                     max_refs=3, resolutions=["1k", "2k"], default_resolution="2k", seed=True, options=_EXPAND),
    "qwen2": _image("Qwen Image 2.0", "wavespeed-ai/qwen-image-2.0/text-to-image", "wavespeed-ai/qwen-image-2.0/edit",
                     max_refs=3, resolutions=["1k", "2k", "4k"], default_resolution="4k", size_max=4096, seed=True),
    "qwen": _image("Qwen Image", "wavespeed-ai/qwen-image/text-to-image", "wavespeed-ai/qwen-image/edit",
                    max_refs=1, resolutions=["1k"], formats=_FMT, size_max=1536, seed=True, edit_image_field="image"),
    # Alibaba caps WAN image output by total pixels, and the cap differs between the generate and edit
    # endpoints (maker API references read 2026-12-04): wan2.7-image offers 1K/2K only — 4K is Pro-only;
    # wan2.6-t2i tops out at 1440*1440 while wan2.6-image reaches 2048*2048; wan2.5-t2i-preview tops out at
    # 1440*1440 while wan2.5-i2i-preview reaches only 1280*1280. WaveSpeed's schema maxima (4096 / 2880 /
    # 2560) are looser than what its endpoints accept, so the tiers are clamped to the maker's own limits.
    "wan27-image": _image("WAN 2.7", "alibaba/wan-2.7/text-to-image", "alibaba/wan-2.7/image-edit",
                           max_refs=9, resolutions=["1k", "2k"], default_resolution="2k", size_max=2048, seed=True,
                           options=[dict(key="thinking_mode", label="Thinking mode", type="bool", default=True)],
                           t2i_only_options=("thinking_mode",)),
    "wan26-image": _image("WAN 2.6", "alibaba/wan-2.6/text-to-image", "alibaba/wan-2.6/image-edit",
                           max_refs=3, resolutions=["1k", "2k"], default_resolution="2k", size_max=1440,
                           edit_size_max=2048, seed=True, options=_EXPAND),
    "wan25-image": _image("WAN 2.5", "alibaba/wan-2.5/text-to-image", "alibaba/wan-2.5/image-edit",
                           max_refs=2, resolutions=["1k", "2k"], default_resolution="2k", size_max=1440,
                           edit_size_max=1280, seed=True, negative=True,
                           options=_EXPAND, t2i_only_options=("enable_prompt_expansion",)),
    # FLUX 3.1 Image (BFL GA 2026-12-03): quality and fast modes, 1K/2K/4K tiers, up to 10 reference images,
    # no seed field. Schemas from GET /api/v3/models and free price quotes on 2026-12-04: quality $0.03/$0.06/$0.28
    # and fast $0.015/$0.04/$0.11 at 1k/2k/4k; the edit endpoint prices the same and its references are free.
    # Omitting aspect_ratio on edit follows the first image ("auto"); bounding_boxes and mask_image have no page
    # control and are not sent, like the BFL provider's own FLUX 3.1 entry.
    "flux31": _image("FLUX 3.1", "black-forest-labs/flux-3.1-image/text-to-image",
                     "black-forest-labs/flux-3.1-image/edit", max_refs=10,
                     aspects=["21:9", "2:1", "16:9", "3:2", "7:5", "4:3", "5:4", "1:1",
                              "4:5", "3:4", "5:7", "2:3", "9:16", "1:2"],
                     aspects_edit=["auto", "21:9", "2:1", "16:9", "3:2", "7:5", "4:3", "5:4", "1:1",
                                   "4:5", "3:4", "5:7", "2:3", "9:16", "1:2"],
                     resolutions=["1k", "2k", "4k"], formats=["jpeg", "png"],
                     options=[dict(key="mode", label="Mode", type="select",
                                   choices=["quality", "fast"], default="quality")]),
    "flux3-klein": _image("FLUX 3 Klein", "wavespeed-ai/flux-3-klein-image-distilled/text-to-image",
                           "wavespeed-ai/flux-3-klein-image-distilled/edit", max_refs=3,
                           resolutions=["1k", "1.5k", "2k"], formats=_FMT, seed=True,
                           options=[dict(key="variant", label="Variant", type="select",
                                         choices=["Distilled", "Base"], default="Distilled")],
                           variants={"Distilled": ("wavespeed-ai/flux-3-klein-image-distilled/text-to-image",
                                                   "wavespeed-ai/flux-3-klein-image-distilled/edit"),
                                     "Base": ("wavespeed-ai/flux-3-klein-image-base/text-to-image",
                                              "wavespeed-ai/flux-3-klein-image-base/edit")}),
    "flux2-klein": _image("FLUX 2 Klein", "wavespeed-ai/flux-2-klein-9b/text-to-image",
                           "wavespeed-ai/flux-2-klein-9b/edit", max_refs=3,
                           resolutions=["1k", "2k"], default_resolution="2k", size_max=2048, seed=True,
                           options=[dict(key="variant", label="Variant", type="select",
                                         choices=["9B", "4B"], default="9B")],
                           variants={"9B": ("wavespeed-ai/flux-2-klein-9b/text-to-image",
                                            "wavespeed-ai/flux-2-klein-9b/edit"),
                                     "4B": ("wavespeed-ai/flux-2-klein-4b/text-to-image",
                                            "wavespeed-ai/flux-2-klein-4b/edit")}),
    "z-image-turbo": _image("Z-Image Turbo", "wavespeed-ai/z-image/turbo", "wavespeed-ai/z-image-turbo/image-to-image",
                             max_refs=1, resolutions=["1k"], formats=_FMT, size_max=1536,
                             edit_image_field="image", seed=True,
                             options=[dict(key="strength", label="Strength", type="number", default=0.6,
                                           minimum=0, maximum=1, step=0.05)]),
    "nano-banana-pro-ultra": _image("Nano Banana Pro Ultra", "google/nano-banana-pro/text-to-image-ultra",
                                     "google/nano-banana-pro/edit-ultra", max_refs=14, aspects=A10,
                                     resolutions=["4k", "8k"], formats=_NB_FMT),
    "nano-banana-pro-multi": _image("Nano Banana Pro Multi", "google/nano-banana-pro/text-to-image-multi",
                                     "google/nano-banana-pro/edit-multi", max_refs=14, aspects=["3:2", "2:3", "3:4", "4:3"],
                                     default_aspect="3:2", formats=_NB_FMT, count_per_request=2),
})
MODELS["seedream55"]["default_visible"] = True
MODELS["seedream55-layers"].update(needs_image=True, prompt_optional=True, no_aspect=True, default_visible=True)

# Added 2026-11-06; schemas from GET /api/v3/models that day. None of these endpoints has a safety setting of its
# own: WaveSpeed's content filter (off by default) is the only moderation control.
MODELS.update({
    "grok-image2": _image("Grok Imagine Image 2.0", "x-ai/grok-imagine-image-v2.0/text-to-image",
                          "x-ai/grok-imagine-image-v2.0/edit", max_refs=3,
                          aspects=["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "2:1", "1:2",
                                   "19.5:9", "9:19.5", "20:9", "9:20"],
                          aspects_edit=["auto"],   # the edit endpoint takes no aspect ratio
                          resolutions=["1k", "2k"], default_resolution="2k",
                          options=[dict(key="quality", label="Quality", type="select",
                                        choices=["low", "medium"], default="medium")]),
    "midjourney81": _image("Midjourney V8.1", "midjourney/text-to-image", "midjourney/text-to-image",
                           max_refs=1, edit_image_field="sref",   # the image slot is the style reference
                           aspects=["1:1", "9:16", "16:9", "4:3", "3:4", "2:3", "3:2", "9:21", "21:9"], seed=True,
                           options=[dict(key="hd", label="HD", type="bool", default=False),
                                    dict(key="quality", label="Quality", type="select", choices=[1, 4], default=1),
                                    dict(key="stylize", label="Stylize (0 to 1000)", type="number", default=0,
                                         minimum=0, maximum=1000, step=1),
                                    dict(key="chaos", label="Chaos (0 to 100)", type="number", default=0,
                                         minimum=0, maximum=100, step=1),
                                    dict(key="weird", label="Weird (0 to 3000)", type="number", default=0,
                                         minimum=0, maximum=3000, step=1)]),
    "ideogram45": _image("Ideogram 4.5", "ideogram-ai/ideogram-v4.5", "ideogram-ai/ideogram-v4.5/edit",
                         max_refs=5, edit_image_field="image", edit_extra_field="reference_images",
                         aspects=["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
                         aspects_edit=["auto"],   # an edit keeps the source image's size
                         edit_omit=("resolution",), resolutions=["1k", "2k"], default_resolution="2k",
                         options=[dict(key="quality", label="Quality", type="select",
                                       choices=["low", "medium", "high"], default="medium"),
                                  dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False),
                                  dict(key="edit_precision", label="Edit precision (edit)", type="select",
                                       choices=["regular", "high"], default="regular",
                                       help="High restores the pixels the edit leaves unchanged."),
                                  dict(key="mask_url", label="Mask image URL (edit)", type="text", default="",
                                       help="Optional. Same size as the first image: black areas are edited, white areas stay. "
                                            "With a mask, up to 3 further images guide the edit.")],
                         t2i_only_options=("enable_prompt_expansion",),
                         edit_only_options=("edit_precision", "mask_url")),
    "krea3": _image("Krea 3", "krea/v3/text-to-image", "krea/v3/edit", max_refs=8,
                    resolutions=["1k", "2k"], default_resolution="2k", size_max=4096,
                    formats=["png", "jpeg"], negative=True,
                    options=[dict(key="model", label="Variant", type="select", choices=["berry", "jam"], default="berry",
                                  help="Berry favors quality and uses the negative prompt; Jam favors speed."),
                             dict(key="reasoning_level", label="Reasoning", type="select",
                                  choices=["low", "medium"], default="low",
                                  help="Medium reads the prompt more closely and takes longer.")]),
    # MiniMax's own hosted H3 Image (not the open-weights MiniMax H3 above). Schemas from GET /api/v3/models on
    # 2026-11-10: the edit endpoint takes 1 to 16 images and picks the aspect ratio itself when none is sent.
    # 1k and 2k cost the same, so 2k is the default.
    "minimax-h3-image": _image("MiniMax H3 Image", "minimax/h3-image/text-to-image", "minimax/h3-image/edit",
                                max_refs=16, aspects_edit=["auto"] + A15, resolutions=["1k", "2k", "4k"],
                                default_resolution="2k", formats=_FMT),
    # The live quote charges more for 2K in both Highspeed modes.
    "minimax-h3-image-highspeed": _image(
        "MiniMax H3 Image Highspeed", "minimax/h3-image-highspeed/text-to-image", "minimax/h3-image-highspeed/edit",
        max_refs=16, aspects_edit=["auto"] + A15, resolutions=["1k", "2k", "4k"], default_resolution="1k", formats=_FMT),
})

# Models whose makers document that only the first N reference images get full attention (described as
# "high fidelity", "preserved with richer detail", "works best with up to N"); the later slots are
# supplementary. The UI gives those first N slots a teal glow.
PRIORITY_REFS = {
    "nano-banana-pro": 6, "nano-banana-pro-ultra": 6, "nano-banana-pro-multi": 6,   # Google: 6 high-fidelity objects of 14
    "nano-banana3": 10, "nano-banana21": 10, "nano-banana2": 10,   # Google: 10 high-fidelity objects of 14
    "nano-banana": 3,   # Google: Gemini 2.5 Flash Image works best with up to 3 input images
    "gpt15": 5,         # OpenAI: gpt-image-1.5 preserves the first 5 input images with higher fidelity
}
for _k, _n in PRIORITY_REFS.items():
    MODELS[_k]["priority_refs"] = _n


_ASP_SD = ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"]
_ASP_WAN = ["16:9", "9:16", "1:1", "4:3", "3:4"]
_AUDIO = dict(key="generate_audio", label="Generate audio", type="bool", default=True)


# "Spicy" (less filtered) variants: image-to-video only, so they need a first-frame image; the prompt is optional.
# Listed at the bottom of the model menu. Schemas from WaveSpeed's authenticated model list 2026-11-02 (their public
# pages are hidden); the Fast / Mini / Prime spicy tiers of these three are deliberately not offered. HappyWan Prime
# Spicy and HappyWan Spicy come from the video catalog (build_video_catalog.py) instead.
def _spicy(label: str, i2v: str, *, aspects: list[str], resolutions: list[str], durations: tuple[int, int],
           options: list[dict]) -> dict:
    return dict(label=label, kind="video", nsfw=True, needs_image=True, modes=["frames"], t2i=i2v, edit=i2v,
                t2v=None, i2v=i2v, r2v=None, frames_max=2, refs_max=0, max_refs=2, refs_field=None,
                aspects=aspects, aspects_frames=aspects, aspects_refs=aspects, default_aspect="auto",
                resolutions=resolutions, default_resolution="720p", min_duration=durations[0], max_duration=durations[1],
                default_duration=5, formats=[], seed=True, negative=False, sequential=False, options=options, refs_hint="")


MODELS.update({
    "seedance25-spicy": _spicy("Seedance 2.5 Spicy", "bytedance/seedance-2.5/image-to-video-spicy", aspects=["auto"],
                               resolutions=["480p", "720p", "1080p", "4k"], durations=(4, 30), options=[_AUDIO]),
    "seedance20-spicy": _spicy("Seedance 2.0 Spicy", "bytedance/seedance-2.0/image-to-video-spicy", aspects=["auto"] + _ASP_SD,
                               resolutions=["480p", "720p", "1080p", "4k"], durations=(4, 15), options=[_AUDIO]),
    "wan3-spicy": _spicy("Wan 3.0 Spicy", "alibaba/wan-3.0/image-to-video-spicy", aspects=["auto"] + _ASP_WAN,
                         resolutions=["480p", "720p", "1080p"], durations=(2, 30),
                         options=[_AUDIO, dict(key="enable_prompt_expansion", label="Prompt expansion", type="bool", default=False)]),
})
for _k, _p in PRICES.items():
    MODELS[_k]["price"] = _p


_VIDEO_DEFAULT_RESOLUTIONS = {
    # Highest resolution priced like each model's lowest option, from WaveSpeed price quotes on 2026-11-05.
    "seedance20-mini": "480p", "wan3-prime": "480p", "wan25-video": "480p",
    "happyhorse11": "480p", "gemini-omni12": "360p", "gemini-omni11": "360p", "veo31": "1080p",
    "vidu-q4": "540p", "vidu-q3": "540p", "grok15": "480p",
    # Kling 4.5 Preview's own default. 480p is the cheaper draft quality; 1080p is the endpoint default.
    "kling45": "1080p",
    **{f"copycat-{variant}": "480p" for variant in ("ranking", "podcast", "interview", "talking")},
}


# Video modes besides text-to-video, in menu order. Edit, extend and motion work from a source video ("video" input);
# avatar animates one image to an audio track. Edit and motion keep the source's length and shape. ref_edit (Vidu
# Q4's video-reference-edit) generates a new video guided by the image slots plus video references; it keeps its
# own duration and shape like references does.
MODES = ("frames", "refs", "ref_edit", "edit", "extend", "motion", "avatar")
FOLLOWS_SOURCE = ("edit", "extend", "motion")
SOURCE_MODES = ("edit", "extend", "motion", "avatar")   # chosen even with no images in the slots
_LIST_FIELDS = ("reference_images", "images", "reference_files")


def slot_plan(fields: dict) -> dict:
    """How an endpoint takes the image slots: a first frame (+ keyframes + last frame), a list of images,
    or only a last frame (extend)."""
    if "image" in fields:
        extra = fields.get("keyframes", {}).get("maxItems", 0) if "keyframes" in fields else 0
        return dict(kind="frames", field="image", max=1 + extra + ("last_image" in fields), last="last_image" in fields)
    field = next((name for name in _LIST_FIELDS if name in fields), None)
    if field:
        return dict(kind="list", field=field, max=fields[field].get("maxItems", 9))
    if "last_image" in fields:
        return dict(kind="last", field="last_image", max=1)
    return dict(kind="none", field=None, max=0)


def mode_image_limit(m: dict, mode: str | None) -> int:
    """Most images a video model takes in a mode."""
    if m.get("mode_max") and mode in m["mode_max"]:
        return m["mode_max"][mode]
    return m["refs_max"] if mode == "refs" else m.get("frames_max", m["max_refs"])


def _catalog_video(key: str, spec: dict) -> dict:
    """Expose all fields of each selected WaveSpeed video endpoint to the browser."""
    endpoints = spec["endpoints"]
    explicit_modes = bool(spec.get("explicit_modes"))
    modes = [mode for mode in MODES if mode in endpoints]
    if explicit_modes or not modes:
        modes.insert(0, "text")
    text = endpoints.get("text", {})["fields"] if "text" in endpoints else {}
    frames = endpoints.get("frames", {})["fields"] if "frames" in endpoints else {}
    reference = endpoints.get("refs", {})["fields"] if "refs" in endpoints else {}
    fields = [entry["fields"] for entry in endpoints.values()]
    resolution_sets = [set(f["resolution"].get("enum", [])) for f in fields if "resolution" in f and f["resolution"].get("enum")]
    resolutions = sorted(set.union(*resolution_sets), key=lambda r: int(re.match(r"\d+", r).group()) * (1024 if r.endswith("k") else 1)) if resolution_sets else []
    if not resolutions and any("size" in f for f in fields):
        resolutions = ["480p", "720p", "1080p"] if spec["label"] == "WAN 2.5" else ["720p", "1080p"]
    duration_sets = []
    for f in (entry["fields"] for mode, entry in endpoints.items() if mode not in FOLLOWS_SOURCE):
        d = f.get("duration")   # these follow their source's length, so their durations do not widen the range
        if d:
            duration_sets.append(set(d["enum"]) if d.get("enum") else set(range(d.get("minimum", 1), d.get("maximum", 30) + 1)))
    durations = sorted(set.union(*duration_sets)) if duration_sets else [5]
    def aspects(f):
        return f.get("aspect_ratio", {}).get("enum") or (["16:9", "9:16"] if "size" in f else ["auto"])
    all_fields = {name: prop for f in fields for name, prop in f.items()}
    controls = []
    for name in ("generate_audio", "enable_web_search", "enable_prompt_expansion", "sound", "bgm",
                 "movement_amplitude", "style", "shot_type", "cfg_scale", "keep_original_sound",
                 "captions", "caption_style", "board_style", "mode"):
        if name not in all_fields:
            continue
        prop = all_fields[name]
        if prop.get("type") == "boolean":
            controls.append(dict(key=name, label=name.replace("_", " ").capitalize(), type="bool",
                                 default=prop.get("default", name in ("generate_audio", "sound"))))
        elif prop.get("enum"):
            controls.append(dict(key=name, label=name.replace("_", " ").capitalize(), type="select",
                                 choices=prop["enum"], default=prop.get("default", prop["enum"][0])))
    if "b_roll" in all_fields:
        controls.append(dict(key="b_roll", label="B-roll", type="bool", default=False))
    if "generate_audio_switch" in all_fields:
        prop = all_fields["generate_audio_switch"]
        # Labeled by hand: the name list would invent "Generate audio switch". "Generate audio" is the existing label.
        controls.append(dict(key="generate_audio_switch", label="Generate audio", type="bool", default=bool(prop.get("default", True))))
    slots = {mode: slot_plan(entry["fields"]) for mode, entry in endpoints.items()}
    if "frames_last" in endpoints:
        slots["frames"] = dict(slots["frames"], max=2, last=True)
    ref_field = slots["refs"]["field"] if "refs" in slots else None
    refs_max = slots["refs"]["max"] if "refs" in slots else 0
    frames_max = slots["frames"]["max"] if "frames" in slots else 0
    default_mode = "text" if "text" in modes else None
    return dict(label=spec["label"], kind="video", modes=modes, default_mode=default_mode, explicit_modes=explicit_modes,
                duration_price_with_base=key.startswith("copycat-"),
                t2i=(endpoints.get("text") or endpoints["frames"])["id"],
                edit=(endpoints.get("frames") or endpoints.get("refs") or endpoints["text"])["id"],
                t2v=endpoints.get("text", {}).get("id"), i2v=endpoints.get("frames", {}).get("id"),
                r2v=endpoints.get("refs", {}).get("id"), catalog_endpoints=endpoints,
                frames_max=frames_max, refs_max=refs_max, refs_field=ref_field, slots=slots,
                mode_max={mode: slots[mode]["max"] for mode in modes},
                max_refs=max([frames_max, refs_max] + [slots[mode]["max"] for mode in modes]),
                aspects=aspects(text) if text else ["auto"],
                # The frames mode also feeds a frames_last endpoint, so its aspects are offered there too.
                aspects_frames=["auto"] + [a for a in dict.fromkeys([*aspects(frames),
                    *(aspects(endpoints["frames_last"]["fields"]) if "frames_last" in endpoints else [])])
                    if a != "auto"],
                aspects_refs=aspects(reference) if explicit_modes else ["auto"] + [a for a in aspects(reference) if a != "auto"],
                # Any other endpoint mode (Vidu Q4's ref_edit) keeps its own aspect choices, Auto first.
                **{f"aspects_{mode}": ["auto"] + [a for a in aspects(endpoints[mode]["fields"]) if a != "auto"]
                   for mode in endpoints
                   if mode not in ("text", "frames", "frames_last", "refs") and mode not in FOLLOWS_SOURCE + ("avatar",)},
                **{"aspects_" + mode: ["auto"] for mode in FOLLOWS_SOURCE + ("avatar",)},
                default_aspect=text.get("aspect_ratio", {}).get("default", aspects(text)[0]) if default_mode
                else "16:9" if "16:9" in aspects(text) else aspects(text)[0],
                resolutions=resolutions, default_resolution=_VIDEO_DEFAULT_RESOLUTIONS.get(
                    key, "720p" if "720p" in resolutions else (resolutions[0] if resolutions else None)),
                durations=durations, min_duration=durations[0], max_duration=durations[-1],
                default_duration=text.get("duration", {}).get("default", durations[0]) if default_mode
                else 5 if 5 in durations else durations[0], formats=[], seed="seed" in all_fields,
                negative="negative_prompt" in all_fields, sequential=False, options=controls,
                refs_hint="Use image slots in order. Additional endpoint inputs are shown below.",
                remote_price=True, needs_image="text" not in endpoints, nsfw=bool(spec.get("spicy")),  # the catalog keeps WaveSpeed's "-spicy" marker
                default_visible=bool(spec.get("default_visible")))


_video_catalog = json.loads((Path(__file__).with_name("video_catalog.json")).read_text())
MODELS.update({key: _catalog_video(key, spec) for key, spec in _video_catalog.items()})

# https://wavespeed.ai/models/wavespeed-ai/video-merger
VIDEO_MERGER = "wavespeed-ai/video-merger"
MERGER_QUOTE_CLIP = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
MODELS["video-merger"] = dict(
    label="Video Merger", kind="video", t2i=VIDEO_MERGER, edit=VIDEO_MERGER,
    modes=["edit"], max_refs=0, frames_max=0, refs_max=0, aspects=["auto"], aspects_edit=["auto"],
    aspects_frames=["auto"], aspects_refs=["auto"],
    default_aspect="auto", no_aspect=True, resolutions=[], default_resolution=None, formats=[], seed=False, negative=False,
    min_duration=1, max_duration=1, default_duration=1, sequential=False, prompt_optional=True,
    no_prompt=True, remote_price=True, media_clip_range=[2, 20],
    options=[
        dict(key="transition", label="Transition", type="select", choices=["fade", "none"], default="fade"),
        dict(key="transition_duration", label="Crossfade duration (seconds)", type="number",
             minimum=0.1, maximum=2, step=0.1, default=0.5),
        dict(key="audio_volume", label="Background music volume", type="number",
             minimum=0, maximum=1, step=0.1, default=0.3),
        dict(key="keep_original_audio", label="Keep original audio", type="bool", default=True),
    ],
)


def _merger_payload(m, p, refs):
    inputs = p.get("api_inputs") or {}
    options = p.get("options") or {}
    if not isinstance(inputs, dict):
        raise ProviderError("Additional API inputs must be a JSON object.")
    videos = inputs.get("videos")
    minimum, maximum = m["media_clip_range"]
    if refs or not isinstance(videos, list) or not minimum <= len(videos) <= maximum:
        raise ProviderError(f"Add {minimum} to {maximum} video clips in playing order.")
    payload = {"videos": [_media_url(url) for url in videos]}
    if audio := inputs.get("audio"):
        payload["audio"] = _media_url(audio)
    transition = options.get("transition", "fade")
    if transition not in ("fade", "none"):
        raise ProviderError("Choose a transition offered by Video Merger.")
    payload["transition"] = transition
    keep_audio = options.get("keep_original_audio", True)
    if type(keep_audio) is not bool:
        raise ProviderError("Keep original audio must be true or false.")
    payload["keep_original_audio"] = keep_audio
    for option in m["options"]:
        key = option["key"]
        if (key == "transition_duration" and transition == "fade") or (key == "audio_volume" and audio):
            try:
                value = float(options.get(key, option["default"]))
            except (ValueError, TypeError):
                raise ProviderError(f"{option['label']} must be a number.") from None
            if not option["minimum"] <= value <= option["maximum"]:
                raise ProviderError(f"{option['label']} must be from {option['minimum']} to {option['maximum']}.")
            payload[key] = value
    return VIDEO_MERGER, payload


def _media_url(value):
    try:
        url = urlsplit(value.strip())
        if url.scheme in ("http", "https") and url.hostname and not url.username and not url.password:
            return value.strip()
    except (AttributeError, ValueError):
        pass
    raise ProviderError("Video clips and background music need HTTP or HTTPS URLs.")


# Free price quotes on 2026-12-09, the same on all three Meshy 7.5 endpoints. 4k textures and PBR are the
# same $1.20 as 2k textures without PBR; 8k textures are $1.40. Leaving the mesh unremeshed is the same
# $1.20 as remeshing it and keeps the generated mesh (Meshy's own default for 7.5). Image enhancement is
# Meshy's default and the same $1.20. A low-poly companion is $1.60; high detail costs the same as low.
# Geometry stays standard: 2k and 4k are both $1.40.
_MESHY_V75_DEFAULTS = {
    'texture_resolution': '4k', 'enable_pbr': True, 'should_remesh': False,
    'image_enhancement': True, 'low_poly_detail': 'high',
}
_MESHY_V75_PRICE = 1.2


def _meshy_label(endpoint: str) -> str:
    if '/v7.5/' in endpoint:
        if endpoint.endswith('text-to-3d'):
            kind = 'Text to 3D'
        elif endpoint.endswith('multi-image-to-3d'):
            kind = 'Multi-Image to 3D'
        else:
            kind = 'Image to 3D'
        return 'Meshy 7.5 ' + kind
    if '/t2' in endpoint:
        return 'Meshy ' + ('T2.5' if '/t2.5/' in endpoint else 'T2') + (
            ' Text to 3D' if endpoint.endswith('text-to-3d') else ' Image to 3D')
    return 'Meshy N1 Retexture' if endpoint.endswith('retexture') else 'Meshy Relief'


def _meshy_models() -> dict:
    """Meshy endpoints from GET /models. T2.5 leads T2; v7.5 (read 2026-12-09) is opt-in.

    Maker reference rules: the first image is the front view for retexture and for Meshy 7.5
    multi-image (docs.meshy.ai multi-image-to-3d). The other endpoints take one source image.
    """
    catalog = json.loads(Path(__file__).with_name('meshy_catalog.json').read_text())
    result = {}
    for endpoint, entry in catalog.items():
        fields = dict(entry['api_schema']['api_schemas'][0]['request_schema']['properties'])
        texture_prompt = fields.get('texture_prompt')
        # Meshy refuses a texture description past 800 characters. WaveSpeed's schema states the
        # limit in the description and leaves maxLength out.
        if texture_prompt and 'maxLength' not in texture_prompt and '800 characters' in texture_prompt.get('description', ''):
            fields['texture_prompt'] = {**texture_prompt, 'maxLength': 800}
        text = endpoint.endswith('text-to-3d')
        retexture = endpoint.endswith('retexture')
        multi = endpoint.endswith('multi-image-to-3d')
        v75 = '/v7.5/' in endpoint
        key = endpoint.replace('/', '-')
        options = []
        handled = {'prompt', 'image', 'images', 'seed', 'negative_prompt', 'model'}
        if text or retexture:
            handled.add('texture_image')  # optional texture image uses the reference slot
        for name, prop in fields.items():
            if name in handled:
                continue
            default = _MESHY_V75_DEFAULTS[name] if v75 and name in _MESHY_V75_DEFAULTS else prop.get('default', '')
            if name == 'variant':
                default = 'high'
            if prop.get('enum'):
                choices = prop['enum']
                if default == '':
                    choices = ['', *choices]
                opt = dict(type='select', choices=choices)
            elif prop['type'] == 'boolean':
                opt = dict(type='bool')
            elif prop['type'] in ('number', 'integer'):
                opt = dict(type='number', step=1 if prop['type'] == 'integer' else 'any',
                           **{k: prop[k] for k in ('minimum', 'maximum') if k in prop})
            else:
                opt = dict(type='text')
            options.append(dict(key=name, label=name.replace('_', ' ').capitalize(), default=default,
                                help=prop.get('description', ''), **opt))
        result[key] = dict(label=_meshy_label(endpoint), kind='3d', t2i=endpoint, edit=endpoint,
            max_refs=4 if retexture or multi else 1, needs_image=not text, prompt_optional=not text,
            aspects=['auto'], default_aspect='auto', no_aspect=True,
            resolutions=[], default_resolution=None, formats=[], seed='seed' in fields,
            negative='negative_prompt' in fields, sequential=False, options=options,
            remote_price=True,
            default_visible=not v75 and ('/t2.5/' in endpoint or '/t2/' not in endpoint),
            mesh_schema=fields, mesh_required=entry['api_schema']['api_schemas'][0]['request_schema']['required'],
            edit_image_field='images' if retexture or multi else 'texture_image' if text else 'image',
            api_fields={'model': fields['model']} if retexture else {})
        if retexture or multi:
            result[key]['priority_refs'] = 1
        if multi:
            result[key]['min_refs'] = fields['images']['minItems']
        if v75:
            result[key]['base_price'] = _MESHY_V75_PRICE
            # WaveSpeed's text endpoint says to send one of these, not both.
            if text and 'not both' in fields.get('texture_image', {}).get('description', ''):
                result[key]['texture_exclusive'] = True
    return result


MODELS.update(_meshy_models())


# Tripo 2.5 and H3.5, Seed3D 3.0, Idol and Hunyuan 3D 3.6: GET /models entries checked in on 2026-12-01,
# the H3.5 trio on 2026-12-04 (tools/inspect_ws_3d.py re-reads them). Defaults follow verified free price
# quotes: the cheapest tier, and the next tier up when it costs the same — Hunyuan's 8k textures are free, and
# Tripo's v3.5 texturer costs the same as v2.5 while delight (on by default) only works with it. Tripo H3.5
# needs no override: its own schema defaults are already the cheapest tier ($0.48), and its "fast" texture
# quality costs the same as "standard" while being the lesser setting, so standard stays the default.
_WS_3D_LABELS = {
    'tripo3d/v2.5/image-to-3d': 'Tripo 2.5 Image to 3D',
    'tripo3d/v2.5/multiview-to-3d': 'Tripo 2.5 Multiview to 3D',
    'tripo3d/h3.5/image-to-3d': 'Tripo H3.5 Image to 3D',
    'tripo3d/h3.5/multiview-to-3d': 'Tripo H3.5 Multiview to 3D',
    'tripo3d/h3.5/text-to-3d': 'Tripo H3.5 Text to 3D',
    'bytedance/seed3d-3.0/image-to-3d': 'Seed3D 3.0 Image to 3D',
    'wavespeed-ai/idol/image-to-3d': 'Idol Image to 3D',
    'wavespeed-ai/hunyuan-3d-v3.6/text-to-3d': 'Hunyuan 3D 3.6 Text to 3D',
    'wavespeed-ai/hunyuan-3d-v3.6/image-to-3d': 'Hunyuan 3D 3.6 Image to 3D',
}
_WS_3D_DEFAULTS = {
    'tripo3d/v2.5/image-to-3d': {'texture_version': 'v3.5-20260815'},
    'tripo3d/v2.5/multiview-to-3d': {'texture_version': 'v3.5-20260815'},
    'bytedance/seed3d-3.0/image-to-3d': {'geometry_quality': 'low'},
    'wavespeed-ai/hunyuan-3d-v3.6/text-to-3d': {'texture_resolution': '8k', 'enable_pbr': True},
    'wavespeed-ai/hunyuan-3d-v3.6/image-to-3d': {'texture_resolution': '8k', 'enable_pbr': True},
}
_WS_3D_BASE_PRICE = {  # list price at the defaults above, from free quotes on 2026-12-01 (H3.5: 2026-12-04)
    'tripo3d/v2.5/image-to-3d': 0.324, 'tripo3d/v2.5/multiview-to-3d': 0.324,
    'tripo3d/h3.5/image-to-3d': 0.48, 'tripo3d/h3.5/multiview-to-3d': 0.48, 'tripo3d/h3.5/text-to-3d': 0.48,
    'bytedance/seed3d-3.0/image-to-3d': 0.70,   # low geometry; the catalog's 0.80 is its medium default
    'wavespeed-ai/idol/image-to-3d': 0.05,
    'wavespeed-ai/hunyuan-3d-v3.6/text-to-3d': 3.00,
    'wavespeed-ai/hunyuan-3d-v3.6/image-to-3d': 2.10,
}


def _ws_3d_models() -> dict:
    """Nine more 3D endpoints from the same catalog shape as Meshy's.

    Named views (Seed3D, Hunyuan image-to-3d) map one reference slot to one API field, in the schema's
    x-order-properties order; Tripo multiview (v2.5 and H3.5) takes one positional array, front first,
    2 to 4 views.
    """
    catalog = json.loads(Path(__file__).with_name('wavespeed_3d_catalog.json').read_text())
    result = {}
    for endpoint, entry in catalog.items():
        schema = entry['api_schema']['api_schemas'][0]['request_schema']
        fields = schema['properties']
        key = endpoint.replace('/', '-')
        text = endpoint.endswith('text-to-3d')
        order = schema.get('x-order-properties') or list(fields)
        uploads = [n for n in order if fields[n].get('x-ui-component') in ('uploader', 'uploaders')]
        options = []
        handled = {'prompt', 'seed', 'negative_prompt', 'model', *uploads}
        for name, prop in fields.items():
            if name in handled:
                continue
            default = _WS_3D_DEFAULTS.get(endpoint, {}).get(name, prop.get('default', ''))
            if prop.get('enum'):
                choices = prop['enum']
                if default == '':
                    choices = ['', *choices]
                opt = dict(type='select', choices=choices)
            elif prop['type'] == 'boolean':
                opt = dict(type='bool')
            elif prop['type'] in ('number', 'integer'):
                opt = dict(type='number', step=1 if prop['type'] == 'integer' else 'any',
                           **{k: prop[k] for k in ('minimum', 'maximum') if k in prop})
            else:
                opt = dict(type='text')
            options.append(dict(key=name, label=name.replace('_', ' ').capitalize(), default=default,
                                help=prop.get('description', ''), **opt))
        m = dict(label=_WS_3D_LABELS[endpoint], kind='3d', t2i=endpoint, edit=endpoint,
            needs_image=not text, prompt_optional=not text,
            aspects=['auto'], default_aspect='auto', no_aspect=True,
            resolutions=[], default_resolution=None, formats=[], seed='seed' in fields,
            negative='negative_prompt' in fields, sequential=False, options=options,
            remote_price=True, default_visible=False, base_price=_WS_3D_BASE_PRICE[endpoint],
            mesh_schema=fields, mesh_required=schema['required'], api_fields={})
        if 'images' in uploads:   # Tripo multiview: one positional array, front, left, back, right
            prop = fields['images']
            m.update(max_refs=prop['maxItems'], min_refs=prop['minItems'], edit_image_field='images',
                     ordered_views=True, slot_views=['front', 'left', 'back', 'right'], priority_refs=1)
        elif len(uploads) > 1:    # one named field per view; slot 1 is the front
            m.update(max_refs=len(uploads), view_fields=uploads, edit_image_field=uploads[0],
                     slot_views=[n[:-6] if n.endswith('_image') else 'front' for n in uploads], priority_refs=1)
        else:
            m.update(max_refs=len(uploads), edit_image_field=uploads[0] if uploads else None)
        result[key] = m
    return result


MODELS.update(_ws_3d_models())


def pixel_size(aspect: str, tier: str, max_side: int | None = None) -> str:
    """Convert an aspect and area tier to the 'width*height' API field."""
    side = {"1k": 1024, "2k": 2048, "4k": 4096}.get(tier, 2048)
    w, h = (int(x) for x in aspect.split(":"))
    r = math.sqrt(w / h)
    width, height = side * r, side / r
    if max_side and max(width, height) > max_side:
        scale = max_side / max(width, height)
        width, height = width * scale, height * scale
    rnd = lambda v: max(64, int(round(v / 8) * 8))
    return f"{rnd(width)}*{rnd(height)}"


def is_video(m: dict) -> bool:
    return m.get("kind") == "video"


def ref_mode(p: dict, models: dict) -> str:
    """How reference images are used on a video model; References is the default wherever the model has it."""
    m = models.get(p.get("model"), {})
    modes = m.get("modes", ["refs", "frames"])
    default = m.get("default_mode") or ("refs" if "refs" in modes else modes[0])
    want = p.get("ref_mode") or default
    return want if want in modes else modes[0]


def video_aspects(m: dict, p: dict, n_refs: int, models: dict) -> list[str]:
    mode = ref_mode(p, models)
    if m.get("explicit_modes") or mode == "text":
        return m.get("aspects_" + mode, m["aspects"])
    if mode in SOURCE_MODES and m.get("aspects_" + mode):
        return m["aspects_" + mode]   # follows the source video (or the avatar image)
    return m["aspects"] if not n_refs else m["aspects_" + mode]


def clamp_duration(m: dict, d) -> int:
    try:
        d = math.ceil(float(d))
    except (TypeError, ValueError):
        d = m["default_duration"]
    if m.get("durations"):
        return min(m["durations"], key=lambda allowed: (abs(allowed - d), allowed))
    return max(m["min_duration"], min(m["max_duration"], d))


def build_video_payload(m: dict, p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    if m.get("catalog_endpoints"):
        return build_catalog_video_payload(m, p, refs, job_index, models)
    payload: dict = {"duration": clamp_duration(m, p.get("duration")), "resolution": p.get("resolution") or m["default_resolution"]}
    if p.get("prompt", "").strip():
        payload["prompt"] = p["prompt"].strip()
    a = p.get("aspect")
    if a and a != "auto" and a in video_aspects(m, p, len(refs), models):
        payload["aspect_ratio"] = a
    if m.get("seed"):
        s = p.get("seed")
        payload["seed"] = (int(s) + job_index) if s not in (None, "", -1, "-1") else -1
    for opt in m["options"]:
        if opt["key"] in p.get("options", {}):
            payload[opt["key"]] = p["options"][opt["key"]]
    if not refs:
        if not m.get("t2v"):
            raise ProviderError(f"{m['label']} needs a first-frame image.")
        return m["t2v"], payload
    if ref_mode(p, models) == "refs" and m.get("r2v"):
        payload[m["refs_field"]] = refs[: m["refs_max"]]
        return m["r2v"], payload
    frames = refs[: m["frames_max"]]   # in slot order: first, [middle keyframes…], last
    payload["image"] = frames[0]
    if len(frames) > 1:
        payload["last_image"] = frames[-1]
    if len(frames) > 2:
        payload["keyframes"] = frames[1:-1]
    return m["i2v"], payload


def build_catalog_video_payload(m: dict, p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    endpoints = m["catalog_endpoints"]
    chosen = ref_mode(p, models)
    if m.get("default_mode") or (chosen in SOURCE_MODES and chosen in endpoints):
        mode = chosen
    else:
        mode = "text" if not refs else (chosen if chosen in endpoints else "frames")
    if mode == "text" and mode not in endpoints:
        raise ProviderError(f"{m['label']} needs an image.")
    max_refs = mode_image_limit(m, mode)
    if len(refs) > max_refs:
        raise ProviderError(f"{m['label']} takes no images in {MODE_NAMES[mode]} mode." if not max_refs else
                            f"{m['label']} accepts at most {max_refs} images in {MODE_NAMES[mode]} mode.")
    if mode == "frames" and len(refs) > 1 and "frames_last" in endpoints:
        mode = "frames_last"
    endpoint = endpoints[mode]
    fields = endpoint["fields"]
    payload = {}
    if "prompt" in fields and p.get("prompt", "").strip():
        payload["prompt"] = p["prompt"].strip()
    if "duration" in fields and mode not in ("edit", "motion", "avatar"):   # these keep the source length unless api_inputs sets duration
        payload["duration"] = clamp_duration(m, p.get("duration"))
        allowed = fields["duration"].get("enum")
        if allowed and payload["duration"] not in allowed:
            payload["duration"] = min(allowed, key=lambda x: (abs(x - payload["duration"]), x))
    if "resolution" in fields and m["resolutions"]:
        resolution = p.get("resolution") or m["default_resolution"]
        allowed = fields["resolution"].get("enum") or []
        if allowed and resolution not in allowed and resolution == m["default_resolution"]:
            resolution = allowed[0]
        payload["resolution"] = resolution
    if "aspect_ratio" in fields:
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect != "auto":
            payload["aspect_ratio"] = aspect
    if "size" in fields:
        aspect = p.get("aspect") or "16:9"
        resolution = p.get("resolution") or m["default_resolution"]
        dimensions = {"480p": (832, 480), "720p": (1280, 720), "1080p": (1920, 1080)}
        w, h = dimensions[resolution]
        payload["size"] = f"{h}*{w}" if aspect == "9:16" else f"{w}*{h}"
    if "negative_prompt" in fields and p.get("negative", "").strip():
        payload["negative_prompt"] = p["negative"].strip()
    if "seed" in fields:
        seed = p.get("seed")
        if seed not in (None, "", -1, "-1"):
            payload["seed"] = int(seed) + job_index
        elif fields["seed"].get("minimum", -1) <= -1:
            payload["seed"] = -1
    for option in m["options"]:
        name = option["key"]
        if name in fields and name in p.get("options", {}):
            payload[name] = p["options"][name]
    if refs:
        plan = slot_plan(fields)
        if plan["kind"] == "list":
            url_key = (fields.get(plan["field"]) or {}).get("object_url")
            # PixVerse V7 reference images are objects ({image, ref_name}), not URL strings. type stays at the
            # API default (subject): the schema marks it optional and the docs do not require another value.
            payload[plan["field"]] = ([{url_key: url, "ref_name": f"image{i + 1}"} for i, url in enumerate(refs)]
                                      if url_key else refs)
        elif plan["kind"] == "last":
            payload["last_image"] = refs[0]
        elif plan["kind"] == "frames":
            payload["image"] = refs[0]   # in slot order: first, [middle keyframes…], last
            if len(refs) > 1 and "last_image" in fields:
                payload["last_image"] = refs[-1]
            if len(refs) > 2:
                payload["keyframes"] = refs[1:-1]
    extras = p.get("api_inputs") or {}
    if not isinstance(extras, dict):
        raise ProviderError("Additional API inputs must be a JSON object.")
    for name, value in extras.items():
        if name not in fields:
            raise ProviderError(f"{m['label']} {mode} does not accept {name}.")
        payload[name] = value
    if m.get("explicit_modes") and mode == "refs" and not any(payload.get(name) for name in ("images", "videos", "audios")):
        raise ProviderError("Add a reference image, video or audio clip.")
    for name, value in payload.items():
        prop = fields[name]
        if prop.get("enum") and value not in prop["enum"]:
            raise ProviderError(f"{name} must be one of {prop['enum']}.")
        if prop.get("type") == "array" and (not isinstance(value, list) or len(value) > prop.get("maxItems", 10**9)):
            raise ProviderError(f"{name} needs a list of at most {prop.get('maxItems', 'the supported number of')} items.")
        if prop.get("minItems") and len(value) < prop["minItems"]:
            raise ProviderError(f"{name} needs at least {prop['minItems']} items.")
        if prop.get("items_type") == "string" and isinstance(value, list) and any(not isinstance(item, str) or not item.strip() for item in value):
            raise ProviderError(f"{name} needs a list of nonempty strings.")
        if prop.get("object_url") and isinstance(value, list):
            url_key = prop["object_url"]
            if any(not isinstance(item, dict) or not isinstance(item.get(url_key), str) or not item[url_key].strip() for item in value):
                raise ProviderError(f"{name} needs a list of objects with a nonempty {url_key}.")
        if "maxLength" in prop and (not isinstance(value, str) or len(value) > prop["maxLength"]):
            raise ProviderError(f"{name} must be text up to {prop['maxLength']} characters.")
        if "item_max_length" in prop and any(not isinstance(item, str) or len(item) > prop["item_max_length"] for item in value):
            raise ProviderError(f"Each {name} item must be text up to {prop['item_max_length']} characters.")
        if prop.get("type") in ("integer", "number") and not isinstance(value, (int, float)):
            raise ProviderError(f"{name} must be a number.")
        if isinstance(value, (int, float)) and (value < prop.get("minimum", value) or value > prop.get("maximum", value)):
            raise ProviderError(f"{name} is outside the supported range.")
    missing = set(endpoint["required"]) - set(payload)
    if "video" in missing:
        raise ProviderError(f"{m['label']} needs a source video: drop a result video on the video field or paste a video URL.")
    if "audio" in missing:
        raise ProviderError(f"{m['label']} needs an audio track: paste an audio URL in the audio field.")
    if "image" in missing:
        raise ProviderError(f"{m['label']} needs an image in slot 1 for {MODE_NAMES[mode]} mode.")
    if missing:
        raise ProviderError(f"{m['label']} needs {', '.join(sorted(missing))} for {mode}.")
    return endpoint["id"], payload


REF_FIELDS = ("images", "image", "last_image", "keyframes", "reference_images", "mask_url", "videos", "audio",
              "audios", "presenter_image", "presenter_audio", "guest_image", "guest_audio", "background_music")
MODE_NAMES = {"text": "text-to-video", "frames": "frames", "frames_last": "frames", "refs": "references",
              "ref_edit": "reference edit", "edit": "video edit", "extend": "video extend",
              "motion": "motion control", "avatar": "talking avatar", "draft": "draft"}


def build_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    """The endpoint and JSON body for one generation. Image and video bodies state the content filter choice:
    off unless the caller turns it on. 3D and music endpoints do not accept it."""
    path, payload = _model_payload(p, refs, job_index, models)
    if models[p['model']].get('kind') not in ('3d', 'audio'):
        payload[CONTENT_FILTER["key"]] = bool((p.get("options") or {}).get(CONTENT_FILTER["key"], CONTENT_FILTER["default"]))
    return path, payload


def build_audio_payload(m: dict, p: dict, refs: list[str], job_index: int) -> tuple[str, dict]:
    """A music model: prompt, requested duration, lyrics only when the box has text, and a seed only when one is
    set. An empty lyrics box is an instrumental, so the field is left out. An unset seed is left out too: the
    API rejects -1. Leftover image slots are not part of the request."""
    del refs
    prompt = (p.get("prompt") or "").strip()
    if not prompt:
        raise ProviderError("Prompt is required.")
    payload: dict = {"prompt": prompt, "duration": clamp_duration(m, p.get("duration"))}
    lyrics = str((p.get("options") or {}).get("lyrics") or "").strip()
    if lyrics:
        payload["lyrics"] = lyrics
    seed = p.get("seed")
    if m.get("seed") and seed not in (None, "", -1, "-1"):
        payload["seed"] = int(seed) + job_index
    return m["t2i"], payload


def _model_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    m = models[p["model"]]
    if m.get("media_clip_range"):
        return _merger_payload(m, p, refs)
    if m.get('kind') == '3d':
        return build_mesh_payload(m, p, refs, job_index)
    if is_video(m):
        return build_video_payload(m, p, refs, job_index, models)
    if m.get("kind") == "audio":
        return build_audio_payload(m, p, refs, job_index)
    prompt = (p.get("prompt") or "").strip()
    payload: dict = {}
    if m.get("sequential"):
        n = int(p.get("count", 1))
        if n > 1 and not re.search(rf"\b{n}\b", prompt):
            prompt += f"\n\nGenerate {n} images."  # the model reads the count from the prompt too
        payload["max_images"] = n
        payload["size"] = pixel_size(p["aspect"], p["resolution"])
    elif m.get("size_map"):
        payload["size"] = m["size_map"].get(p.get("aspect"), m["size_map"][m["default_aspect"]])
    elif m.get("size_max"):
        limit = m.get("edit_size_max") if refs and m.get("edit_size_max") else m["size_max"]
        payload["size"] = pixel_size(p.get("aspect") or m["default_aspect"],
                                     p.get("resolution") or m["default_resolution"], limit)
    else:
        if p.get("aspect") and p["aspect"] != "auto":
            payload["aspect_ratio"] = p["aspect"]
        if p.get("resolution") and m["resolutions"]:
            payload["resolution"] = p["resolution"]
    if m["formats"] and p.get("format"):
        payload["output_format"] = p["format"]
    if p.get("options", {}).get("background") == "transparent" and payload.get("output_format") not in (None, "png"):
        raise ProviderError("Transparent background requires PNG output.")
    if not m.get("no_prompt") and (prompt or not m.get("prompt_optional")):
        payload["prompt"] = prompt
    if m.get("negative") and p.get("negative", "").strip():
        payload["negative_prompt"] = p["negative"].strip()
    if m.get("seed"):
        s = p.get("seed")
        payload["seed"] = (int(s) + job_index) if s not in (None, "", -1, "-1") else -1
    for opt in m["options"]:
        value = p.get("options", {}).get(opt["key"], opt["default"])
        if (opt["key"] == "variant" or opt["key"] not in p.get("options", {})
                and not opt.get("send_default")
                or (refs and opt["key"] in m.get("t2i_only_options", ()))
                or (not refs and opt["key"] in m.get("edit_only_options", ()))):
            continue
        if opt["type"] == "text":
            value = str(value or "").strip()
            if not value:
                continue   # optional input left empty
        elif opt["type"] == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{opt['label']} must be a number.") from None
            if not opt.get("minimum", value) <= value <= opt.get("maximum", value):
                raise ProviderError(f"{opt['label']} must be from {opt['minimum']} to {opt['maximum']}.")
            if opt.get("step") == 1:
                if not value.is_integer():
                    raise ProviderError(f"{opt['label']} must be a whole number.")
                value = int(value)   # integer fields
        elif opt["type"] == "select" and opt["choices"] and isinstance(opt["choices"][0], int):
            value = int(value)
        payload[opt["key"]] = value
    if m.get("prompt_required"):
        if not prompt.strip():
            raise ProviderError("Prompt is required.")
        if len(refs) > m["max_refs"]:
            raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    if m.get("needs_image") and not refs:
        raise ProviderError(f"{m['label']} needs an image in reference slot 1.")
    if p["model"] == "ideogram46":
        quality = payload.get("quality", "medium")
        if quality not in IDEOGRAM_QUALITY:
            raise ProviderError("Choose a quality offered by Ideogram 4.6.")
        if quality == "very_low" and payload.get("resolution") == "4k":
            raise ProviderError("Very low quality supports up to 2K.")
        if payload.get("mask_url") and len(refs) > 4:
            raise ProviderError("With a mask, Ideogram 4.6 accepts up to three supporting images.")
        if payload.get("mask_url") or payload.get("edit_precision") == "high":
            payload.pop("aspect_ratio", None)
    if refs:
        field = m.get("edit_image_field") or "images"
        single = field in ("image", "sref")
        payload[field] = refs[0] if single else refs
        if single and m.get("edit_extra_field") and len(refs) > 1:
            payload[m["edit_extra_field"]] = refs[1:]
        for name in m.get("edit_omit", ()):
            payload.pop(name, None)
    if m.get("variants"):
        choice = p.get("options", {}).get("variant") or next(o["default"] for o in m["options"] if o["key"] == "variant")
        if choice not in m["variants"]:
            raise ProviderError(f"Unknown {m['label']} variant: {choice}.")
        return m["variants"][choice][bool(refs)], payload
    return (m["edit"] if refs else m["t2i"]), payload


def build_mesh_payload(m: dict, p: dict, refs: list[str], job_index: int) -> tuple[str, dict]:
    """Only send fields in the verified 3D schema, before any paid submission."""
    fields = m['mesh_schema']
    if len(refs) > m['max_refs']:
        raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    if len(refs) < m.get('min_refs', 0):
        raise ProviderError(f"{m['label']} needs at least {m['min_refs']} reference images.")
    payload = {}
    for opt in m['options']:
        value = (p.get('options') or {}).get(opt['key'], opt['default'])
        if value not in ('', None):
            payload[opt['key']] = value
    if 'prompt' in fields:
        payload['prompt'] = (p.get('prompt') or '').strip()
    if 'negative_prompt' in fields and p.get('negative'):
        payload['negative_prompt'] = p['negative']
    if 'seed' in fields and p.get('seed') not in ('', None, -1, '-1'):
        payload['seed'] = int(p['seed']) + job_index
    if refs:
        # Named views keep their own slot: params["refs"] carries the slot each URL came from, so a gap
        # (front + top only, say) never shifts a view into another view's field. Quotes and other callers
        # without slot info fill the views in order from the front.
        slots = [r.get('slot') for r in (p.get('refs') or [])]
        named = m.get('view_fields')
        if named and len(slots) == len(refs) and all(isinstance(s, int) and 0 <= s < len(named) for s in slots):
            for s, url in zip(slots, refs):
                payload[named[s]] = url
        elif named:
            for field, url in zip(named, refs):
                payload[field] = url
        else:
            field = m['edit_image_field']
            payload[field] = refs if field == 'images' else refs[0]
        if m.get('ordered_views'):
            order = slots if len(slots) == len(refs) and all(isinstance(s, int) for s in slots) else list(range(len(refs)))
            if order != list(range(len(refs))):
                raise ProviderError(f"{m['label']} takes its views in slot order, without gaps.")
    extras = p.get('api_inputs') or {}
    if set(extras) - set(m['api_fields']):
        raise ProviderError('Unsupported additional 3D model input.')
    payload.update(extras)
    for name in m['mesh_required']:
        if not payload.get(name):
            raise ProviderError(f"{m['label']} needs {name}.")
    if m['needs_image'] and not refs:
        raise ProviderError(f"{m['label']} needs a source image in reference slot 1.")
    for name, value in list(payload.items()):
        prop = fields[name]
        if prop['type'] in ('integer', 'number'):
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f'{name} must be a number.') from None
            if not math.isfinite(number) or number < prop.get('minimum', number) or number > prop.get('maximum', number):
                raise ProviderError(f'{name} is outside the supported range.')
            if prop['type'] == 'integer' and not number.is_integer():
                raise ProviderError(f'{name} must be a whole number.')
            payload[name] = int(number) if prop['type'] == 'integer' else number
        elif prop['type'] == 'boolean' and type(value) is not bool:
            raise ProviderError(f'{name} must be true or false.')
        elif prop['type'] == 'string' and (not isinstance(value, str) or len(value) > prop.get('maxLength', len(value))):
            raise ProviderError(f'{name} is invalid or too long.')
        if prop.get('enum') and value not in prop['enum']:
            raise ProviderError(f"{name} must be one of {prop['enum']}.")
    if payload.get('remove_base') and 'base_thickness_mm' in payload:
        raise ProviderError('Leave base thickness empty when removing the base.')
    if m.get('texture_exclusive') and payload.get('texture_image') and payload.get('texture_prompt'):
        raise ProviderError(f"{m['label']} takes a texture image or a texture prompt, not both.")
    # Meshy returns 400 for low_poly_detail unless add_low_poly is true (docs.meshy.ai, multi-image-to-3d).
    if 'low_poly_detail' in payload and not payload.get('add_low_poly'):
        payload.pop('low_poly_detail')
    return m['t2i'], payload


def upload_bytes(http, base: str, blob: bytes, name: str, mime: str, key: str) -> str:
    boundary = f"wc{uuid.uuid4().hex}"
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n").encode()
    status, resp = http("POST", f"{base}/media/upload/binary", key=key,
                        raw=head + blob + f"\r\n--{boundary}--\r\n".encode(),
                        ctype=f"multipart/form-data; boundary={boundary}", timeout=180)
    if status != 200:
        raise ProviderError(f"Reference upload refused (HTTP {status}): {resp[:300].decode(errors='replace')}")
    d = json.loads(resp).get("data") or {}
    url = d.get("download_url") or d.get("url")
    if not url:
        raise ProviderError("Reference upload returned no URL.")
    return url


def upload_media_stream(http, base, stream, size, name, mime, key):
    """WaveSpeed direct upload, https://wavespeed.ai/docs/upload-files-api."""
    body = {"filename": name, "size": size}
    if mime:
        body["content_type"] = mime
    status, raw = http("POST", f"{base}/media/uploads", key=key, body=body, timeout=30)
    if status != 200:
        raise ProviderError(f"WaveSpeed refused the media upload (HTTP {status}): {raw[:300].decode(errors='replace')}")
    try:
        data = json.loads(raw)["data"]
        ticket = data["upload"]
        url = _media_url(ticket["url"])
        download = _media_url(data["download_url"])
        if ticket["method"] != "PUT" or urlsplit(url).scheme != "https":
            raise ValueError
        headers = {name.title(): value for name, value in ticket["headers"].items()}
    except (KeyError, AttributeError, TypeError, ValueError, ProviderError):
        raise ProviderError("WaveSpeed returned an invalid media upload ticket.") from None
    headers["Content-Length"] = str(size)
    chunks = iter(lambda: stream.read(1 << 20), b"")
    try:
        status, _ = http("PUT", url, headers=headers, raw=chunks, ctype=headers.get("Content-Type"), timeout=900)
    except (OSError, ProviderError, ValueError):
        # Network errors from the HTTP transport can include the signed upload URL.
        raise ProviderError("The media upload to WaveSpeed storage failed.") from None
    if not 200 <= status < 300:
        raise ProviderError(f"WaveSpeed storage refused the media upload (HTTP {status}).")
    return download


def submit(http, base: str, path: str, payload: dict, key: str) -> str:
    status, resp = http("POST", f"{base}/{path}", key=key, body=payload, timeout=90)
    text = resp.decode(errors="replace")
    if status in (401, 403):
        raise ProviderError(f"WaveSpeed rejected the API key (HTTP {status}).")
    if status != 200:
        raise ProviderError(f"Submit failed (HTTP {status}): {text[:400]}", rejected=status in (400, 422))
    rid = (json.loads(text).get("data") or {}).get("id")
    if not rid:
        raise ProviderError(f"Submit returned no request id: {text[:300]}")
    return rid


def quote_price(http, base: str, path: str, payload: dict, key: str) -> tuple[float, float]:
    """Get a price quote for model inputs without submitting a generation."""
    status, resp = http("POST", f"{base}/model/price", key=key,
                        body={"model_id": path, "inputs": payload}, timeout=30)
    data = json.loads(resp)
    if status != 200 or data.get("code") != 200:
        raise ProviderError(f"Price check failed: {data.get('message') or f'HTTP {status}'}")
    quote = data.get("data") or {}
    try:
        original, discounted = float(quote["price"]), float(quote["discounted_price"])
    except (KeyError, TypeError, ValueError):
        raise ProviderError("Price check returned no usable price.") from None
    if not all(math.isfinite(x) and x >= 0 for x in (original, discounted)):
        raise ProviderError("Price check returned no usable price.")
    return original, discounted


def account_balance(http, base: str, key: str) -> float:
    """Read the account's USD balance without submitting a generation."""
    status, resp = http("GET", f"{base}/balance", key=key, timeout=15)
    try:
        data = json.loads(resp)
    except ValueError:
        raise ProviderError("Balance check returned an invalid response.") from None
    if not isinstance(data, dict):
        raise ProviderError("Balance check returned an invalid response.")
    if status != 200 or data.get("code") != 200:
        raise ProviderError(f"Balance check failed: {data.get('message') or f'HTTP {status}'}")
    account = data.get("data")
    balance = account.get("balance") if isinstance(account, dict) else None
    if type(balance) not in (int, float) or not math.isfinite(balance):
        raise ProviderError("Balance check returned no usable amount.")
    return float(balance)


def poll(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    status, body = http("GET", f"{base}/predictions/{rid}/result", key=key, timeout=30)
    if status != 200:
        raise ProviderError(f"Poll failed (HTTP {status}): {body[:200].decode(errors='replace')}")
    d = json.loads(body).get("data") or {}
    state = (d.get("status") or "").lower()
    if state in ('failed', 'cancelled', 'timeout', 'deleted'):
        raise ProviderError(f"Failed on WaveSpeed: {d.get('error') or 'no reason given'}", rejected=True)
    return state, list(d.get("outputs") or [])


def page_resolutions(html: str) -> list[str]:
    """The `resolution` choices listed in a model page's embedded schema ([] if none found)."""
    m = re.search(r'resolution\\?"\s*:\s*\{[^{}]*?enum\\?"\s*:\s*\[([^\]]*)\]', html)
    return re.findall(r'[0-9.]+k', m.group(1).replace("\\", "")) if m else []


def check_upcoming(http, site: str) -> dict:
    notes, unknown = [], []

    def fetch(slug: str):
        try:
            status, body = http("GET", f"{site}/{slug}", timeout=20)
        except ProviderError:
            return None, ""
        return status, body.decode(errors="replace")

    found = False
    for slug in WATCH_SEQUENTIAL:
        status, _ = fetch(slug)
        if status == 200:
            notes.append(f"Seedream 5.0 Pro Sequential now appears to be on WaveSpeed ({site}/{slug}).")
            found = True
            break
        if status != 404:
            unknown.append(f"sequential ({slug}: HTTP {status})")
    four_k = None
    for slug in WATCH_4K:
        status, html = fetch(slug)
        if status == 200:
            res = page_resolutions(html)
            if "4k" in res:
                four_k = slug
                break
            if not res:
                unknown.append(f"4k ({slug}: no resolution list found on the page)")
        else:
            unknown.append(f"4k ({slug}: HTTP {status})")
    if four_k:
        notes.append(f"Seedream 5.0 Pro now lists 4k resolution on WaveSpeed ({site}/{four_k}).")
    if notes:
        notes.append("Ask your agent to add the new option(s) to mondocraft.")
    return {"done": True, "notes": notes, "unknown": unknown}


# Models another provider also serves: the same family name across catalogs lets the app compare their prices.
# base_price: WaveSpeed's list price at default settings (text-to-image), from GET /api/v3/models on 2026-11-06.
MODELS["flux3-klein"].update(family="flux-3-klein", base_price=0.01)   # Distilled
MODELS["flux2-klein"].update(family="flux-2-klein", base_price=0.01)   # 9B
MODELS["seedream5-pro"].update(family="seedream-5-pro", base_price=0.045)   # 1.5k, its default tier
MODELS["wavespeed-ai-hunyuan-3d-v3.6-image-to-3d"].update(family="hunyuan-3d-3.6-image-to-3d")
# Seedance 2.6 at its defaults (720p, 5 s): $0.38 a second, a $1.90 list quote from WaveSpeed's price API on 2026-12-18.
MODELS["seedance26"].update(family="seedance-2.6", base_price=1.90)

# ACE Music v1 Flash (ACE-Step, released 2026-12-11). Schema from the WaveSpeed llms.txt for
# wavespeed-ai/ace-music-v1-flash: prompt required, lyrics optional (empty is an instrumental), duration 10–600
# seconds default 120, seed optional. Billed on the requested duration, rounded up to whole minutes, minimum one
# minute, $0.05 a minute (120 s is $0.10). The live quote is the price; this note is the list rate. Output URLs
# do not document a suffix, so a download keeps the URL's own suffix. Not a video: it stays out of the video catalog.
MODELS["ace-music-flash"] = dict(
    label="ACE Music v1 Flash", kind="audio",
    t2i="wavespeed-ai/ace-music-v1-flash", edit="wavespeed-ai/ace-music-v1-flash",
    no_aspect=True, aspects=["auto"], default_aspect="auto",
    resolutions=[], default_resolution=None, formats=[], default_format=None,
    max_refs=0, frames_max=0, refs_max=0, seed=True, negative=False, sequential=False,
    count_per_request=1, needs_image=False, nsfw=False, no_prompt=False,
    min_duration=10, max_duration=600, default_duration=120,
    remote_price=True, default_visible=False,
    options=[dict(key="lyrics", label="Lyrics", type="textarea", default="",
                  help_key="Section tags such as [Verse] and [Chorus] on their own lines. Leave empty for an instrumental.")],
)

# Public release date of each model (the maker's launch or general availability; a variant WaveSpeed serves,
# such as Spicy, Ultra or Multi, carries its base model's date). Shown when hovering a model in Options.
# Researched 2026-11-06 from the makers' announcements and launch coverage. A model whose launch day could not
# be confirmed has no date (P-H3 Image, Seedance 2.5 Turbo, Seedance 2.0 Turbo, Kling 4.0 Flash, WAN 3.0 Prime,
# Seed3D 3.0, and HappyWan, HappyWan Prime and their Spicy variants: on 2026-12-07 launch coverage disagreed between Dec 5, 7 and 8 and
# no Alibaba announcement or Model Studio page could be found).
RELEASED = {
    # Sand AI's launch, MiniMax H3 Image Highspeed's first public API availability,
    # and WaveSpeed's public Copycat model records (created_at, release_stage=release).
    "magi-2": "2026-11-24", "minimax-h3-image-highspeed": "2026-11-10",
    "copycat-ranking": "2026-11-23", "copycat-podcast": "2026-11-23",
    "copycat-interview": "2026-11-23", "copycat-talking": "2026-11-23",
    # https://ideogram.ai/models/4.6/ and https://microsoft.ai/news/introducing-mai-image-2-7/
    "ideogram46": "2026-11-19", "mai-image27": "2026-11-17", "mai-image27-flash": "2026-11-17",
    # Public model records (created_at, release_stage=release) on the WaveSpeed model pages.
    "bria-rmbg3": "2026-11-16", "video-merger": "2026-11-20",
    # https://kling.ai/blog/kling-image-4-stunningly-realistic-sharp-precise
    "kling-image4-edit": "2026-11-18", "kling-image4-set": "2026-11-18",
    # Maker sources checked 2026-11-10:
    # https://docs.meshy.ai/en/api/changelog (T2: Jul 13; T2.5: Oct 15)
    # https://www.meshy.ai/blog/meshy-n1-texture (available to all users Oct 30)
    # https://seed.bytedance.com/en/blog_list/visual (Seedream 5.5: Nov 9)
    # Relief: Nov 5 is its API debut; the Oct 28 tutorial predates it but does not
    # establish the model's launch day. Leave undated until that day is confirmed.
    "meshy-t2-text-to-3d": "2026-07-13", "meshy-t2-image-to-3d": "2026-07-13",
    "meshy-t2.5-text-to-3d": "2026-10-15", "meshy-t2.5-image-to-3d": "2026-10-15",
    "meshy-n1-retexture": "2026-10-30",
    # Meshy 7.5, API changelog 4 December 2026 (https://docs.meshy.ai/api/changelog): added to
    # Image to 3D, Multi-Image to 3D and Text to 3D. All three WaveSpeed endpoints are that release.
    "meshy-v7.5-text-to-3d": "2026-12-04", "meshy-v7.5-image-to-3d": "2026-12-04",
    "meshy-v7.5-multi-image-to-3d": "2026-12-04",
    # Tripo v2.5's launch: VAST's open-source month post (www.tripo3d.ai/blog/vast-open-source-month);
    # the maker's own texture_version tag v2.5-20250123 carries the same day.
    "tripo3d-v2.5-image-to-3d": "2025-01-23", "tripo3d-v2.5-multiview-to-3d": "2025-01-23",
    # Tripo H3.5 Preview: VAST's announcement, "Tripo H3.5 Preview: A New Standard for True Fidelity and
    # 3D Printability", Tripo Team, Nov 25, 2026 (https://www.tripo3d.ai/blog/tripo-h3-5). The three
    # WaveSpeed endpoints are that release, so all three carry its day.
    "tripo3d-h3.5-image-to-3d": "2026-11-25", "tripo3d-h3.5-multiview-to-3d": "2026-11-25",
    "tripo3d-h3.5-text-to-3d": "2026-11-25",
    # WaveSpeed's public Idol model record (created_at).
    "wavespeed-ai-idol-image-to-3d": "2026-11-16",
    # Tencent's Hunyuan 3D 3.6 launch, 2026-11-27:
    # https://www.tencent.com/tencent-launches-hy3d-3-6-to-advance-professional-3d-asset-generation/
    "wavespeed-ai-hunyuan-3d-v3.6-text-to-3d": "2026-11-27", "wavespeed-ai-hunyuan-3d-v3.6-image-to-3d": "2026-11-27",
    # Seed3D 3.0: no maker announcement found; leave undated until its launch day is confirmed (TODO.md).
    "gpt2": "2026-04-21", "gpt26": "2026-11-04", "grok-image2": "2026-08-07",
    "midjourney81": "2026-04-30", "ideogram45": "2026-09-30", "krea3": "2026-10-15", "minimax-h3-2k": "2026-07-31", "gpt25": "2026-09-08", "gpt15": "2025-12-16",
    "seedream5-pro": "2026-07-08", "seedream5-flash": "2026-09-15", "seedream5-lite": "2026-02-13",
    "seedream55": "2026-11-09", "seedream55-layers": "2026-11-09",
    "seedream45": "2025-12-03", "seedream45-seq": "2025-12-03",
    "nano-banana": "2025-08-26", "nano-banana2": "2026-02-26", "nano-banana2-lite": "2026-06-30",
    "nano-banana3": "2026-12-08", "nano-banana21": "2026-10-06",
    "nano-banana-pro": "2025-11-20", "nano-banana-pro-ultra": "2025-11-20",
    "nano-banana-pro-multi": "2025-11-20",
    "qwen": "2025-08-04", "qwen2": "2026-02-10", "qwen3": "2026-07-21", "qwen3-pro": "2026-08-04",
    "minimax-h3": "2026-07-31", "minimax-h3-image": "2026-11-10", "minimax-h3-video": "2026-07-31", "minimax-h3-spicy": "2026-07-31",
    "wan25-image": "2025-09-24", "wan25-video": "2025-09-24", "wan26-image": "2025-12-16", "wan26-video": "2025-12-16",
    "wan26-spicy": "2025-12-16", "wan27-image": "2026-04-01", "wan27-video": "2026-04-07", "wan27-spicy": "2026-04-07",
    "wan3": "2026-08-24", "wan3-spicy": "2026-08-24",
    # FLUX 3.1 Image: Black Forest Labs' general availability, 2026-12-03 (the API reference at
    # https://docs.bfl.ml/api-reference/utility/generate-an-image-with-flux-3-1.md and the 3 December 2026
    # launch coverage); a provider variant carries the base model's date.
    "flux31": "2026-12-03",
    # FLUX 3.1 Video: Black Forest Labs' general availability, 2026-12-09 (the release notes at
    # https://docs.bfl.ml/release-notes.md); the four WaveSpeed endpoints are that release.
    "flux31-video": "2026-12-09",
    # PixVerse V7: the maker's posts on 2026-12-14 say it launches December 15
    # (https://x.com/PixVerse). WaveSpeed already lists the API; the date is the maker's launch day.
    "pixverse-v7": "2026-12-15",
    # Meta Muse Video 2: Meta's launch on the Meta Model API and its apps, 2026-12-16
    # (https://x.com/AIatMeta/status/2133323393197887676 and launch coverage that day). The five WaveSpeed
    # endpoints are that release.
    "muse-video2": "2026-12-16",
    # ACE-Step ACE Music v1 Flash: the maker's release, 2026-12-11 (GitHub and Hugging Face). The WaveSpeed
    # endpoint is that release, so it carries the base model's date.
    "ace-music-flash": "2026-12-11",
    "flux3-klein": "2026-10-15", "flux2-klein": "2026-01-15", "z-image-turbo": "2025-11-27",
    "seedance20": "2026-02-12", "seedance20-spicy": "2026-02-12", "seedance20-mini": "2026-06-15",
    "seedance25": "2026-07-31", "seedance25-spicy": "2026-07-31",
    # Seedance 2.6: ByteDance's release, 2026-12-18 (confirmed by the user). The seven WaveSpeed endpoints are that release.
    "seedance26": "2026-12-18",
    "kling26": "2025-12-03", "kling3": "2026-02-05", "kling-o3": "2026-02-05", "kling3-turbo": "2026-06-17",
    "kling4": "2026-10-15",
    # Kling 4.5 Preview: Kuaishou's launch, 2026-12-14
    # (https://kling.ai/blog/kling45preview-is-now-live-subscribers-get-early-access). The two WaveSpeed
    # endpoints are that release. WaveSpeed has no draft-to-video endpoint for it.
    "kling45": "2026-12-14",
    "happyhorse10": "2026-04-27", "happyhorse11": "2026-06-22",
    "gemini-omni11": "2026-08-27", "gemini-omni12": "2026-11-05",
    "veo31": "2025-10-15", "veo31-lite": "2026-03-31",
    "vidu-q3": "2026-01-30", "vidu-q4": "2026-10-07",   # Vidu Q4: the Preview, the version offered
    "hailuo23": "2025-10-28", "grok": "2026-02-02", "grok15": "2026-06-16",
}
for _key, _date in RELEASED.items():
    MODELS[_key]["released"] = _date
for _m in MODELS.values():
    if _m.get('kind') not in ('3d', 'audio'):
        _m["options"] = [*_m["options"], CONTENT_FILTER]

# How each model's prompt names its reference images, from the prompt field descriptions in GET /api/v3/models
# (read 2026-11-06). `@image N` tags in the user's prompt become this wording (see ref_tags.py): {n} is the
# image's position among the images sent, counted from 1; {i} counts from 0. A family's frames-only variants
# (Spicy) use the family's wording. Models whose descriptions name no wording take "image {n}", the wording
# FLUX documents and the one the other image models follow in plain language.
_REF_TAG_FAMILIES = {
    "@Image {n}": ("seedance26", "seedance25", "seedance25-turbo", "seedance25-spicy", "seedance20", "seedance20-turbo",
                   "seedance20-mini", "seedance20-spicy"),
    "@Image{n}": ("kling4", "kling4-flash", "magi-2", "muse-video2"),   # Meta: tags are case-sensitive
    # PixVerse V7 names each reference image image1, image2, … matching the ref_name sent with the image object.
    "@image{n}": ("pixverse-v7",),
    # Kling 4.5 Preview names the first frame @image_1 and the last frame @image_2.
    "@image_{n}": ("kling45",),
    "<<<image_{n}>>>": ("kling3", "kling3-turbo", "kling-o3", "kling-image4-edit", "kling-image4-set"),
    "<Picture {n}>": ("minimax-h3", "p-h3", "minimax-h3-video", "minimax-h3-spicy"),
    "Image {n}": ("wan3", "wan3-prime", "wan3-spicy", "wan27-video", "wan27-spicy"),
    "character{n}": ("wan26-video", "wan26-spicy"),
    "[Image {n}]": ("happyhorse10", "happyhorse11"),
    "<IMAGE_REF_{i}>": ("gemini-omni11", "gemini-omni12"),
    "<IMAGE_{i}>": ("grok", "grok15"),
    "<image-{n}>": ("krea3",),
}
REF_TAGS = {key: template for template, keys in _REF_TAG_FAMILIES.items() for key in keys}
for _key, _m in MODELS.items():
    _m["ref_tag"] = REF_TAGS.get(_key, "image {n}")

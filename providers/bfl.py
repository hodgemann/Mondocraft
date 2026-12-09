"""Black Forest Labs (FLUX) adapter: image and video model catalog, generation and credit balance.

The API key and address come from the saved API entry in Options whose address is on one of API_HOSTS (pasting the
key under Options → API keys saves that entry with the address BASE).
Requests carry the key in an `x-key` header. A generation is a POST to /v1/<endpoint> that returns a
`polling_url`; polling it returns the image's or video's signed delivery URL once the status is Ready.
Endpoints and fields: https://api.bfl.ai/openapi.json (read 2026-11-06); FLUX 3 Video also
https://docs.bfl.ml/flux_3/flux3_video.md (read 2026-11-06); FLUX 3.1 Video also
https://docs.bfl.ml/api-reference/utility/generate-a-video-with-flux-3-1.md and
https://docs.bfl.ml/flux_3_1/flux31_video_overview.md (both read 2026-12-09).
Prices: https://bfl.ai/pricing (read 2026-11-06; for FLUX 3 Video it lists lower rates than the 2026-09-10 release
note, and the pricing page is the current list); FLUX 3.1 Video rates come from its release note and
https://docs.bfl.ml/quick_start/pricing.md (read 2026-12-09). Release dates: https://docs.bfl.ml/release-notes.md
and BFL's announcements.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
import math
from urllib.parse import urlparse

from providers import ProviderError

KEY_NAME = "bfl"
DISPLAY_NAME = "Black Forest Labs"
BASE = "https://api.bfl.ai"
API_HOSTS = ("api.bfl.ai",)
KEY_PAGE = "https://dashboard.bfl.ai/"  # where an account creates API keys; linked beside the key field
POLL_HOST_SUFFIX = ".bfl.ai"  # polling URLs are regional (api.eu.bfl.ai, api.us.bfl.ai)
MODEL_OVERRIDES_FILE = "models_override_bfl.json"
DEFAULT_DISCOUNTS: dict = {}
URL_TTL = None  # delivery URLs last 10 minutes: never reuse them as references
BALANCE_UNIT = "credits"
USD_PER_CREDIT = 0.01  # BFL docs: "1 credit = $0.01 USD"
ADVANCED_OPTIONS = {
    "usd_per_credit": dict(type="number", label="US dollars per credit", default=USD_PER_CREDIT, minimum=0,
                           help="Black Forest Labs sells credits at $0.01 each. Used to show the credit balance in dollars."),
    "prices_in_credits": dict(type="bool", label="Show prices in credits", default=False,
                              help="Shows the price of each Black Forest Labs generation in credits instead of money, "
                                   "at the rate above."),
}

# Request fields that carry images or videos (URLs or base64 data); history never stores them. `references` holds
# FLUX 3.1 Video's {type, url} entries, `start_frame` its opening image.
REF_FIELDS = ("images", "input_image", "keyframes", "start_video", "start_frame", "references") \
    + tuple(f"input_image_{i}" for i in range(2, 9))
FLUX2_ASPECTS = ["1:1", "3:2", "2:3", "4:3", "3:4", "5:4", "4:5", "16:9", "9:16", "21:9", "9:21"]
FLUX3_ASPECTS = ["21:9", "2:1", "16:9", "3:2", "7:5", "4:3", "5:4", "1:1", "4:5", "3:4", "5:7", "2:3", "9:16", "1:2", "9:21"]
KONTEXT_ASPECTS = ["21:9", "16:9", "3:2", "4:3", "1:1", "3:4", "2:3", "9:16", "9:21"]
FMT3 = ["png", "jpeg", "webp"]


# The page translates this label as one key, with the endpoint's maximum filled in (label_vars).
SAFETY_LABEL = "Safety tolerance (0 strictest, {n} least strict)"


def _safety(maximum: int) -> dict:
    """BFL's moderation level. BFL has no off setting, so the default is the least strict level the endpoint
    accepts, sent with every request (BFL's own default is 2). Maximums from BFL's errors page (2026-11-06):
    4 for FLUX 3 Image and Video, 5 for FLUX.2, 6 for FLUX.1; a higher value returns 422."""
    return dict(key="safety_tolerance", label=f"Safety tolerance (0 strictest, {maximum} least strict)",
                label_key=SAFETY_LABEL, label_vars={"n": maximum},
                type="number", default=maximum, minimum=0, maximum=maximum, step=1, send_default=True)


_UPSAMPLE = dict(key="prompt_upsampling", label="Prompt upsampling", type="bool", default=False)
_NO_PUP = dict(key="disable_pup", label="Turn off prompt upsampling", type="bool", default=False)


def _model(label: str, endpoint: str, released: str, *, size: str, pricing: dict, aspects: list[str],
           resolutions: list[str] | None = None, default_resolution: str | None = None, default_aspect: str = "1:1",
           max_refs: int = 0, ref_style: str | None = None, formats: list[str] | None = None, seed: bool = True,
           options: list[dict] | None = None, variants: dict[str, str] | None = None, family: str | None = None,
           edit_auto: bool = False, variant_field: str | None = None) -> dict:
    resolutions = resolutions or []
    formats = FMT3 if formats is None else formats
    m = dict(label=label, provider=KEY_NAME, kind="image", endpoint=endpoint, released=released, size=size,
             pricing=pricing, aspects=aspects, resolutions=resolutions, default_aspect=default_aspect,
             default_resolution=default_resolution or (resolutions[0] if resolutions else None),
             max_refs=max_refs, ref_style=ref_style, formats=formats, default_format=formats[0] if formats else None,
             seed=seed, negative=False, sequential=False, options=options or [], count_per_request=1,
             remote_price=True)  # priced by the server (estimate_cost), not by a table in the page
    if edit_auto:
        m["aspects_edit"] = ["auto"] + aspects  # auto: the output follows the first reference image
    if variants:
        m["variants"] = variants
    if variant_field:
        m["variant_field"] = variant_field  # the chosen variant is sent as this request field, not a different endpoint
    if family:
        m["family"] = family
    return m


MODELS = {
    # FLUX 3.1 Image (GA 2026-12-03): one endpoint, `mode` quality (default) or fast, priced per output megapixel
    # tier. Fields and enums: https://docs.bfl.ml/api-reference/utility/generate-an-image-with-flux-3-1.md;
    # list prices: https://bfl.ai/pricing (both read 2026-12-03). References are free; no seed or prompt upsampling.
    # The launch promo (50% off to Dec 17, then 25% to Dec 31) is applied by BFL at billing, so the catalog keeps
    # the durable list price like every other BFL model. mask and bounding_boxes have no page control and are not sent.
    "bfl-flux31": _model(
        "FLUX 3.1 Image", "flux-3.1-image", "2026-12-03", size="tier", aspects=FLUX3_ASPECTS,
        resolutions=["1MP", "2MP", "4MP", "8MP", "12MP", "16MP"], default_resolution="1MP",
        max_refs=10, ref_style="images", formats=["png", "jpeg"], seed=False, edit_auto=True,
        variants={"quality": "flux-3.1-image", "fast": "flux-3.1-image"}, variant_field="mode",
        pricing=dict(variants={
            "quality": dict(per_tier={"1MP": .03, "2MP": .042, "4MP": .06, "8MP": .13, "12MP": .203, "16MP": .28}),
            "fast": dict(per_tier={"1MP": .015, "2MP": .024, "4MP": .04, "8MP": .066, "12MP": .089, "16MP": .11})}),
        options=[dict(key="variant", label="Mode", type="select", choices=["quality", "fast"], default="quality"),
                 dict(key="grounding", label="Web research", type="select", choices=["off", "auto", "force"], default="off"),
                 _safety(4)]),
    "bfl-flux3": _model(
        "FLUX 3 Image", "flux-3-image", "2026-10-01", size="tier", aspects=FLUX3_ASPECTS,
        resolutions=["768sq", "1k", "1.5k", "2k", "4k"], default_resolution="1k", max_refs=10, ref_style="images",
        formats=[], seed=False, edit_auto=True,
        pricing=dict(per_tier={"768sq": .041, "1k": .048, "1.5k": .07, "2k": .10, "4k": .607}),
        options=[dict(key="grounding", label="Web research", type="bool", default=True), _safety(4)]),
    "bfl-flux3-klein": _model(
        "FLUX 3 Klein", "flux-3-image-klein", "2026-10-15", size="tier", aspects=FLUX3_ASPECTS,
        resolutions=["768sq", "1k", "1.5k", "2k", "4k"], default_resolution="1k", max_refs=10, ref_style="images",
        formats=["png", "jpeg"], edit_auto=True, family="flux-3-klein",
        pricing=dict(per_tier={"768sq": .008, "1k": .009, "1.5k": .011, "2k": .014, "4k": .036}),
        options=[_safety(4)]),
    "bfl-flux2-max": _model(
        "FLUX 2 Max", "flux-2-max", "2025-12-16", size="mp", aspects=FLUX2_ASPECTS, resolutions=["1MP", "2MP", "4MP"],
        max_refs=8, ref_style="numbered", pricing=dict(first_mp=.07, extra_mp=.03, ref_mp=.03),
        options=[_NO_PUP, _safety(5)]),
    "bfl-flux2-pro": _model(
        "FLUX 2 Pro", "flux-2-pro", "2025-11-25", size="mp", aspects=FLUX2_ASPECTS, resolutions=["1MP", "2MP", "4MP"],
        max_refs=8, ref_style="numbered", pricing=dict(first_mp=.03, extra_mp=.015, ref_mp=.015),
        options=[_NO_PUP, _safety(5)]),
    "bfl-flux2-flex": _model(
        "FLUX 2 Flex", "flux-2-flex", "2025-11-25", size="mp", aspects=FLUX2_ASPECTS, resolutions=["1MP", "2MP", "4MP"],
        max_refs=8, ref_style="numbered", pricing=dict(first_mp=.05, extra_mp=.05, ref_mp=.05),
        options=[_UPSAMPLE, _safety(5)]),
    "bfl-flux2-klein": _model(
        "FLUX 2 Klein", "flux-2-klein-9b", "2026-01-15", size="mp", aspects=FLUX2_ASPECTS,
        resolutions=["1MP", "2MP", "4MP"], max_refs=4, ref_style="numbered", family="flux-2-klein",
        variants={"9B": "flux-2-klein-9b", "4B": "flux-2-klein-4b"},
        pricing=dict(variants={"9B": dict(first_mp=.015, extra_mp=.002, ref_mp=.002),
                               "4B": dict(first_mp=.014, extra_mp=.001, ref_mp=.001)}),
        options=[dict(key="variant", label="Size", type="select", choices=["9B", "4B"], default="9B"), _safety(5)]),
    "bfl-kontext-max": _model(
        "FLUX Kontext Max", "flux-kontext-max", "2025-05-29", size="aspect", aspects=KONTEXT_ASPECTS,
        max_refs=4, ref_style="numbered", edit_auto=True, pricing=dict(flat=.08), options=[_UPSAMPLE, _safety(6)]),
    "bfl-kontext-pro": _model(
        "FLUX Kontext Pro", "flux-kontext-pro", "2025-05-29", size="aspect", aspects=KONTEXT_ASPECTS,
        max_refs=4, ref_style="numbered", edit_auto=True, pricing=dict(flat=.04), options=[_UPSAMPLE, _safety(6)]),
    "bfl-flux11-ultra": _model(
        "FLUX 1.1 Pro Ultra", "flux-pro-1.1-ultra", "2024-11-06", size="aspect", aspects=KONTEXT_ASPECTS,
        default_aspect="16:9", pricing=dict(flat=.06),
        options=[dict(key="raw", label="Raw (less processed, natural look)", type="bool", default=False),
                 _UPSAMPLE, _safety(6)]),
    "bfl-flux11-pro": _model(
        "FLUX 1.1 Pro", "flux-pro-1.1", "2024-10-02", size="pixels", aspects=FLUX2_ASPECTS, pricing=dict(flat=.04),
        options=[_UPSAMPLE, _safety(6)]),
}


# FLUX 3 Video: one endpoint, `mode` t2v (prompt only), i2v (`keyframes`: 1-10 images, the first starts the clip,
# the last ends it, the rest fall evenly between) or v2v (`start_video`: the clip continues from its final frames).
# Mondocraft maps these onto its video modes: Frames (t2v with no images, i2v with images) and Extend (v2v).
# catalog_endpoints describes each mode's inputs to the page the way WaveSpeed's catalog does; the source video is
# the page's "video" input and goes to BFL as `start_video`. BFL's draft mode (a cheap preview that needs a second,
# draft_enhance request for the full render) is not offered.
# Landscape then portrait of each shape, the order the other video models use.
VIDEO_ASPECTS = ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9", "9:21", "2:1"]
VIDEO_RESOLUTIONS = ["hd", "fhd", "qhd", "uhd"]
# Delivered width x height for each resolution class and aspect ratio (multiples of 32), from
# https://docs.bfl.ai/flux_3/flux3_video, read 2026-11-06. The page shows these sizes instead of the class names.
VIDEO_SIZES = {
    "21:9": {"hd": "1440×608", "fhd": "2176×928", "qhd": "2912×1248", "uhd": "4352×1856"},
    "2:1": {"hd": "1344×672", "fhd": "2016×1024", "qhd": "2720×1376", "uhd": "4032×2048"},
    "16:9": {"hd": "1280×704", "fhd": "1920×1088", "qhd": "2560×1440", "uhd": "3840×2176"},
    "4:3": {"hd": "1088×800", "fhd": "1632×1216", "qhd": "2176×1632", "uhd": "3264×2432"},
    "1:1": {"hd": "960×960", "fhd": "1440×1440", "qhd": "1920×1920", "uhd": "2880×2880"},
    "3:4": {"hd": "800×1088", "fhd": "1216×1632", "qhd": "1632×2176", "uhd": "2432×3264"},
    "9:16": {"hd": "704×1280", "fhd": "1088×1920", "qhd": "1440×2560", "uhd": "2176×3840"},
    "9:21": {"hd": "608×1440", "fhd": "928×2176", "qhd": "1248×2912", "uhd": "1856×4352"},
}
VIDEO_MAX_FRAMES = 10


def _video_fields(max_duration: int, **extra: dict) -> dict:
    return dict(prompt=dict(type="string"), resolution=dict(type="string", enum=VIDEO_RESOLUTIONS),
                duration=dict(type="integer", minimum=5, maximum=max_duration), generate_audio=dict(type="boolean"),
                safety_tolerance=dict(type="integer", minimum=0, maximum=4), **extra)


def _video_model() -> dict:
    aspect = dict(type="string", enum=VIDEO_ASPECTS)
    endpoints = {
        "text": dict(id="flux-3-video", required=["prompt"], fields=_video_fields(20, aspect_ratio=aspect)),
        "frames": dict(id="flux-3-video", required=["prompt", "keyframes"], fields=_video_fields(
            20, aspect_ratio=aspect, keyframes=dict(type="array", maxItems=VIDEO_MAX_FRAMES))),
        "extend": dict(id="flux-3-video", required=["prompt", "video"],   # BFL: v2v takes 5-15 s (2026-08-17)
                       fields=_video_fields(15, video=dict(type="string"))),
    }
    return dict(
        label="FLUX 3 Video", provider=KEY_NAME, kind="video", endpoint="flux-3-video", released="2026-08-04",
        modes=["frames", "extend"], catalog_endpoints=endpoints,
        slots={"frames": dict(kind="frames", field="keyframes", max=VIDEO_MAX_FRAMES, last=True),
               "extend": dict(kind="none", field=None, max=0)},
        mode_max={"frames": VIDEO_MAX_FRAMES, "extend": 0}, frames_max=VIDEO_MAX_FRAMES, refs_max=0, refs_field=None,
        max_refs=VIDEO_MAX_FRAMES, refs_hint="",
        aspects=["auto"] + VIDEO_ASPECTS, aspects_frames=["auto"] + VIDEO_ASPECTS, aspects_refs=["auto"],
        aspects_extend=["auto"], default_aspect="16:9",
        resolutions=VIDEO_RESOLUTIONS, default_resolution="hd", resolution_sizes=VIDEO_SIZES,
        durations=list(range(5, 21)), min_duration=5, max_duration=20, default_duration=5,
        formats=[], default_format=None, seed=False, negative=False, sequential=False, count_per_request=1,
        options=[dict(key="generate_audio", label="Generate audio", type="bool", default=True), _safety(4)],
        needs_image=False, nsfw=False,
        local_media=True,  # local files go to BFL as data: a dropped result video is sent as the file itself
        remote_price=True,  # priced by the server (estimate_cost), not by a table in the page
        # US dollars per second of output. Image to video costs the same as text to video.
        pricing=dict(per_second={"t2v": {"hd": .15, "fhd": .24, "qhd": .28, "uhd": .41},
                                 "v2v": {"hd": .21, "fhd": .27, "qhd": .31, "uhd": .45}}))


MODELS["bfl-flux3-video"] = _video_model()


# FLUX 3.1 Video (GA 2026-12-09): one endpoint, `mode` quality (default) or fast, and the media decides the task —
# nothing for text to video, `start_frame` for one opening image, or `references` (1-8 entries of
# {type: image|video|audio, url or base64}, BFL's "Omni Reference") for multi-reference scenes and clip editing.
# Mondocraft maps these onto Frames (start_frame) and References (references); the clip to edit and an audio track
# are the page's "video" and "audio" inputs, sent as video and audio entries in `references`. BFL labels them
# IMAGE_n / VIDEO_n / AUDIO_n by order within a type, so `@image N` tags keep counting the images only. There is no
# continuation mode: FLUX 3 Video keeps Extend. Every clip has synchronized audio, so there is no audio switch.
# Fields, enums and limits: https://docs.bfl.ml/api-reference/utility/generate-a-video-with-flux-3-1.md;
# list prices per second: https://docs.bfl.ml/release-notes.md (both read 2026-12-09). The launch promo (50% off
# Dec 9-23, 2026, then 25% to Jan 6, 2027) is applied by BFL at billing, so the catalog keeps the list rates.
FLUX31_VIDEO_MAX_REFS = 8


def _flux31_fields(*, media: dict | None = None) -> dict:
    """One FLUX 3.1 Video endpoint as the page reads it. aspect_ratio is not listed: the panel's aspect picker
    covers it in every mode of this model."""
    return dict(prompt=dict(type="string"), resolution=dict(type="string", enum=VIDEO_RESOLUTIONS),
                duration=dict(type="integer", minimum=5, maximum=20),
                safety_tolerance=dict(type="integer", minimum=0, maximum=4), **(media or {}))


def _flux31_video_model() -> dict:
    reference = dict(type="array", maxItems=FLUX31_VIDEO_MAX_REFS)
    # No "text" endpoint: References mode shows its video and audio boxes before an image is added, so a clip can be
    # edited on its own. With nothing in the slots the request simply carries no media (text to video).
    endpoints = {
        "frames": dict(id="flux-3.1-video", required=["prompt", "start_frame"],
                       fields=_flux31_fields(media=dict(start_frame=dict(type="string")))),
        "refs": dict(id="flux-3.1-video", required=["prompt", "references"], fields=_flux31_fields(media=dict(
            references=reference, video=dict(type="string"), audio=dict(type="string")))),
    }
    return dict(
        label="FLUX 3.1 Video", provider=KEY_NAME, kind="video", endpoint="flux-3.1-video", released="2026-12-09",
        modes=["frames", "refs"], catalog_endpoints=endpoints,
        slots={"frames": dict(kind="frames", field="start_frame", max=1),
               "refs": dict(kind="list", field="references", max=FLUX31_VIDEO_MAX_REFS)},
        mode_max={"frames": 1, "refs": FLUX31_VIDEO_MAX_REFS}, frames_max=1, refs_max=FLUX31_VIDEO_MAX_REFS,
        refs_field="references", max_refs=FLUX31_VIDEO_MAX_REFS, refs_hint="",
        aspects=["auto"] + VIDEO_ASPECTS, aspects_frames=["auto"] + VIDEO_ASPECTS,
        aspects_refs=["auto"] + VIDEO_ASPECTS, default_aspect="auto",  # BFL infers the shape from prompt and inputs
        resolutions=VIDEO_RESOLUTIONS, default_resolution="hd", resolution_sizes=VIDEO_SIZES,
        durations=list(range(5, 21)), min_duration=5, max_duration=20, default_duration=5,
        formats=[], default_format=None, seed=False, negative=False, sequential=False, count_per_request=1,
        options=[dict(key="variant", label="Mode", type="select", choices=["quality", "fast"], default="quality",
                      every_endpoint=True),  # one endpoint takes `mode` for every task, so the panel always shows it
                 _safety(4)],
        variants={"quality": "flux-3.1-video", "fast": "flux-3.1-video"}, variant_field="mode",
        needs_image=False, nsfw=False,
        local_media=True,  # local files go to BFL as data: a dropped result video is sent as the file itself
        remote_price=True,  # priced by the server (estimate_cost), not by a table in the page
        # US dollars per second of output, by mode and by workflow: a start frame costs as much as text, while any
        # reference (image, clip or audio) bills at the higher Reference to Video & Edit rate.
        pricing=dict(variants={
            "quality": dict(per_second={"t2v": {"hd": .12, "fhd": .22, "qhd": .28, "uhd": .41},
                                        "r2v": {"hd": .13, "fhd": .23, "qhd": .30, "uhd": .44}}),
            "fast": dict(per_second={"t2v": {"hd": .10, "fhd": .20, "qhd": .26, "uhd": .39},
                                     "r2v": {"hd": .11, "fhd": .21, "qhd": .28, "uhd": .42}})}))


MODELS["bfl-flux31-video"] = _flux31_video_model()
# BFL's FLUX.2 and FLUX 3 docs name reference images by order: "image 1", "image 2". `@image N` tags in the
# user's prompt become this wording (see ref_tags.py).
for _m in MODELS.values():
    _m["ref_tag"] = "image {n}"


def is_video(m: dict) -> bool:
    return m.get("kind") == "video"


def video_mode(m: dict, p: dict) -> str:
    """The Mondocraft video mode for this request: the chosen one when this model offers it, else the mode the page
    and the price quotes start from (References where the model has it, otherwise its first mode)."""
    modes = m.get("modes", ["frames"])
    chosen = p.get("ref_mode")
    return chosen if chosen in modes else ("refs" if "refs" in modes else modes[0])


def video_rate(m: dict, p: dict, n_refs: int) -> str:
    """Which of the model's price columns one request falls in. FLUX 3 Video's continuation bills as v2v; FLUX 3.1
    Video bills as r2v whenever it sends any reference — images, a clip to edit or an audio track — and as t2v for
    text alone or a start frame."""
    mode = video_mode(m, p)
    if mode == "extend":
        return "v2v"
    extras = p.get("api_inputs") or {}
    if mode == "refs" and (n_refs or (isinstance(extras, dict) and (extras.get("video") or extras.get("audio")))):
        return "r2v"
    return "t2v"


def video_seconds(m: dict, p: dict) -> int:
    """The requested length rounded up to whole seconds and kept within the mode's range."""
    prop = m["catalog_endpoints"][video_mode(m, p)]["fields"]["duration"]
    try:
        d = math.ceil(float(p.get("duration")))
    except (TypeError, ValueError, OverflowError):
        d = m["default_duration"]
    return max(prop["minimum"], min(prop["maximum"], d))


def mp_size(aspect: str, megapixels: int) -> tuple[int, int]:
    """Width and height (multiples of 16) for an aspect ratio, at most `megapixels` million pixels, so the
    request is billed for that many megapixels and no more."""
    a, b = (int(x) for x in aspect.split(":"))
    area = megapixels * 1_000_000
    w = math.sqrt(area * a / b)
    width, height = int(w // 16 * 16), int(w * b / a // 16 * 16)
    return width, height


def pixels_size(aspect: str) -> tuple[int, int]:
    """FLUX 1.1 Pro: about 1024x1024 worth of pixels, each side 256-1440 and a multiple of 32."""
    a, b = (int(x) for x in aspect.split(":"))
    w = math.sqrt(1024 * 1024 * a / b)
    h = w * b / a
    scale = min(1.0, 1440 / max(w, h))
    clamp = lambda v: max(256, min(1440, int(v * scale // 32 * 32)))
    return clamp(w), clamp(h)


def _variant(m: dict, p: dict) -> str | None:
    if not m.get("variants"):
        return None
    choice = (p.get("options") or {}).get("variant") or next(o["default"] for o in m["options"] if o["key"] == "variant")
    if choice not in m["variants"]:
        raise ProviderError(f"Unknown {m['label']} size: {choice}.")
    return choice


def _size(m: dict, p: dict) -> tuple[int, int] | None:
    aspect = p.get("aspect") or m["default_aspect"]
    if m["size"] == "mp" and aspect != "auto":
        return mp_size(aspect, int((p.get("resolution") or m["default_resolution"]).removesuffix("MP")))
    if m["size"] == "pixels":
        return pixels_size(aspect)
    return None


def unit_price(m: dict, p: dict, n_refs: int) -> float:
    """US dollars for one generation with these settings, from BFL's price list."""
    pricing = m["pricing"]
    variant = _variant(m, p)
    if is_video(m):
        if variant:
            pricing = pricing["variants"][variant]
        rates = pricing["per_second"][video_rate(m, p, n_refs)]
        resolution = p.get("resolution") or m["default_resolution"]
        if resolution not in rates:
            raise ProviderError(f"No price known for {m['label']} at {resolution}.")
        return round(rates[resolution] * video_seconds(m, p), 6)
    if variant:
        pricing = pricing["variants"][variant]
    if "flat" in pricing:
        return pricing["flat"]
    if "per_tier" in pricing:
        tier = p.get("resolution") or m["default_resolution"]
        if tier not in pricing["per_tier"]:
            raise ProviderError(f"No price known for {m['label']} at {tier}.")
        return pricing["per_tier"][tier]
    size = _size(m, p)
    # Output is billed per started megapixel; each reference image counts as one megapixel.
    out_mp = max(1, math.ceil(size[0] * size[1] / 1_000_000)) if size else 1
    return round(pricing["first_mp"] + (out_mp - 1) * pricing["extra_mp"] + n_refs * pricing["ref_mp"], 6)


def _option_values(m: dict, p: dict) -> dict:
    """The chosen model options, checked and converted to the request's types."""
    values = {}
    chosen = p.get("options") or {}
    for opt in m["options"]:
        if opt["key"] == "variant" or (opt["key"] not in chosen and not opt.get("send_default")):
            continue
        value = chosen.get(opt["key"], opt["default"])
        if opt["type"] == "bool":
            value = bool(value)
        elif opt["type"] == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ProviderError(f"{opt['label']} must be a number.") from None
            if not opt["minimum"] <= value <= opt["maximum"] or (opt.get("step") == 1 and value != int(value)):
                raise ProviderError(f"{opt['label']} must be a whole number from {opt['minimum']} to {opt['maximum']}.")
            value = int(value) if opt.get("step") == 1 else value
        values[opt["key"]] = value
    return values


def _video_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """FLUX 3 Video: t2v with no images, i2v with images as keyframes, v2v from the source video (Extend)."""
    mode = video_mode(m, p)
    if mode == "extend" and refs:
        raise ProviderError(f"{m['label']} takes no images in video extend mode.")
    if len(refs) > VIDEO_MAX_FRAMES:
        raise ProviderError(f"{m['label']} accepts at most {VIDEO_MAX_FRAMES} images in frames mode.")
    resolution = p.get("resolution") or m["default_resolution"]
    if resolution not in m["resolutions"]:
        raise ProviderError(f"{m['label']} does not offer the {resolution} resolution.")
    aspect = p.get("aspect") or m["default_aspect"]
    aspects = m["aspects_" + mode] if mode == "extend" or refs else m["aspects"]
    if aspect not in aspects:
        raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio here.")
    extras = p.get("api_inputs") or {}
    if not isinstance(extras, dict):
        raise ProviderError("Additional API inputs must be a JSON object.")
    unknown = set(extras) - ({"video"} if mode == "extend" else set())
    if unknown:
        raise ProviderError(f"{m['label']} does not accept {', '.join(sorted(unknown))} in this mode.")
    payload: dict = {"mode": "v2v" if mode == "extend" else "i2v" if refs else "t2v", "prompt": p["prompt"].strip(),
                     "resolution": resolution, "duration": video_seconds(m, p)}
    if aspect != "auto":
        payload["aspect_ratio"] = aspect
    payload.update(_option_values(m, p))
    if refs:
        payload["keyframes"] = list(refs)  # in slot order: the first starts the clip, the last ends it
    if mode == "extend":
        video = extras.get("video")
        if not isinstance(video, str) or not video.strip():
            raise ProviderError(f"{m['label']} needs a source video: drop a result video on the video field or paste a video URL.")
        payload["start_video"] = video.strip()
    return m["endpoint"], payload


def _flux31_video_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """FLUX 3.1 Video: text to video with no media, `start_frame` for one image, or `references` for images, the
    clip to edit and an audio track (BFL's Omni Reference)."""
    mode = video_mode(m, p)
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
    extras = p.get("api_inputs") or {}
    if not isinstance(extras, dict):
        raise ProviderError("Additional API inputs must be a JSON object.")
    unknown = set(extras) - ({"video", "audio"} if mode == "refs" else set())
    if unknown:
        raise ProviderError(f"{m['label']} does not accept {', '.join(sorted(unknown))} in this mode.")
    payload: dict = {"prompt": p["prompt"].strip(), "mode": _variant(m, p), "resolution": resolution,
                     "duration": video_seconds(m, p)}
    if aspect != "auto":
        payload["aspect_ratio"] = aspect
    payload.update(_option_values(m, p))
    if mode == "frames":
        if refs:
            payload["start_frame"] = refs[0]
        return m["endpoint"], payload
    media = [{"type": "image", "url": url} for url in refs]
    for kind in ("video", "audio"):  # in slot order after the images: BFL numbers each type on its own
        value = extras.get(kind)
        if isinstance(value, str) and value.strip():
            media.append({"type": kind, "url": value.strip()})
    if media:
        payload["references"] = media
    return m["endpoint"], payload


def build_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    """The endpoint and JSON body for one generation. refs are http(s) URLs or base64 image data."""
    m = models[p["model"]]
    if is_video(m):
        return _flux31_video_payload(m, p, refs) if m["endpoint"] == "flux-3.1-video" else _video_payload(m, p, refs)
    if len(refs) > m["max_refs"]:
        raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    variant = _variant(m, p)
    endpoint = m["variants"][variant] if variant else m["endpoint"]
    payload: dict = {"prompt": p["prompt"].strip()}
    if variant and m.get("variant_field"):
        payload[m["variant_field"]] = variant
    aspect = p.get("aspect") or m["default_aspect"]
    if aspect not in m["aspects"] + m.get("aspects_edit", []):
        raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio.")
    if m["size"] == "tier":
        payload["resolution"] = p.get("resolution") or m["default_resolution"]
        if aspect != "auto":
            payload["aspect_ratio"] = aspect
    elif m["size"] == "aspect":
        if aspect != "auto":
            payload["aspect_ratio"] = aspect
    else:
        size = _size(m, p)
        if size:
            payload["width"], payload["height"] = size
    if m["formats"] and p.get("format"):
        if p["format"] not in m["formats"]:
            raise ProviderError(f"{m['label']} does not offer {p['format']} output.")
        payload["output_format"] = p["format"]
    seed = p.get("seed")
    if m["seed"] and seed not in (None, "", -1, "-1"):
        payload["seed"] = int(seed) + job_index
    payload.update(_option_values(m, p))
    if refs:
        if m["ref_style"] == "images":
            payload["images"] = list(refs)
        else:
            for i, ref in enumerate(refs):
                payload["input_image" if i == 0 else f"input_image_{i + 1}"] = ref
    return endpoint, payload


def _check_poll_url(base: str, url: str) -> str:
    """Only send the key to BFL's own hosts (or the configured address, for a local test server)."""
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme not in ("http", "https") or not (
            host == urlparse(base).hostname or (urlparse(url).scheme == "https" and host.endswith(POLL_HOST_SUFFIX))):
        raise ProviderError("Black Forest Labs returned a polling address outside bfl.ai.")
    return url


def _detail(resp: bytes, status: int) -> str:
    try:
        data = json.loads(resp)
    except ValueError:
        return f"HTTP {status}"
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, list):  # validation errors: [{"loc": [...], "msg": "..."}]
        detail = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in detail)
    return str(detail) if detail else f"HTTP {status}"


def submit(http, base: str, path: str, payload: dict, key: str) -> str:
    """Submit one generation; returns its polling URL (the request id the app waits on)."""
    status, resp = http("POST", f"{base}/v1/{path}", headers={"x-key": key}, body=payload, timeout=90)
    if status in (401, 403):
        raise ProviderError(f"Black Forest Labs rejected the API key (HTTP {status}).")
    if status == 402:
        raise ProviderError("Black Forest Labs: not enough credits for this request.")
    if status == 429:
        raise ProviderError("Black Forest Labs: too many requests at once. Try again shortly.")
    if status != 200:
        raise ProviderError(f"Submit failed (HTTP {status}): {_detail(resp, status)}", rejected=status in (400, 422))
    try:
        data = json.loads(resp)
        poll_url = data.get("polling_url") or f"{base}/v1/get_result?id={data['id']}"
    except (ValueError, KeyError, AttributeError, TypeError):
        raise ProviderError(f"Submit returned no request id: {resp[:300].decode(errors='replace')}") from None
    return _check_poll_url(base, poll_url)


_RUNNING = {"Pending", "Queued", "Reasoning", "Generating"}
_REFUSED = {"Request Moderated", "Content Moderated", "No Card Generated"}


def poll(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    status, body = http("GET", _check_poll_url(base, rid), headers={"x-key": key}, timeout=30)
    if status != 200:
        raise ProviderError(f"Poll failed (HTTP {status}): {_detail(body, status)}")
    try:
        data = json.loads(body)
    except ValueError:
        raise ProviderError("Poll returned an invalid response.") from None
    state = data.get("status")
    if state == "Ready":
        result = data.get("result") or {}
        sample = result.get("sample") if isinstance(result, dict) else None
        samples = sample if isinstance(sample, list) else [sample] if sample else []
        return "completed", [s for s in samples if isinstance(s, str)]
    if state in _RUNNING:
        return "running", []
    if state in _REFUSED:
        raise ProviderError(f"Black Forest Labs refused this request: {state}.", rejected=True)
    raise ProviderError(f"Failed on Black Forest Labs: {state or 'no status'}"
                        + (f" ({data['details']})" if data.get("details") else ""), rejected=state == "Error")


def account_balance(http, base: str, key: str) -> float:
    """Read the account's credit balance without submitting a generation."""
    status, resp = http("GET", f"{base}/v1/credits", headers={"x-key": key}, timeout=15)
    try:
        data = json.loads(resp)
    except ValueError:
        raise ProviderError("Balance check returned an invalid response.") from None
    if not isinstance(data, dict):
        raise ProviderError("Balance check returned an invalid response.")
    if status != 200:
        raise ProviderError(f"Balance check failed: {_detail(resp, status)}")
    credits = data.get("credits")
    if type(credits) not in (int, float) or not math.isfinite(credits):
        raise ProviderError("Balance check returned no usable amount.")
    return float(credits)


# ---- new-model announcements -------------------------------------------------------------------------------
# BFL's API has no model list, so new models come from its release notes, a plain Markdown file meant to be read
# (format read 2026-11-07): each entry is a bold date line, then a "## " heading and its body.
RELEASE_NOTES = "https://docs.bfl.ml/release-notes.md"
RELEASE_NOTES_PAGE = "https://docs.bfl.ml/release-notes"
_DATE_LINE = re.compile(r"^\*\*([A-Z][a-z]+ \d{1,2}, \d{4})\*\*\s*$", re.M)
_ENDPOINTS = re.compile(r"`(?:POST |GET )?/v1/([a-z0-9][a-z0-9./_-]*)`|api-reference/[a-z0-9/_-]*?/([a-z0-9-]+)\.md")
_RELEASE_WORDS = re.compile(r"\b(launch|launches|announcing|introducing)\b", re.I)


def release_note_entries(text: str) -> list[dict]:
    """The release notes as entries, newest first: {date (YYYY-MM-DD), title, body, endpoints}."""
    marks = list(_DATE_LINE.finditer(text))
    out = []
    for i, mark in enumerate(marks):
        chunk = text[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        heading = re.search(r"^## (.+)$", chunk, re.M)
        if not heading:
            continue
        try:
            date = datetime.strptime(mark.group(1), "%B %d, %Y").date().isoformat()
        except ValueError:
            continue
        title = re.sub(r"\\([\[\]])", r"\1", heading.group(1)).strip()
        endpoints = list(dict.fromkeys(a or b for a, b in _ENDPOINTS.findall(chunk)))
        out.append({"date": date, "title": title, "body": chunk, "endpoints": endpoints})
    return out


def model_releases(entries: list[dict]) -> list[dict]:
    """The entries that announce a model or tool: a launch, or an endpoint no older entry mentions.
    Deprecations and "Model: new feature" updates are left out unless they announce a launch."""
    out = []
    for i, e in enumerate(entries):
        older = "\n".join(x["body"] for x in entries[i + 1:])
        new_eps = [ep for ep in e["endpoints"] if ep not in older]
        launch = bool(_RELEASE_WORDS.search(e["title"] + " " + e["body"][:400]))
        update = ":" in e["title"] or "deprecat" in e["title"].lower()
        if launch or (new_eps and not update):
            kind = "video" if "video" in (e["title"] + " ".join(e["endpoints"])).lower() else "image"
            out.append({"id": new_eps[0] if new_eps else re.sub(r"[^a-z0-9]+", "-", e["title"].lower()).strip("-"),
                        "name": e["title"], "type": kind, "date": e["date"], "provider": KEY_NAME,
                        "url": RELEASE_NOTES_PAGE})
    return out


def recent_models(http, base: str, key: str) -> list[dict]:
    """Models and tools announced in BFL's release notes, newest first. A free read of a public page."""
    status, raw = http("GET", RELEASE_NOTES, timeout=30)
    if status != 200:
        raise ProviderError(f"Black Forest Labs release notes returned HTTP {status}.")
    entries = release_note_entries(raw.decode("utf-8", "replace"))
    if not entries:
        raise ProviderError("Black Forest Labs release notes have no dated entries; their format may have changed.")
    return model_releases(entries)

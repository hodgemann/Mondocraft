"""Curated fal image/video endpoints. Docs: https://fal.ai/docs/authentication (2026-11-06).

The saved connection is the Platform API at https://api.fal.ai/v1. Jobs use
https://queue.fal.run/<endpoint>; the platform URL is used for live prices.
"""
from __future__ import annotations

import base64
import json
import math
import re
from urllib.parse import quote

from providers import ProviderError

KEY_NAME = "fal"
DISPLAY_NAME = "fal"
BASE = "https://api.fal.ai/v1"
API_HOSTS = ("api.fal.ai",)
KEY_PAGE = "https://fal.ai/dashboard/keys"
MODEL_OVERRIDES_FILE = "models_override_fal.json"
DEFAULT_DISCOUNTS = {}
ADVANCED_OPTIONS = {}
REF_FIELDS = ("image_urls", "image_url", "end_image_url", "keyframes", "video_url")
URL_TTL = None

IMAGE_ASPECTS = ["21:9", "2:1", "16:9", "3:2", "7:5", "4:3", "5:4", "1:1", "4:5", "3:4", "5:7", "2:3", "9:16", "1:2"]
VIDEO_ASPECTS = ["auto", "21:9", "2:1", "16:9", "4:3", "1:1", "3:4", "9:16"]


def _image(label, text, edit, released, *, klein=False, family=None):
    return dict(label=label, provider=KEY_NAME, kind="image", released=released, endpoint=text, edit_endpoint=edit,
                max_refs=10, aspects=IMAGE_ASPECTS, aspects_edit=["auto"] + IMAGE_ASPECTS,
                default_aspect="1:1", resolutions=["768sq", "1k", "1.5k", "2k", "4k"],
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


MODELS = {
    "fal-seedream55": _seedream55("text-to-image"),
    "fal-seedream55-edit": _seedream55("edit"),
    "fal-seedream55-layers": _seedream55("layerize"),
    **{"fal-ltx25-" + operation: _ltx_video(label, operation) for operation, label in (
        ("upscale", "LTX 2.5 Upscale"), ("hdr", "LTX 2.5 SDR to HDR"),
        ("reframe", "LTX 2.5 Reframe"), ("alpha-gen", "LTX 2.5 Alpha Gen"))},
    "fal-h3-max": _video("H3 Max by fal", "minimax/h3-max/image-to-video", "2026-08-23", h3=True),
    "fal-h3-max-turbo": _video("H3 Max Turbo by fal", "minimax/h3-max-turbo/image-to-video", "2026-09-02", h3=True, turbo=True),
    "fal-flux3-max-video": _video("FLUX 3 Max by fal", "blackforestlabs/flux-3-max/text-to-video", "2026-10-16"),
    "fal-flux3-image": _image("FLUX 3 Image on fal", "blackforestlabs/flux-3/text-to-image",
                              "blackforestlabs/flux-3/edit-image", "2026-10-01", family="flux-3-image"),
    "fal-flux3-klein": _image("FLUX 3 Klein on fal", "blackforestlabs/flux-3/klein/text-to-image",
                              "blackforestlabs/flux-3/klein/edit-image", "2026-10-14", klein=True, family="flux-3-klein"),
    "fal-h3-image": _h3_image("H3 Image by fal", "minimax/h3-image", "2026-11-10", "standard"),
    "fal-h3-image-highspeed": _h3_image("H3 Image Highspeed by fal", "minimax/h3-image/highspeed", "2026-11-10", "highspeed"),
}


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


def build_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    m = models[p["model"]]
    if m.get("video_style") == "ltx25":
        return _ltx_payload(m, p, refs)
    if m.get("image_style") == "seedream55":
        return _seedream55_payload(m, p, refs)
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


def live_unit_price(http, base: str, key: str, endpoint: str) -> tuple[float, str]:
    """fal's current base price for one endpoint: (USD per unit, unit). A free read; nothing is generated."""
    status, raw = http("GET", f"{base}/models/pricing?endpoint_id={quote(endpoint, safe='/')}",
                       headers=_auth(key), timeout=15)
    prices = _json_response(status, raw, "price check").get("prices") or []
    if not prices or prices[0].get("currency") != "USD":
        raise ProviderError("fal did not return a USD price for this model.")
    price = float(prices[0]["unit_price"])
    if not math.isfinite(price) or price < 0:
        raise ProviderError("fal returned an unusable price.")
    return price, str(prices[0].get("unit") or "")


NEW_MODEL_CATEGORIES = re.compile(r"image|video")  # Mondocraft makes images and videos; skip LLM, audio, 3D, training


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
    if m.get("video_style") == "ltx25":
        raise ProviderError("Pricing requires the source video duration and dimensions.")
    if m.get("image_style") == "seedream55":
        return _seedream55_estimate(http, base, key, m, p, n_refs, count)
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
    else:
        endpoint = m["endpoint"]
    status, raw = http("GET", f"{base}/models/pricing?endpoint_id={quote(endpoint, safe='/')}",
                       headers=_auth(key), timeout=15)
    data = _json_response(status, raw, "price check")
    prices = data.get("prices") or []
    if not prices or prices[0].get("currency") != "USD":
        raise ProviderError("fal did not return a USD price for this model.")
    rate = float(prices[0]["unit_price"])
    if m["kind"] == "video":
        if prices[0]["unit"] != "seconds":
            raise ProviderError("fal changed this model's billing unit; its price needs review.")
        factor = ({"480P": 1, "768P": 1.6, "1080P": 3.2}[res] if m["video_style"] == "h3" else
                  {"720p": 1, "1080p": 29 / 17}[res])
        seconds = video_seconds(m, p)
        unit = round(rate * factor * seconds, 6)
        note = f"Estimate: {count} × {seconds} s at fal's current base rate, adjusted for {res}."
    else:
        base_rate = .009 if m["image_style"] == "klein" else .048
        tiers = ({"768sq": .008, "1k": .009, "1.5k": .011, "2k": .014, "4k": .036} if m["image_style"] == "klein" else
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


def poll(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    match = _RID.fullmatch(rid)
    if not match:
        raise ProviderError("Invalid fal request ID.")
    endpoint, request = match.groups()
    url = f"https://queue.fal.run/{endpoint}/requests/{request}"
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
    media = data.get("images") or [data[name] for name in ("video", "exr_frames", "matte_video", "cutout_video") if data.get(name)]
    urls = [item.get("url") for item in media if isinstance(item, dict) and item.get("url")]
    if not urls:
        raise ProviderError("fal result contained no downloadable images or video.")
    return "completed", urls


def account_balance(http, base: str, key: str):
    # The API key preset cannot read /account/billing (requires billing:usage:read).
    return None

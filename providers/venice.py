"""Venice adapter: image generation and editing with reference images, video from text or a first frame, prices and
the account balance.

The API key and address come from the saved API entry in Options whose address is on one of API_HOSTS (pasting the
key under Options → API keys saves that entry with the address BASE). Requests carry the key as a Bearer token.
Fields and behavior: https://docs.venice.ai/api-reference/endpoint/image/generate,
https://docs.venice.ai/api-reference/endpoint/image/multi-edit and the video queue, retrieve and quote endpoints
under https://docs.venice.ai/api-reference/endpoint/video/, with Venice's agent skills venice-image-generate,
venice-image-edit and venice-video (https://github.com/veniceai/skills), all read 2026-12-15.

The catalog, providers/venice_catalog.json, is built from Venice's public model list by
tools/build_venice_catalog.py. Generation (POST /image/generate) and editing (POST /image/multi-edit, used for one
reference image as well as several) answer with the image itself, not a URL, so submit waits for the image and keeps
its bytes until fetch_output hands them to the download step. A refused request therefore fails at submit, and
Retry sends a new one. Videos are queued (POST /video/queue) and polled (POST /video/retrieve), which answers with
the finished video itself, or for some models with a status that sends the download to the queue's download_url.
"""
from __future__ import annotations

import base64
import gzip
import json
import math
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from providers import ProviderError

KEY_NAME = "venice"
DISPLAY_NAME = "Venice"
BASE = "https://api.venice.ai/api/v1"
API_HOSTS = ("api.venice.ai",)
KEY_PAGE = "https://venice.ai/settings/api"  # where an account creates API keys; linked beside the key field
MODEL_OVERRIDES_FILE = "models_override_venice.json"
DEFAULT_DISCOUNTS: dict = {}
ADVANCED_OPTIONS: dict = {}
URL_TTL = None  # results are delivered here, not hosted: nothing to reuse as a reference URL
REF_FIELDS = ("images", "image_url")  # request fields that carry reference images; history never stores them

FORMATS = ["png", "jpeg", "webp"]
# Models without an aspect ratio list take width and height instead, each at most 1280 and a multiple of the model's
# widthHeightDivisor. These are the shapes offered for them, at the largest size Venice accepts.
PIXEL_ASPECTS = ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"]
MAX_SIDE = 1280
SEED_LIMIT = 999_999_999
# Venice blurs adult content unless a request turns safe_mode off. Like WaveSpeed's content filter it starts off;
# every request states the choice, so the API key's own safe mode setting never decides it silently.
CONTENT_FILTER = dict(key="safe_mode", label="Content filter", type="bool", default=False)
IMAGE_TIMEOUT = 600  # seconds: generation answers only when the image is ready
OUTPUT_PREFIX = "venice:"  # result references poll returns for results held here, e.g. venice:image-<id>/0.png
KEEP_RESULTS = 15 * 60  # seconds a result is kept for the download step (and a retry of it) before it is dropped

# Reference images the maker weighs most, by Venice model ID (see PRIORITY_REFS in providers/wavespeed.py):
# Google's Nano Banana Pro keeps 6 objects of its 14 references at high fidelity, Nano Banana 3 keeps 10.
PRIORITY_REFS = {"nano-banana-pro": 6, "nano-banana-3": 10}

_CATALOG = json.loads(Path(__file__).with_name("venice_catalog.json").read_text(encoding="utf-8"))


def _edit_limit(edit: dict) -> int:
    """Reference images an edit model takes: maxInputImages, else three for a model that combines images and one
    for a model that does not (Venice's multi-edit rules)."""
    c = edit["constraints"]
    return c.get("maxInputImages") or (3 if c.get("combineImages") else 1)


def _image_model(spec: dict) -> dict:
    """One picker entry: text to image through the generate model, image editing through its edit model."""
    gen, edit = spec.get("generate"), spec.get("edit")
    g = gen["constraints"] if gen else {}
    e = edit["constraints"] if edit else {}
    main = g if gen else e
    aspects = (g.get("aspectRatios") or PIXEL_ASPECTS) if gen else (e.get("aspectRatios") or ["auto"])
    resolutions = main.get("resolutions") or []
    options = []
    quality = g if g.get("qualities") else e
    if quality.get("qualities"):
        options.append(dict(key="quality", label="Quality", type="select", choices=quality["qualities"],
                            default=quality.get("defaultQuality") or quality["qualities"][-1]))
    options.append(CONTENT_FILTER)
    label = spec["label"] if gen or "edit" in spec["label"].lower() else spec["label"] + " Edit"
    m = dict(label=label + " on Venice", provider=KEY_NAME, kind="image", released=(gen or edit)["created"],
             endpoint=(gen or edit)["id"], edit_endpoint=edit["id"] if edit else "",
             max_refs=_edit_limit(edit) if edit else 0, needs_image=not gen, aspects=aspects,
             default_aspect=(g.get("defaultAspectRatio") or aspects[0]) if gen else ("auto" if "auto" in aspects else aspects[0]),
             resolutions=resolutions, default_resolution=main.get("defaultResolution") or (resolutions[0] if resolutions else None),
             formats=FORMATS, default_format="png", seed=bool(gen and gen["seed"]), negative=bool(gen and gen["negative"]),
             sequential=False, count_per_request=1, remote_price=True, options=options, ref_tag="image {n}", venice=spec)
    if edit and PRIORITY_REFS.get((gen or edit)["id"]):
        m["priority_refs"] = min(PRIORITY_REFS[(gen or edit)["id"]], m["max_refs"])
    if gen and edit:
        m["aspects_edit"] = e.get("aspectRatios") or ["auto"]
        if resolutions and not e.get("resolutions"):
            m["edit_omit"] = ("resolution",)
        if g.get("qualities") and not e.get("qualities"):
            m["t2i_only_options"] = ("quality",)
        elif e.get("qualities") and not g.get("qualities"):
            m["edit_only_options"] = ("quality",)
    return m


MODELS = {key: _image_model(spec) for key, spec in _CATALOG["image"].items()}


# ---- video -----------------------------------------------------------------------------------------------------
# Each family pairs a text-to-video and an image-to-video model; Frames mode with one image uses the second. An
# image-to-video model that lists aspect ratios needs one: "auto" or "adaptive" follows the first frame.
FOLLOW_FRAME = ("auto", "adaptive")
AUDIO = dict(key="audio", label="Generate audio", type="bool", default=True)


def _seconds(durations: list[str]) -> list[int]:
    """Venice's "5s"-style durations as whole seconds; "Auto" (follow the source video) is not offered here."""
    return sorted(int(d[:-1]) for d in durations if d[:-1].isdigit() and d.endswith("s"))


def _resolution_rank(resolution: str) -> int:
    """Sort key for Venice's resolution names, which mix 480p, 768P, 2k and 4K."""
    digits = "".join(ch for ch in resolution if ch.isdigit()) or "0"
    return int(digits) * (600 if resolution.lower().endswith("k") else 1)


def _default_resolution(resolutions: list[str]) -> str | None:
    """720p where the model has it, else its lowest: Venice publishes no default, and video bills by resolution."""
    if not resolutions:
        return None
    return next((r for r in resolutions if r.lower() == "720p"), min(resolutions, key=_resolution_rank))


def _video_fields(part: dict, mode: str) -> dict:
    """One video model's inputs as the page reads them (see WaveSpeed's catalog_endpoints)."""
    c = part["constraints"]
    fields = {"prompt": {"type": "string"}, "duration": {"type": "integer", "enum": _seconds(c["durations"])}}
    if c.get("resolutions"):
        fields["resolution"] = {"type": "string", "enum": sorted(c["resolutions"], key=_resolution_rank)}
    if c.get("aspect_ratios"):
        fields["aspect_ratio"] = {"type": "string", "enum": c["aspect_ratios"]}
    if c.get("audio_configurable"):
        fields["audio"] = {"type": "boolean"}
    if mode == "frames":
        fields["image_url"] = {"type": "string"}
    return fields


def _frame_aspects(constraints: dict) -> list[str]:
    """Frames mode's aspect choices: Auto follows the first frame where the model can, then the shapes it can force."""
    listed = constraints.get("aspect_ratios") or []
    if not listed:
        return ["auto"]
    return (["auto"] if any(a in FOLLOW_FRAME for a in listed) else []) + [a for a in listed if a not in FOLLOW_FRAME]


def _video_model(spec: dict) -> dict:
    text, frames = spec["text"], spec["frames"]
    tc, fc = text["constraints"], frames["constraints"]
    resolutions = sorted(set(tc["resolutions"]) | set(fc["resolutions"]), key=_resolution_rank)
    durations = sorted(set(_seconds(tc["durations"])) | set(_seconds(fc["durations"])))
    aspects = tc.get("aspect_ratios") or ["auto"]
    return dict(label=spec["label"] + " on Venice", provider=KEY_NAME, kind="video", released=text["created"],
                endpoint=text["id"], modes=["frames"],
                catalog_endpoints={"text": dict(id=text["id"], required=["prompt"], fields=_video_fields(text, "text")),
                                   "frames": dict(id=frames["id"], required=["prompt", "image_url"],
                                                  fields=_video_fields(frames, "frames"))},
                slots={"frames": dict(kind="frames", field="image_url", max=1)}, mode_max={"frames": 1},
                frames_max=1, refs_max=0, refs_field=None, max_refs=1, refs_hint="",
                aspects=aspects, aspects_frames=_frame_aspects(fc), aspects_refs=["auto"],
                default_aspect="16:9" if "16:9" in aspects else aspects[0],
                resolutions=resolutions, default_resolution=_default_resolution(resolutions),
                durations=durations, min_duration=durations[0], max_duration=durations[-1],
                default_duration=min(durations, key=lambda d: (abs(d - 5), d)), formats=[], default_format=None,
                seed=False, negative=False, sequential=False, count_per_request=1,
                options=[AUDIO] if tc.get("audio_configurable") or fc.get("audio_configurable") else [],
                needs_image=False, nsfw=False, remote_price=True, ref_tag="image {n}", venice=spec)


MODELS.update({key: _video_model(spec) for key, spec in _CATALOG["video"].items()})


def pixel_size(aspect: str, divisor: int) -> tuple[int, int]:
    """Width and height for a pixel-sized model: the largest size in the aspect ratio, its longer side MAX_SIDE and
    each side a multiple of `divisor`."""
    a, b = (int(x) for x in aspect.split(":"))
    w, h = (MAX_SIDE, MAX_SIDE * b / a) if a >= b else (MAX_SIDE * a / b, MAX_SIDE)
    return tuple(max(divisor, int(v) // divisor * divisor) for v in (w, h))


def _settings(m: dict, p: dict, part: dict) -> tuple[str | None, str | None]:
    """The resolution and quality a request to `part` (the generate or edit model) uses: the chosen ones where the
    model takes them, its defaults where the choice is not offered for this part, None where it takes neither."""
    c = part["constraints"]
    resolution = None
    if c.get("resolutions"):
        chosen = p.get("resolution") or m["default_resolution"]
        resolution = chosen if chosen in c["resolutions"] else c.get("defaultResolution") or c["resolutions"][0]
    quality = None
    if c.get("qualities"):
        option = next((o for o in m["options"] if o["key"] == "quality"), None)
        chosen = (p.get("options") or {}).get("quality") or (option or {}).get("default")
        quality = chosen if chosen in c["qualities"] else c.get("defaultQuality") or c["qualities"][-1]
    return resolution, quality


def image_price(pricing: dict, resolution: str | None, quality: str | None, images: int = 0) -> float:
    """US dollars for one image from a model's price list: the quality price at the resolution where the model has
    qualities, else the resolution price, else its flat price, plus each input image beyond those included."""
    try:
        if quality and pricing.get("quality"):
            base = pricing["quality"][resolution][quality]
        elif resolution and pricing.get("resolutions"):
            base = pricing["resolutions"][resolution]
        else:
            base = pricing["generation"] if "generation" in pricing else pricing["inpaint"]
    except (KeyError, TypeError):
        raise ProviderError(f"Venice lists no price for {resolution or 'this size'}"
                            f"{' at ' + quality + ' quality' if quality else ''}.") from None
    extra = pricing.get("inputImages") or {}
    return round(base + max(0, images - extra.get("included", 1)) * extra.get("additional", 0), 6)


def _image_payload(m: dict, p: dict, refs: list[str], job_index: int) -> tuple[str, dict]:
    spec = m["venice"]
    prompt = (p.get("prompt") or "").strip()
    if not prompt:
        raise ProviderError(f"{m['label']} needs a prompt.")
    fmt = p.get("format") or m["default_format"]
    if fmt not in FORMATS:
        raise ProviderError(f"{m['label']} does not offer {fmt} output.")
    safe = bool((p.get("options") or {}).get("safe_mode", CONTENT_FILTER["default"]))
    aspect = p.get("aspect") or m["default_aspect"]
    if refs:
        edit = spec.get("edit")
        if not edit:
            raise ProviderError(f"{m['label']} takes no reference images.")
        if len(refs) > m["max_refs"]:
            raise ProviderError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
        allowed = edit["constraints"].get("aspectRatios") or ["auto"]
        if aspect not in allowed:
            raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio with reference images.")
        resolution, quality = _settings(m, p, edit)
        payload = {"modelId": edit["id"], "prompt": prompt, "images": list(refs), "output_format": fmt, "safe_mode": safe}
        if aspect != "auto":   # auto, or no aspect ratio, follows the first image
            payload["aspect_ratio"] = aspect
        if resolution:
            payload["resolution"] = resolution
        if quality:
            payload["quality"] = quality
        return "image/multi-edit", payload
    gen = spec.get("generate")
    if not gen:
        raise ProviderError(f"{m['label']} needs a source image: put one in the first reference slot.")
    c = gen["constraints"]
    if aspect not in m["aspects"]:
        raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio.")
    resolution, quality = _settings(m, p, gen)
    payload = {"model": gen["id"], "prompt": prompt, "format": fmt, "safe_mode": safe, "hide_watermark": True,
               "return_binary": True}
    if c.get("aspectRatios"):
        payload["aspect_ratio"] = aspect
    else:
        payload["width"], payload["height"] = pixel_size(aspect, c.get("widthHeightDivisor") or 8)
    if resolution:
        payload["resolution"] = resolution
    if quality:
        payload["quality"] = quality
    seed = p.get("seed")
    if gen["seed"] and seed not in (None, "", -1, "-1"):
        try:
            payload["seed"] = int(seed) + job_index
        except (TypeError, ValueError):
            raise ProviderError("The seed must be a whole number.") from None
        if not -SEED_LIMIT <= payload["seed"] <= SEED_LIMIT:
            raise ProviderError(f"Venice takes seeds from -{SEED_LIMIT:,} to {SEED_LIMIT:,}.")
    if gen["negative"] and (p.get("negative") or "").strip():
        payload["negative_prompt"] = p["negative"].strip()
    return "image/generate", payload


def _data_uri(value: str) -> str:
    """A first frame as Venice's video queue takes it: a URL, or base64 image data as a data: URL."""
    if value.startswith(("https://", "http://", "data:")):
        return value
    try:
        head = base64.b64decode(value[:64], validate=True)
    except ValueError:
        raise ProviderError("Invalid local reference image.") from None
    mime = ("image/png" if head.startswith(b"\x89PNG\r\n\x1a\n") else
            "image/jpeg" if head.startswith(b"\xff\xd8") else
            "image/webp" if head.startswith(b"RIFF") and head[8:12] == b"WEBP" else None)
    if not mime:
        raise ProviderError("Venice needs a PNG, JPEG or WebP image as the first frame.")
    return f"data:{mime};base64,{value}"


def _video_payload(m: dict, p: dict, refs: list[str]) -> tuple[str, dict]:
    """Text to video without an image; with one, the family's image-to-video model animates it as the first frame."""
    if len(refs) > 1:
        raise ProviderError(f"{m['label']} animates one first-frame image.")
    part = m["venice"]["frames" if refs else "text"]
    c = part["constraints"]
    prompt = (p.get("prompt") or "").strip()
    if not prompt:
        raise ProviderError(f"{m['label']} needs a prompt.")
    allowed = _seconds(c["durations"])
    try:
        wanted = math.ceil(float(p.get("duration")))
    except (TypeError, ValueError, OverflowError):
        wanted = m["default_duration"]
    payload = {"model": part["id"], "prompt": prompt,
               "duration": f"{min(allowed, key=lambda d: (abs(d - wanted), d))}s"}
    if c.get("resolutions"):
        chosen = p.get("resolution") or m["default_resolution"]
        payload["resolution"] = chosen if chosen in c["resolutions"] else _default_resolution(c["resolutions"])
    listed = c.get("aspect_ratios") or []
    if listed:   # Venice requires an aspect ratio from a model that lists them, and refuses one from the others
        aspect = p.get("aspect") or m["default_aspect"]
        if aspect == "auto":
            aspect = next((a for a in listed if a in FOLLOW_FRAME), None) or ("16:9" if "16:9" in listed else listed[0])
        if aspect not in listed:
            raise ProviderError(f"{m['label']} does not offer the {aspect} aspect ratio here.")
        payload["aspect_ratio"] = aspect
    if c.get("audio_configurable"):
        payload["audio"] = bool((p.get("options") or {}).get("audio", AUDIO["default"]))
    if refs:
        payload["image_url"] = _data_uri(refs[0])
    return "video/queue", payload


def build_payload(p: dict, refs: list[str], job_index: int, models: dict) -> tuple[str, dict]:
    """The endpoint and JSON body for one generation. refs are http(s) URLs or base64 image data, which Venice's
    edit endpoint accepts as they are."""
    m = models[p["model"]]
    if m["kind"] == "video":
        return _video_payload(m, p, refs)
    return _image_payload(m, p, refs, job_index)


def _detail(raw: bytes, status: int) -> str:
    try:
        data = json.loads(raw)
    except ValueError:
        return f"HTTP {status}"
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        error = error.get("message")
    return str(error or (data.get("message") if isinstance(data, dict) else None) or f"HTTP {status}")


def _policy_refusal(raw: bytes) -> bool:
    """Whether a failure names Venice's content policy (error type provider_content_policy and the like)."""
    try:
        error = json.loads(raw).get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and "content_policy" in str(error.get("type") or "").lower()


def _error(status: int, raw: bytes, what: str) -> ProviderError:
    detail = _detail(raw, status)
    if status == 401:
        return ProviderError("Venice rejected the API key (HTTP 401).")
    if status == 402:   # no balance left, or the key's own spending limit is reached
        return ProviderError(f"Venice: {detail}")
    if status == 403:   # the key's model privacy setting, or the model is not offered in this region
        return ProviderError(f"Venice refused this model for this API key: {detail}")
    if status == 429:
        return ProviderError("Venice: too many requests at once, or the model is busy. Try again shortly.")
    return ProviderError(f"{what} failed on Venice (HTTP {status}): {detail}", rejected=status in (400, 422))


_results: dict[str, dict] = {}   # request ID -> {"outputs": [[bytes, extension]], "time": when it arrived}
_downloads: dict[str, tuple[str, float]] = {}   # video request ID -> (its download_url, when it was queued)
_next_read: dict[str, float] = {}   # video request ID -> when its status may be read again
_results_lock = threading.Lock()
VIDEO_READ_EVERY = 10   # seconds between status reads of one video: Venice allows 120 reads a minute per account
VIDEO_BUSY_WAIT = 30    # seconds before reading again after Venice answers that it is busy
KEEP_DOWNLOAD_URLS = 24 * 3600   # how long Venice keeps a video's download_url valid
_QUEUE_ID = re.compile(r"[A-Za-z0-9-]{8,80}")


def _extension(content_type: str | None, blob: bytes) -> str:
    """The file extension for an image Venice returned. Some models pass the maker's bytes through unchanged, so the
    bytes decide when they disagree with the requested format."""
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if blob.startswith(b"\xff\xd8"):
        return ".jpg"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return ".webp"
    return {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
        (content_type or "").split(";")[0].strip().lower(), ".png")


def _keep(rid: str, outputs: list, now: float) -> None:
    """Hold a result for the download step, dropping any that nobody downloaded within KEEP_RESULTS."""
    with _results_lock:
        for old in [r for r, entry in _results.items() if now - entry["time"] > KEEP_RESULTS]:
            del _results[old]
        _results[rid] = {"outputs": outputs, "time": now}


def submit(http, base: str, path: str, payload: dict, key: str) -> str:
    """Make one image and keep it for the download step, or queue one video; returns the ID poll reports it under."""
    if path == "video/queue":
        return _queue_video(http, base, payload, key)
    headers: dict = {}
    status, raw = http("POST", f"{base}/{path}", key=key, body=payload, timeout=IMAGE_TIMEOUT, response_headers=headers)
    if status != 200:
        raise _error(status, raw, "Image generation" if path == "image/generate" else "Image edit")
    if headers.get("x-venice-is-content-violation") == "true":   # a 200 with a placeholder image, not charged
        raise ProviderError("Venice blocked this image under its content policy.", rejected=True)
    rid = "image-" + uuid.uuid4().hex
    _keep(rid, [[raw, _extension(headers.get("content-type"), raw)]], time.time())
    return rid


def _queue_video(http, base: str, payload: dict, key: str) -> str:
    """Queue one video (Venice charges here and refunds a failed one); its ID names the model and the queue entry."""
    status, raw = http("POST", f"{base}/video/queue", key=key, body=payload, timeout=120)
    if status != 200:
        raise _error(status, raw, "Video generation")
    try:
        data = json.loads(raw)
        queue_id = data["queue_id"]
    except (ValueError, KeyError, TypeError):
        raise ProviderError("Venice queued the video but returned no queue ID.") from None
    if not isinstance(queue_id, str) or not _QUEUE_ID.fullmatch(queue_id):
        raise ProviderError("Venice returned an invalid video queue ID.")
    rid, url, now = f"video:{payload['model']}:{queue_id}", data.get("download_url"), time.time()
    with _results_lock:
        for old in [r for r, (_, t) in _downloads.items() if now - t > KEEP_DOWNLOAD_URLS]:
            del _downloads[old]
        if isinstance(url, str) and url.startswith("https://"):   # these models answer retrieve with a status only
            _downloads[rid] = (url, now)
    return rid


def _retrieve(http, base: str, rid: str, key: str, timeout: float, headers: dict) -> tuple[int, bytes]:
    _, model, queue_id = rid.split(":", 2)
    return http("POST", f"{base}/video/retrieve", key=key, body={"model": model, "queue_id": queue_id},
                timeout=timeout, response_headers=headers)


def _is_video(content_type: str | None, blob: bytes) -> bool:
    return (content_type or "").lower().startswith("video/") or blob[4:8] == b"ftyp"


def _poll_video(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    now = time.time()
    with _results_lock:
        if now < _next_read.get(rid, 0):
            return "running", []
        _next_read[rid] = now + VIDEO_READ_EVERY
    headers: dict = {}
    status, raw = _retrieve(http, base, rid, key, 900, headers)
    if status in (429, 502, 503):   # busy, or the finished video could not be fetched yet: read again later
        with _results_lock:
            _next_read[rid] = now + VIDEO_BUSY_WAIT
        return "running", []
    if status == 200 and _is_video(headers.get("content-type"), raw):
        _keep(rid, [[raw, ".mp4"]], now)
        with _results_lock:
            _next_read.pop(rid, None)
        return "completed", [f"{OUTPUT_PREFIX}{rid}/0.mp4"]
    if status != 200:   # a failure Venice records on the job (refunded where it says so): reading again replays it
        with _results_lock:
            _next_read.pop(rid, None)
        error = _error(status, raw, "Video generation")
        if error.rejected or (status not in (401, 402, 403, 429) and _policy_refusal(raw)):
            raise ProviderError(str(error), rejected=True)
        raise ProviderError(str(error), resubmit=status in (404, 500))
    try:
        state = json.loads(raw).get("status")
    except (ValueError, AttributeError):
        raise ProviderError("Venice returned an unreadable video status.") from None
    if state != "COMPLETED":   # PROCESSING, with Venice's estimate of the time left
        return "running", []
    with _results_lock:
        url = _downloads.get(rid, (None, 0))[0]
        _next_read.pop(rid, None)
    if not url:
        raise ProviderError("Venice finished this video, but Mondocraft restarted and lost its download link.")
    return "completed", [url]


def poll(http, base: str, rid: str, key: str) -> tuple[str, list[str]]:
    if rid.startswith("video:"):
        return _poll_video(http, base, rid, key)
    with _results_lock:
        entry = _results.get(rid)
    if entry is None:
        raise ProviderError("This Venice image is no longer held by Mondocraft. Retry generates it again.", resubmit=True)
    return "completed", [f"{OUTPUT_PREFIX}{rid}/{i}{ext}" for i, (_, ext) in enumerate(entry["outputs"])]


def fetch_output(http, base: str, url: str, key: str, timeout: float = 300) -> tuple[int, bytes]:
    """The bytes of one result. An image held here stays until KEEP_RESULTS has passed, so a download that could not
    be saved can be retried. A video is handed over once; after that it is read from Venice again, which keeps it for
    a day."""
    if not url.startswith(OUTPUT_PREFIX):
        return http("GET", url, timeout=timeout)   # a hosted download carries no API key
    rid, _, name = url[len(OUTPUT_PREFIX):].partition("/")
    with _results_lock:
        entry = _results.get(rid)
        outputs = entry["outputs"] if entry else []
        index = int(Path(name).stem) if Path(name).stem.isdigit() else -1
        blob = outputs[index][0] if 0 <= index < len(outputs) else None
        if blob is not None and rid.startswith("video:"):   # Venice keeps the video: no need to hold it here too
            outputs[index][0] = None
            if all(output[0] is None for output in outputs):
                del _results[rid]
    if blob is not None:
        return 200, blob
    if rid.startswith("video:"):
        headers: dict = {}
        status, raw = _retrieve(http, base, rid, key, timeout, headers)
        return (404, raw) if status == 200 and not _is_video(headers.get("content-type"), raw) else (status, raw)
    raise ProviderError("This Venice image is no longer held by Mondocraft. Retry generates it again.", resubmit=True)


# ---- prices, balance and new models -------------------------------------------------------------------------
MODEL_LIST_MAX_AGE = 86400  # seconds a read of Venice's model list (its prices) is reused
MODEL_LIST_RETRY = 600      # seconds before a failed read is tried again; quotes use the catalog's prices meanwhile
_model_list: dict = {"fetched": 0.0, "models": {}}
_model_list_lock = threading.Lock()


def _read_model_list(http, base: str) -> dict[str, dict]:
    """Venice's public model list by model ID. A free read: no key, nothing generated. Compressed, the hourly read is
    about 40 KB instead of 450 KB."""
    status, raw = http("GET", f"{base}/models?type=all", headers={"Accept-Encoding": "gzip"}, timeout=30)
    try:
        data = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)["data"]
    except (ValueError, KeyError, TypeError, OSError, EOFError):
        raise ProviderError(f"Venice's model list returned no models (HTTP {status}).") from None
    models = {m["id"]: m for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)}
    with _model_list_lock:
        _model_list.update(fetched=time.time(), models=models)
    return models


def _usd(value):
    if isinstance(value, dict) and "usd" in value:
        return value["usd"]
    return {k: _usd(v) for k, v in value.items()} if isinstance(value, dict) else value


def _pricing(http, base: str, part: dict) -> dict:
    """A model's current price list: from a model list read within the last day (read again when older), or the
    catalog's when Venice cannot be reached."""
    with _model_list_lock:
        fresh = time.time() - _model_list["fetched"] < MODEL_LIST_MAX_AGE
        models = _model_list["models"]
    if not fresh:
        try:
            models = _read_model_list(http, base)
        except Exception:
            with _model_list_lock:
                _model_list["fetched"] = time.time() - MODEL_LIST_MAX_AGE + MODEL_LIST_RETRY
            return part["pricing"]
    listed = (models.get(part["id"]) or {}).get("model_spec", {}).get("pricing")
    return {k: _usd(v) for k, v in listed.items() if k != "upscale"} if listed else part["pricing"]


def _image_parts() -> set[str]:
    """The Venice model IDs behind the image models offered: each generate and edit model."""
    return {part["id"] for m in MODELS.values() if m["kind"] == "image"
            for part in (m["venice"].get("generate"), m["venice"].get("edit")) if part}


def price_lists() -> dict[str, dict]:
    """The price list of each image model offered, in US dollars, from the latest read of the model list. The daily
    price check saves it with the other prices, so a restart can quote without reading the list again."""
    wanted = _image_parts()
    with _model_list_lock:
        models = _model_list["models"]
    return {i: {k: _usd(v) for k, v in pricing.items() if k != "upscale"} for i in wanted
            if isinstance(pricing := (models.get(i) or {}).get("model_spec", {}).get("pricing"), dict)}


def remember_prices(prices: dict, fetched: float, lists: dict | None = None) -> None:
    """Seed the price lists from those an earlier run's daily check saved (`lists`, from price_lists), so a restart
    does not read the model list again. The default-settings `prices` the server also passes are already in `lists`."""
    if not isinstance(lists, dict) or not lists:
        return
    models = {i: {"id": i, "model_spec": {"pricing": p}} for i, p in lists.items()
              if isinstance(i, str) and isinstance(p, dict)}
    with _model_list_lock:
        if _model_list["fetched"] < fetched and models:
            _model_list.update(fetched=float(fetched), models=models)


QUOTE_MAX_AGE = 86400  # seconds a video quote is reused for the same settings: the day's price, as for images
_quotes: dict[str, tuple[float, float]] = {}   # quote request body -> (US dollars, when quoted)
_quotes_lock = threading.Lock()


def _video_quote(http, base: str, key: str, body: dict) -> float:
    """Venice's price for one video with these settings, from POST /video/quote: free, nothing is queued."""
    cache, now = json.dumps(body, sort_keys=True), time.time()
    with _quotes_lock:
        cached = _quotes.get(cache)
    if cached and now - cached[1] < QUOTE_MAX_AGE:
        return cached[0]
    status, raw = http("POST", f"{base}/video/quote", key=key, body=body, timeout=30)
    if status != 200:
        raise _error(status, raw, "The price quote")
    try:
        usd = float(json.loads(raw)["quote"])
    except (ValueError, KeyError, TypeError):
        raise ProviderError("Venice's price quote returned no price.") from None
    if not math.isfinite(usd) or usd < 0:
        raise ProviderError("Venice's price quote returned an unusable price.")
    with _quotes_lock:
        _quotes[cache] = (usd, now)
    return usd


def estimate_cost(http, base: str, key: str, m: dict, p: dict, n_refs: int, count: int) -> dict:
    if n_refs < 0 or n_refs > m["max_refs"]:
        raise ValueError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    if m["kind"] == "video":
        _, payload = _video_payload(m, dict(p, prompt="Price quote"), ["https://example.com/frame.png"] * n_refs)
        unit = _video_quote(http, base, key, {k: payload[k] for k in ("model", "duration", "resolution",
                                                                       "aspect_ratio", "audio") if k in payload})
        seconds = int(payload["duration"][:-1])
        return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                    total_after_discount_usd=round(unit * count, 6), seconds=seconds,
                    per_second_usd=round(unit / seconds, 6), note="Venice price quote for the selected settings.")
    if m["needs_image"] and not n_refs:
        raise ValueError(f"Add a source image in reference slot 1 to see the price for {m['label']}.")
    part = m["venice"]["edit"] if n_refs else m["venice"]["generate"]
    resolution, quality = _settings(m, p, part)
    unit = image_price(_pricing(http, base, part), resolution, quality, n_refs)
    return dict(unit_list_usd=unit, count=count, total_list_usd=round(unit * count, 6), discount_pct=0,
                total_after_discount_usd=round(unit * count, 6), note="Venice list price for the selected settings.")


def live_unit_prices(http, base: str, key: str, endpoints) -> dict[str, tuple[float, str]]:
    """Each image model's current price at its default settings, from one read of the model list, for the daily
    price-drop check."""
    wanted, models = set(endpoints), _read_model_list(http, base)
    found = {}
    for m in MODELS.values():
        if m["kind"] != "image":   # video prices come from a quote per request
            continue
        part = m["venice"].get("generate") or m["venice"]["edit"]
        listed = (models.get(part["id"]) or {}).get("model_spec", {}).get("pricing")
        if part["id"] not in wanted or not listed:
            continue
        p = dict(resolution=m["default_resolution"], options={})
        resolution, quality = _settings(m, p, part)
        try:
            pricing = {k: _usd(v) for k, v in listed.items() if k != "upscale"}
            found[part["id"]] = (image_price(pricing, resolution, quality, 0 if "generate" in m["venice"] else 1), "image")
        except ProviderError:
            continue
    return found


def account_balance(http, base: str, key: str) -> float:
    """What the key can spend now, in US dollars: its USD, DIEM and bundled credit balances together (a DIEM pays for
    a dollar of API use). GET /api_keys/rate_limits answers for every key type; /billing/balance needs an admin key."""
    status, raw = http("GET", f"{base}/api_keys/rate_limits", key=key, timeout=15)
    if status != 200:
        raise _error(status, raw, "Balance check")
    try:
        balances = json.loads(raw)["data"]["balances"]
    except (ValueError, KeyError, TypeError):
        raise ProviderError("Venice's balance check returned an invalid response.") from None
    amounts = [v for v in (balances or {}).values() if type(v) in (int, float) and math.isfinite(v)]
    if not amounts:
        raise ProviderError("Venice's balance check returned no usable amount.")
    return float(sum(amounts))


NEW_MODEL_TYPES = {"image": "image", "inpaint": "image", "video": "video"}   # Venice's types Mondocraft makes


def recent_models(http, base: str, key: str) -> list[dict]:
    """Venice's image and video models, newest first, one per name: a model's text, image and reference variants share
    a name, so a release is announced once. Each is {id, name, type, date, provider}."""
    out, seen = [], set()
    for m in sorted(_read_model_list(http, base).values(), key=lambda m: -(m.get("created") or 0)):
        kind = NEW_MODEL_TYPES.get(m.get("type"))
        name = str((m.get("model_spec") or {}).get("name") or m["id"])
        if not kind or (kind, name) in seen or not isinstance(m.get("created"), (int, float)):
            continue
        seen.add((kind, name))
        out.append({"id": m["id"], "name": name, "type": kind, "provider": KEY_NAME,
                    "date": datetime.fromtimestamp(m["created"], timezone.utc).date().isoformat()})
    return out

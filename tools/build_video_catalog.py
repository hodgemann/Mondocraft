"""Build the checked-in video catalog from a saved WaveSpeed GET /api/v3/models response.

Usage: python3 tools/build_video_catalog.py /tmp/mondocraft-video-catalog.json
This does not submit generations or make network requests.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Every endpoint WaveSpeed has for a family is offered as a mode: video-edit (Edit video), video-extend (Extend
# video), motion-control and talking-avatar, besides text, frames and references. Grok Imagine names its edit
# endpoint differently.
MODES = (("text", "text-to-video"), ("frames", "image-to-video"), ("refs", "reference-to-video"),
         ("edit", "video-edit"), ("extend", "video-extend"), ("motion", "motion-control"), ("avatar", "talking-avatar"))
EDIT_PART = {"grok": "edit-video"}
# Families with a start-end-to-video endpoint: the first and last frames fill two frames slots (the
# "frames_last" endpoint; the page switches to it when two or more images are in the slots).
FRAMES_LAST = {"veo31-lite", "vidu-q4"}
# Extra (mode, endpoint suffix) pairs for families with an endpoint that is not one of MODES. Vidu Q4's
# video-reference-edit generates a new video guided by the image slots plus video references; it is
# offered as the "ref_edit" mode.
EXTRA_ENDPOINTS = {"vidu-q4": (("ref_edit", "video-reference-edit"),)}
# Fields WaveSpeed documents for an endpoint but leaves out of its machine-readable schema; added when absent.
# MAGI-2 seed: the 2026-12-07 schema dropped it from text, frames and refs, while WaveSpeed's MAGI-2 docs and model
# pages still list "seed | No | Integer from 0 to 2147483647. Omit for a random seed." (checked 2026-12-07).
DOCUMENTED_FIELDS = {"magi-2": {mode: {"seed": {"type": "integer", "minimum": 0, "maximum": 2147483647}}
                                for mode in ("text", "frames", "refs")}}
# The original flagship video models: shown in the model menu by default.
DEFAULT_VISIBLE = {"seedance25", "seedance20", "kling4", "wan3"}

# One menu entry per family. The chosen tier is explicit where WaveSpeed has several.
FAMILIES = {
    # Seedance 2.6 (maker release 2026-12-18): all seven endpoints, the same fields as 2.5 but 720p to 4K (no 480p).
    "seedance26": ("Seedance 2.6", "bytedance/seedance-2.6", ""),
    "seedance25": ("Seedance 2.5", "bytedance/seedance-2.5", ""),
    "seedance20": ("Seedance 2.0", "bytedance/seedance-2.0", ""),
    "kling4": ("Kling 4.0", "kwaivgi/kling-v4.0", ""),
    "wan3": ("Wan 3.0", "alibaba/wan-3.0", ""),
    "seedance25-turbo": ("Seedance 2.5 Turbo", "bytedance/seedance-2.5", "-turbo"),
    "seedance20-turbo": ("Seedance 2.0 Turbo", "bytedance/seedance-2.0", "-turbo"),
    "seedance20-mini": ("Seedance 2.0 Mini", "bytedance/seedance-2.0-mini", ""),
    "minimax-h3-video": ("MiniMax H3", "wavespeed-ai/minimax-h3", ""),
    "minimax-h3-2k": ("MiniMax H3 2K", "minimax/h3", ""),   # MiniMax's own hosted H3, up to 2K
    "wan3-prime": ("WAN 3.0 Prime", "alibaba/wan-3.0-prime", ""),
    "happywan": ("HappyWan", "alibaba/happywan", ""),
    "happywan-prime": ("HappyWan Prime", "alibaba/happywan-prime", ""),
    "kling4-flash": ("Kling 4.0 Flash", "kwaivgi/kling-v4.0-flash", ""),
    # Kling 4.5 Preview (maker launch 2026-12-14): text-to-video and image-to-video only. Image-to-video takes a
    # first frame and an optional last frame, and the clip follows that frame. No reference, edit, extend or draft
    # endpoint is published. Schemas from the model pages read 2026-12-14.
    "kling45": ("Kling 4.5 Preview", "kwaivgi/kling-v4.5-preview", ""),
    "kling3": ("Kling 3.0", "kwaivgi/kling-v3.0-pro", ""),
    "kling3-turbo": ("Kling 3.0 Turbo", "kwaivgi/kling-v3-turbo-pro", ""),
    "kling-o3": ("Kling O3", "kwaivgi/kling-video-o3-pro", ""),
    "wan27-video": ("WAN 2.7", "alibaba/wan-2.7", ""),
    "wan26-video": ("WAN 2.6", "alibaba/wan-2.6", ""),
    "wan25-video": ("WAN 2.5", "alibaba/wan-2.5", ""),
    "happyhorse11": ("Happy Horse 1.1", "alibaba/happyhorse-1.1", ""),
    "happyhorse10": ("Happy Horse 1.0", "alibaba/happyhorse-1.0", ""),
    "kling26": ("Kling 2.6", "kwaivgi/kling-v2.6-pro", ""),
    "gemini-omni12": ("Gemini Omni 1.2 Flash", "google/gemini-omni-1.2-flash", ""),
    "gemini-omni11": ("Gemini Omni 1.1 Flash", "google/gemini-omni-1.1-flash", ""),
    "veo31": ("Veo 3.1", "google/veo3.1", ""),
    "veo31-lite": ("Veo 3.1 Lite", "google/veo3.1-lite", ""),
    "vidu-q4": ("Vidu Q4", "vidu/q4", ""),
    "vidu-q3": ("Vidu Q3", "vidu/q3", ""),
    "hailuo23": ("Hailuo 2.3", "minimax/hailuo-2.3", "-standard"),
    "grok15": ("Grok Imagine 1.5", "x-ai/grok-imagine-video-v1.5", ""),
    "grok": ("Grok Imagine", "x-ai/grok-imagine-video", ""),
    # Spicy (less filtered) image-to-video endpoints, shown in the Spicy menu group.
    "minimax-h3-spicy": ("MiniMax H3 Spicy", "wavespeed-ai/minimax-h3", "-spicy"),
    "wan27-spicy": ("Wan 2.7 Spicy", "alibaba/wan-2.7", "-spicy"),
    "wan26-spicy": ("Wan 2.6 Spicy", "alibaba/wan-2.6", "-spicy"),
    # HappyWan Spicy (WaveSpeed catalog 2026-12-16): image-to-video only, first frame plus an optional last frame.
    "happywan-prime-spicy": ("HappyWan Prime Spicy", "alibaba/happywan-prime", "-spicy"),
    "happywan-spicy": ("HappyWan Spicy", "alibaba/happywan", "-spicy"),
    "magi-2": ("MAGI-2", "sand-ai/magi-2", ""),
    # PixVerse V7 (maker launch 2026-12-15): text-to-video, image-to-video and reference-to-video. Reference
    # images are objects ({image, ref_name}), not URL strings. No video-edit, extend, motion or avatar endpoint.
    "pixverse-v7": ("PixVerse V7", "pixverse/pixverse-v7", ""),
    # Black Forest Labs' FLUX 3.1 Video (GA 2026-12-09): text-to-video, image-to-video, reference-to-video and
    # video-edit endpoints. No video-extend, motion-control or talking-avatar endpoints exist for this family.
    "flux31-video": ("FLUX 3.1 Video", "black-forest-labs/flux-3.1-video", ""),
    # Meta Muse Video 2 (maker launch 2026-12-16): text-to-video, image-to-video (one first frame), reference-to-video,
    # video-edit and video-extend. Output is always 720p, so no endpoint has a resolution field. WaveSpeed's limits
    # match Meta's own (https://dev.meta.ai/docs/muse-video): 4-30 seconds, 20 reference images, 5 audio clips.
    "muse-video2": ("Muse Video 2", "meta/muse-video-2", ""),
    **{f"copycat-{format}": (f"Copycat {format.title()}", "wavespeed-ai/copycat", "")
       for format in ("ranking", "podcast", "interview", "talking")},
}


def fields_of(schema):
    """One endpoint's request-schema properties in the catalog shape, keeping only the documented keys."""
    keys = ("type", "enum", "minimum", "maximum", "minItems", "maxItems", "default", "maxLength")
    fields = {}
    for name, prop in schema["properties"].items():
        fields[name] = {k: prop[k] for k in keys if k in prop}
        items = prop.get("items") or {}
        if items.get("type"):
            fields[name]["items_type"] = items["type"]
        if items.get("type") == "object" and "image" in (items.get("properties") or {}):
            # PixVerse V7 reference images: each item is {image, ref_name?, type?}, not a URL string.
            fields[name]["object_url"] = "image"
        if "maxLength" in items:
            fields[name]["item_max_length"] = items["maxLength"]
    return fields


def main(path):
    catalog = {item["model_id"]: item for item in json.loads(Path(path).read_text())["data"]}
    result = {}
    for key, (label, base, suffix) in FAMILIES.items():
        endpoints = {}
        for mode, part in MODES:
            if key.startswith("copycat-"):
                if mode != "text":
                    continue
                part = key.removeprefix("copycat-")
            endpoint = base + "/" + ("t2v" if key == "hailuo23" and mode == "text" else
                                      "i2v" if key == "hailuo23" and mode == "frames" else
                                      EDIT_PART.get(key, part) if mode == "edit" else part) + suffix
            if endpoint not in catalog:
                continue
            schema = catalog[endpoint]["api_schema"]["api_schemas"][0]["request_schema"]
            fields = fields_of(schema)
            for name, prop in DOCUMENTED_FIELDS.get(key, {}).get(mode, {}).items():
                fields.setdefault(name, prop)
            endpoints[mode] = {"id": endpoint, "fields": fields, "required": schema.get("required", [])}
        if key in FRAMES_LAST:
            endpoint = base + "/start-end-to-video"
            schema = catalog[endpoint]["api_schema"]["api_schemas"][0]["request_schema"]
            endpoints["frames_last"] = {"id": endpoint, "fields": fields_of(schema),
                                        "required": schema.get("required", [])}
        for mode, part in EXTRA_ENDPOINTS.get(key, ()):
            endpoint = base + "/" + part
            if endpoint not in catalog:
                continue
            schema = catalog[endpoint]["api_schema"]["api_schemas"][0]["request_schema"]
            endpoints[mode] = {"id": endpoint, "fields": fields_of(schema), "required": schema.get("required", [])}
        if not endpoints:
            raise ValueError(f"No endpoints for {label}")
        result[key] = {"label": label, "endpoints": endpoints, **({"spicy": True} if suffix == "-spicy" else {}),
                       **({"default_visible": True} if key in DEFAULT_VISIBLE else {}),
                       **({"explicit_modes": True} if key in ("magi-2", "pixverse-v7", "kling45") else {})}
    dest = ROOT / "providers" / "video_catalog.json"
    dest.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(result)} video families to {dest}")


if __name__ == "__main__":
    main(sys.argv[1])

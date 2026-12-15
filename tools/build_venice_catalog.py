"""Build the checked-in Venice catalog from a saved Venice GET /api/v1/models?type=all response.

Usage:
    curl -s 'https://api.venice.ai/api/v1/models?type=all' -o /tmp/venice-models.json
    python3 tools/build_venice_catalog.py /tmp/venice-models.json
The model list is public, so saving it needs no key. This does not submit generations or make network requests.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "providers" / "venice_catalog.json"

# Image models offered, by Venice model ID. Each one edits with reference images through the inpaint model of the
# same ID plus "-edit" when Venice has one.
IMAGE_MODELS = ("nano-banana-3", "nano-banana-pro", "gpt-image-2", "flux-3-1-image", "flux-3-1-image-fast",
                "seedream-v5-5", "seedream-v5-pro", "qwen-image-3-pro", "ideogram-v4-6", "grok-imagine-image-2-0",
                "z-image-turbo", "chroma", "lustify-v8", "hunyuan-image-v3")
# Edit models with no text-to-image model of their own: offered as edit-only entries that need a source image.
EDIT_ONLY_MODELS = ("qwen-edit-uncensored", "firered-image-edit")
# The model list does not say which models use these request fields. Seed has no effect on the first set, and only
# the second set reads negative_prompt (Venice, 2026-12-15); elsewhere both are accepted and ignored.
IGNORES_SEED = {"gpt-image-2", "nano-banana-pro", "seedream-v5-5", "seedream-v5-pro", "grok-imagine-image-2-0"}
NEGATIVE_PROMPT = {"lustify-v8", "qwen-image-3-pro"}
# Video families offered, as the shared start of their Venice model IDs and the ending some families add: each family
# is one picker entry made of its text-to-video and image-to-video models (kling-v4-text-to-video and
# kling-v4-image-to-video; seedance-2-5-text-to-video-basic and seedance-2-5-image-to-video-basic).
VIDEO_FAMILIES = (("kling-v4", ""), ("seedance-2-5", "-basic"), ("wan-3-0", ""), ("flux-3-1", ""),
                  ("minimax-h3-max", ""), ("grok-imagine-1-5", "-private"), ("grok-imagine-1-5-lite", ""),
                  ("veo3.1-fast", ""), ("longcat-distilled", ""), ("happywan", ""), ("gemini-omni-flash-1-1", ""),
                  ("pixverse-c1", ""))
VIDEO_TASKS = (("text", "text-to-video"), ("frames", "image-to-video"))
# The constraints the adapter reads; the rest of each entry (prompt limits, step counts) is left out.
IMAGE_CONSTRAINTS = ("aspectRatios", "defaultAspectRatio", "resolutions", "defaultResolution", "qualities",
                     "defaultQuality", "widthHeightDivisor", "maxInputImages", "combineImages")
VIDEO_CONSTRAINTS = ("aspect_ratios", "resolutions", "durations", "audio_configurable")


def usd(value):
    """Venice lists each price as {"usd": x, "diem": x}; keep the US dollar amount, whatever the nesting."""
    if isinstance(value, dict) and "usd" in value:
        return value["usd"]
    return {k: usd(v) for k, v in value.items()} if isinstance(value, dict) else value


def entry(model, constraints=IMAGE_CONSTRAINTS):
    """The parts of one /models entry the adapter uses: ID, release date, privacy, constraints and, for images,
    prices (Venice quotes each video separately)."""
    spec = model["model_spec"]
    out = {"id": model["id"],
           "created": datetime.fromtimestamp(model["created"], timezone.utc).date().isoformat(),
           "privacy": spec.get("privacy"),
           "constraints": {k: v for k, v in spec["constraints"].items() if k in constraints}}
    if "pricing" in spec:
        out["pricing"] = {k: usd(v) for k, v in spec["pricing"].items() if k != "upscale"}
    return out


def image_catalog(models):
    """{Mondocraft key: {label, generate, edit}} for the chosen image models; a missing model stops the build."""
    by_type = {}
    for m in models:
        by_type.setdefault(m["type"], {})[m["id"]] = m
    images, edits = by_type.get("image", {}), by_type.get("inpaint", {})
    out = {}
    for model_id in IMAGE_MODELS:
        if model_id not in images:
            raise ValueError(f"Venice no longer lists the image model {model_id}")
        generate = entry(images[model_id])
        generate.update(seed=model_id not in IGNORES_SEED, negative=model_id in NEGATIVE_PROMPT)
        family = {"label": images[model_id]["model_spec"]["name"], "generate": generate}
        if model_id + "-edit" in edits:
            family["edit"] = entry(edits[model_id + "-edit"])
        out["venice-" + model_id] = family
    for model_id in EDIT_ONLY_MODELS:
        if model_id not in edits:
            raise ValueError(f"Venice no longer lists the edit model {model_id}")
        out["venice-" + model_id] = {"label": edits[model_id]["model_spec"]["name"], "edit": entry(edits[model_id])}
    return out


def video_catalog(models):
    """{Mondocraft key: {label, text, frames}} for the chosen video families; a missing model stops the build."""
    videos = {m["id"]: m for m in models if m["type"] == "video"}
    out = {}
    for family, ending in VIDEO_FAMILIES:
        entries = {}
        for mode, task in VIDEO_TASKS:
            model_id = f"{family}-{task}{ending}"
            if model_id not in videos:
                raise ValueError(f"Venice no longer lists the video model {model_id}")
            entries[mode] = entry(videos[model_id], VIDEO_CONSTRAINTS)
        out["venice-" + family] = {"label": videos[entries["text"]["id"]]["model_spec"]["name"], **entries}
    return out


def main(path):
    models = json.loads(Path(path).read_text())["data"]
    result = {"image": image_catalog(models), "video": video_catalog(models)}
    DEST.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"Wrote {len(result['image'])} image models and {len(result['video'])} video families to {DEST}")


if __name__ == "__main__":
    main(sys.argv[1])

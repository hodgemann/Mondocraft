#!/usr/bin/env python3
"""mondocraft MCP server (stdio, JSON-RPC 2.0, standard library only).

Lets an AI agent use the same engine as the browser GUI: list models, price a job, generate images and videos,
look at recent results, and "remix" (reopen a past generation's settings, tweak them, and optionally feed a
generated image back in as a reference).

Register with Claude Code:
    claude mcp add mondocraft -- python3 /path/to/mondocraft/mcp_server.py

Generation SPENDS MONEY on the user's WaveSpeed account, so `mondocraft_generate` and `mondocraft_remix` require an
explicit `max_cost_usd` consent cap and refuse to run if the list-price estimate exceeds it. Nothing is ever
retried automatically. The API key comes from the 'Remember on this machine' copy made in the GUI's Options
panel (or the WAVESPEED_API_KEY environment variable). Images land in the GUI's download folder and in
history.jsonl; a running GUI shows them after its next restart.
"""
from __future__ import annotations

import json
import math
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as wc  # noqa: E402  (the same engine the GUI uses)

SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")  # protocol versions we speak, newest first
WAIT_DEFAULT = 900

GEN_PROPS = {
    "model": {"type": "string", "description": "Model id from mondocraft_list_models."},
    "prompt": {"type": "string", "description": "Name reference images as @image 1, @image 2, ... in reference_images order, for every model. Mondocraft sends them in the model's own wording."},
    "aspect": {"type": "string", "description": "e.g. '5:4'. Default is the model's default."},
    "resolution": {"type": "string", "description": "e.g. '1k', '2k' for images, '720p', '1080p', '4k' for video. Default is the model's default."},
    "duration": {"type": "integer", "description": "Video or music: seconds of output (range per model in mondocraft_list_models). Video is billed per second; a song uses its own duration range."},
    "ref_mode": {"type": "string", "enum": ["text", "frames", "refs", "edit", "extend", "motion", "avatar", "draft"], "description": "Video only. 'text' selects the text-to-video endpoint when listed. 'frames' uses the first and optional last frame (Kling also takes middle keyframes); 'refs' uses references for characters, products or style. MAGI-2 uses 'text' by default and accepts videos and audios as URL arrays in api_inputs in 'refs' mode. PixVerse V7 on fal does the same in 'refs' mode and needs at least one image or video; it names them image1, video1 and audio1. Other models default to 'refs' where offered. Source modes, only on models listing them in ref_modes: 'edit' edits a source video, 'extend' continues one, 'motion' applies its motion, each with the video as api_inputs.video (a public URL); 'avatar' animates the image in reference_images[0] to api_inputs.audio (a public URL). 'draft' finishes a Kling 4.5 480p result at 1080p and sends only api_inputs.draft_id. image_limits_by_mode gives the reference image counts."},
    "format": {"type": "string", "description": "png/jpeg/webp where the model supports it."},
    "options": {"type": "object", "description": "Model-specific options, e.g. {\"quality\": \"low\"} for gpt2."},
    "api_inputs": {"type": "object", "description": "Additional endpoint inputs for catalog video models. Video Merger takes videos (ordered public URL list) and optional audio (public URL)."},
    "seed": {"type": "integer", "description": "For models that take a seed. Each extra generation uses seed+1, +2…"},
    "count": {"type": "integer", "description": "Generations in this batch. Default 1. The GUI picker limit does not cap MCP batches; Sequential accepts up to 15 images in one request."},
    "reference_images": {"type": "array", "items": {"type": "string"},
                         "description": "Reference images: https URLs, or file paths of images mondocraft itself generated (see mondocraft_list_recent)."},
    "save_prompt": {"type": "boolean", "description": "Also add the prompt to the master saved-prompts file."},
    "max_cost_usd": {"type": "number", "description": "REQUIRED consent cap in USD. The call is refused if the list-price estimate exceeds it."},
    "wait_seconds": {"type": "integer", "description": f"How long to wait for results (default {WAIT_DEFAULT}). On timeout the batch id is returned; poll mondocraft_get_batch."},
}

TOOLS = [
    ("mondocraft_status", "Is the WaveSpeed key available, and where do downloads go?", {}, []),
    ("mondocraft_list_models", "Models with their controls, prices, discounts and max_count for the GUI picker.", {}, []),
    ("mondocraft_estimate_cost", "Price a job without spending anything. Returns list price, the user's current discount and the discounted figure.",
     {k: GEN_PROPS[k] for k in ("model", "aspect", "resolution", "format", "options", "api_inputs", "count", "duration", "ref_mode")} | {"reference_count": {"type": "integer"}}, ["model"]),
    ("mondocraft_generate", "Generate images, videos or songs (SPENDS MONEY). Blocks until the files are saved, then returns their paths.",
     GEN_PROPS, ["model", "max_cost_usd"]),
    ("mondocraft_list_recent", "Recent generations (newest first) with batch id, prompt, model and saved image paths.",
     {"limit": {"type": "integer"}}, []),
    ("mondocraft_get_batch", "Status, errors and image paths of one batch.", {"batch_id": {"type": "string"}}, ["batch_id"]),
    ("mondocraft_get_draft", "REOPEN SETTINGS: the full settings (model, prompt, aspect, resolution, options, seed, count, reference URLs) of a past generation, ready to tweak and pass to mondocraft_generate.",
     {"batch_id": {"type": "string"}}, ["batch_id"]),
    ("mondocraft_remix", "REMIX (SPENDS MONEY): regenerate a past batch with changes. Starts from the batch's saved settings, applies `overrides` (any mondocraft_generate field), and can add images as references: `add_reference_images`, and/or `use_result_as_reference` to feed that batch's first result back in.",
     {"batch_id": {"type": "string"}, "overrides": {"type": "object"},
      "add_reference_images": {"type": "array", "items": {"type": "string"}},
      "use_result_as_reference": {"type": "boolean"},
      "max_cost_usd": GEN_PROPS["max_cost_usd"], "wait_seconds": GEN_PROPS["wait_seconds"]},
     ["batch_id", "max_cost_usd"]),
    ("mondocraft_list_prompts", "The master saved-prompts list (most recently used first). Image, video and music prompts are kept apart: pass kind to get only one.",
     {"kind": {"type": "string", "enum": ["image", "video", "audio"]}}, []),
    ("mondocraft_save_prompt", "Add a prompt to the master saved-prompts file (duplicates are merged). It is filed as an image, video or music prompt by `model`.",
     {"prompt": {"type": "string"}, "model": {"type": "string"}}, ["prompt"]),
]


class ToolError(Exception):
    pass


def _model(a: dict) -> dict:
    m = wc.MODELS.get(a.get("model"))
    if not m:
        raise ToolError(f"Unknown model '{a.get('model')}'. Call mondocraft_list_models.")
    return m


def _ref_entries(items: list[str], m: dict) -> list[dict]:
    refs = []
    for it in items or []:
        it = str(it).strip()
        if it.startswith(("http://", "https://")):
            refs.append({"url": it})
        elif it in wc.ALLOWED_FILES and Path(it).is_file() and not it.lower().endswith(wc.VIDEO_EXT):
            refs.append({"file": it})
        else:
            raise ToolError(f"Reference '{it}' is neither an https URL nor an image mondocraft generated "
                            "(only those can be used; see mondocraft_list_recent).")
    if len(refs) > m["max_refs"]:
        raise ToolError(f"{m['label']} takes at most {m['max_refs']} reference images; got {len(refs)}.")
    return refs


def _params(a: dict) -> dict:
    m = _model(a)
    options = {o["key"]: o["default"] for o in m["options"]}
    options.update(a.get("options") or {})
    return dict(
        model=a["model"], prompt=a.get("prompt", ""),
        aspect=a.get("aspect") or (m["aspects_edit"][0] if a.get("reference_images") and "resolution" in m.get("edit_omit", ())
                                   and m.get("aspects_edit") else m["default_aspect"]),
        resolution=a.get("resolution") or m["default_resolution"],
        format=(a.get("format") or m.get("default_format") or (m["formats"][0] if m["formats"] else None)),
        options=options, api_inputs=a.get("api_inputs") or {}, seed=a.get("seed"), count=a.get("count", 1),
        refs=_ref_entries(a.get("reference_images"), m), negative=a.get("negative", ""),
        duration=a.get("duration") or m.get("default_duration"),
        ref_mode=a.get("ref_mode") or wc.ref_mode(a))


def _check(p: dict, m: dict) -> None:
    try:
        wc.checked_count(m, p["count"])
    except ValueError as e:
        raise ToolError(str(e)) from None
    aspects = (wc.video_aspects(m, p, len(p["refs"])) if wc.is_video(m)
               else m.get("aspects_edit", m["aspects"]) if p["refs"] else m["aspects"])
    if wc.is_video(m) and p["aspect"] not in aspects:
        p["aspect"] = aspects[0] if m["default_aspect"] not in aspects else m["default_aspect"]  # e.g. 'auto' with a first frame
    if p["aspect"] not in aspects:
        raise ToolError(f"Aspect '{p['aspect']}' not offered by {m['label']}: {', '.join(aspects)}")
    if wc.is_video(m):
        if p["ref_mode"] not in m["modes"]:
            raise ToolError(f"{m['label']} only takes ref_mode {m['modes']}.")
        if p["refs"] and len(p["refs"]) > wc.provider.mode_image_limit(m, p["ref_mode"]):
            raise ToolError(f"Too many images for ref_mode '{p['ref_mode']}' on {m['label']}.")
        if m.get("needs_image") and not p["refs"]:
            raise ToolError(f"{m['label']} is image-to-video only: give a first-frame image in reference_images.")
        d = int(p["duration"])
        if not m["min_duration"] <= d <= m["max_duration"]:
            raise ToolError(f"Duration must be {m['min_duration']}-{m['max_duration']} s for {m['label']}.")
    elif m.get("kind") == "audio":
        d = int(p["duration"])
        if not m["min_duration"] <= d <= m["max_duration"]:
            raise ToolError(f"Duration must be {m['min_duration']}-{m['max_duration']} s for {m['label']}.")
    if m["resolutions"] and p["resolution"] not in m["resolutions"]:
        raise ToolError(f"Resolution '{p['resolution']}' not offered by {m['label']}: {', '.join(m['resolutions'])}")
    if not m["resolutions"] and p["resolution"] not in (None, ""):
        raise ToolError(f"{m['label']} has no resolution setting.")
    if m["formats"] and p["format"] not in m["formats"]:
        raise ToolError(f"Format '{p['format']}' not offered by {m['label']}: {', '.join(m['formats'])}")
    if not m["formats"] and p["format"] not in (None, ""):
        raise ToolError(f"{m['label']} has no file-format setting.")
    for o in m["options"]:
        v = p["options"].get(o["key"])
        if o["type"] == "select" and v not in o["choices"]:
            raise ToolError(f"Option {o['key']} must be one of {o['choices']}.")
    if not str(p["prompt"]).strip() and not m.get("needs_image") and not m.get("prompt_optional"):
        raise ToolError("A prompt is required.")


def _batch_view(b: dict) -> dict:
    jobs = [wc.JOBS[j] for j in b["jobs"]]
    states = [j["status"] for j in jobs]
    status = ("done" if all(s == "done" for s in states) else
              "pending" if any(s not in ("done", "failed") for s in states) else
              "failed" if all(s == "failed" for s in states) else "partial")
    return dict(batch_id=b["id"], status=status, model=b["model"], prompt=b["prompt"],
                accepted_generations=b.get("accepted_generations", (b.get("draft") or {}).get("count") or len(jobs)),
                images=[f for j in jobs for f in j["files"]],
                errors=[j["error"] for j in jobs if j["error"]])


def _run(p: dict, a: dict) -> dict:
    m = _model(p)
    _check(p, m)
    cap = a.get("max_cost_usd")
    if cap is None:
        raise ToolError("max_cost_usd is required: generation spends real money. Use mondocraft_estimate_cost first.")
    try:
        cap = float(cap)
    except (TypeError, ValueError):
        cap = float("nan")
    if isinstance(a.get("max_cost_usd"), bool) or not math.isfinite(cap) or cap <= 0:
        raise ToolError("max_cost_usd must be a finite number greater than 0.")
    est = wc.estimate_cost(p["model"], p["resolution"], p["options"], len(p["refs"]), p["count"], p.get("duration"),
                           aspect=p.get("aspect"), output_format=p.get("format"), negative=p.get("negative", ""),
                           ref_mode=p.get("ref_mode"), api_inputs=p.get("api_inputs"))
    if est["total_list_usd"] > cap:
        raise ToolError(f"Estimated list price ${est['total_list_usd']:.4f} exceeds your max_cost_usd ${cap:.4f}. Nothing was submitted.")
    if wc.key_status() != "ready":
        raise ToolError("No WaveSpeed key available. In the GUI open Options, unlock/save the key with 'Remember on this machine' ticked (or set WAVESPEED_API_KEY).")
    batch = wc.start_batch(p)
    if a.get("save_prompt"):
        wc.save_prompt(p["prompt"], p["model"])
    deadline = time.time() + int(a.get("wait_seconds") or WAIT_DEFAULT)
    while time.time() < deadline and _batch_view(batch)["status"] == "pending":
        time.sleep(0.5)
    return {**_batch_view(batch), "estimate": est}


def call_tool(name: str, a: dict):
    wc.sync_workspace()  # follow the workspace chosen in the page's Options
    if name == "mondocraft_status":
        return dict(key=wc.key_status(), download_dir=wc.save_dir(), workspace=wc.active_workspace()["name"],
                    max_generations=wc.max_generations(),
                    note="GUI shows MCP-made images after its next restart.")
    if name == "mondocraft_list_models":
        disc = wc.get_discounts()
        return {k: dict(label=m["label"], aspects=m["aspects"], default_aspect=m["default_aspect"], resolutions=m["resolutions"],
                        default_resolution=m["default_resolution"], formats=m["formats"], options=m["options"],
                        max_reference_images=m["max_refs"], takes_seed=m["seed"], sequential=bool(m.get("sequential")),
                        max_count=wc.model_max_generations(m), discount_pct=disc.get(k, 0), released=m.get("released"),
                        **({"media_clip_range": m["media_clip_range"]} if m.get("media_clip_range") else {}),
                        **(dict(kind="video", ref_modes=m["modes"], max_frames=m["frames_max"], max_reference_images_refs_mode=m["refs_max"],
                                aspects_with_frames=m["aspects_frames"], aspects_with_refs=m["aspects_refs"], image_required=bool(m.get("needs_image")),
                                duration_range=None if m.get("media_clip_range") else [m["min_duration"], m["max_duration"]],
                                default_duration=None if m.get("media_clip_range") else m["default_duration"],
                                price_per_second_usd=wc.PRICES.get(k, {}).get("per_second"),
                                image_limits_by_mode=m.get("mode_max"),
                                catalog_endpoints=m.get("catalog_endpoints"), nsfw=bool(m.get("nsfw")))
                           if wc.is_video(m) else
                           dict(kind="audio", duration_range=[m["min_duration"], m["max_duration"]],
                                default_duration=m["default_duration"])
                           if m.get("kind") == "audio" else dict(kind="image"))) for k, m in wc.MODELS.items()}
    if name == "mondocraft_estimate_cost":
        m = _model(a)
        options = {o["key"]: o["default"] for o in m["options"]} | (a.get("options") or {})
        res = a.get("resolution") or m["default_resolution"]
        return wc.estimate_cost(a["model"], res, options, int(a.get("reference_count") or 0),
                                a.get("count", 1), a.get("duration"), aspect=a.get("aspect"),
                                output_format=a.get("format"), ref_mode=a.get("ref_mode"), api_inputs=a.get("api_inputs"))
    if name == "mondocraft_generate":
        return _run(_params(a), a)
    if name == "mondocraft_list_recent":
        rows = sorted(wc.BATCHES.values(), key=lambda b: -b["created"])[: int(a.get("limit") or 10)]
        return [dict(_batch_view(b), created=b["created"]) for b in rows]
    if name in ("mondocraft_get_batch", "mondocraft_get_draft", "mondocraft_remix"):
        b = wc.BATCHES.get(a.get("batch_id", ""))
        if not b:
            raise ToolError("Unknown batch_id. Call mondocraft_list_recent.")
        if name == "mondocraft_get_batch":
            return _batch_view(b)
        d = wc.draft_of(b)
        # MCP references are positional (no slots): drop the empty placeholders a named-view draft keeps
        # for the page, so the remaining views fill from the front.
        refs = [r for r in d.get("refs") or [] if r]
        if name == "mondocraft_get_draft":
            return {**d, "refs": refs}
        base = dict(model=d["model"], prompt=d["prompt"], aspect=d.get("aspect"), resolution=d.get("resolution"),
                    format=d.get("format"), options=d.get("options") or {}, seed=d.get("seed"), count=d.get("count") or 1,
                    reference_images=refs, duration=d.get("duration"), ref_mode=d.get("ref_mode"))
        base.update(a.get("overrides") or {})
        base["reference_images"] = list(base.get("reference_images") or []) + list(a.get("add_reference_images") or [])
        if a.get("use_result_as_reference"):
            imgs = [f for f in _batch_view(b)["images"] if not f.lower().endswith(wc.VIDEO_EXT)]
            if not imgs:
                raise ToolError("That batch has no finished image to use as a reference.")
            base["reference_images"].append(imgs[0])
        return _run(_params(base), {**base, **a})
    if name == "mondocraft_list_prompts":
        return wc.list_prompts(a.get("kind"))
    if name == "mondocraft_save_prompt":
        wc.save_prompt(a["prompt"], a.get("model", ""))
        return {"saved": True, "count": len(wc.list_prompts())}
    raise ToolError(f"Unknown tool {name}")


def handle(msg: dict) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:  # notification (initialized, cancelled, …): no reply
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in SUPPORTED else SUPPORTED[0], "capabilities": {"tools": {}},
                   "serverInfo": {"name": "mondocraft", "version": "1.0.0"},
                   "instructions": "Image generation through WaveSpeed. Generating costs money: always estimate first and pass max_cost_usd."})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": pr, "required": req}}
                             for n, d, pr, req in TOOLS]})
    if method == "tools/call":
        try:
            out = call_tool(params.get("name", ""), params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(out, indent=1)}]})
        except (ToolError, KeyError, ValueError) as e:
            return ok({"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})
        except Exception as e:  # never kill the server over one bad call
            return ok({"content": [{"type": "text", "text": f"Error: {type(e).__name__}: {e}"}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    wc.private_files.harden_existing(wc._secrets_dir())
    wc.apply_data_folder_env()
    wc.use_workspace()
    wc.load_history()
    wc.auto_unlock()
    out_lock = threading.Lock()
    workers: list[threading.Thread] = []

    def send(reply: dict) -> None:
        with out_lock:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()

    def work(msg: dict) -> None:
        try:
            reply = handle(msg)
        except Exception as e:
            reply = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
        if reply is not None:
            send(reply)

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError as e:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}})
            continue
        if msg.get("method") == "tools/call":  # a long generation must not block pings and polls
            t = threading.Thread(target=work, args=(msg,), daemon=True)
            t.start()
            workers.append(t)
        else:
            work(msg)
    for t in workers:  # stdin closed: still answer calls already in flight
        t.join()


if __name__ == "__main__":
    main()

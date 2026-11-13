"""Find the highest resolution priced like the lowest for hidden WaveSpeed models.

Run from the project root with a remembered or environment WaveSpeed key:
    python3 tools/check_resolution_prices.py
    python3 tools/check_resolution_prices.py --models seedream45 qwen3 --details

This calls only the free WaveSpeed price API; it does not generate images or videos.
It quotes each available resolution for every mode and variant, using default
options and one reference image for edit, frame, and reference modes.
"""

import argparse
import concurrent.futures
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


def quote_cases(model_id, model):
    options = {option["key"]: option["default"] for option in model["options"]}
    variants = list(model.get("variants") or {None: None})
    if server.is_video(model):
        modes = [("text", [], None)] if model.get("t2v") else []
        if model.get("i2v"):
            modes.append(("frames", ["https://example.com/frame.png"], "frames"))
        if model.get("r2v"):
            modes.append(("refs", ["https://example.com/reference.png"], "refs"))
    else:
        modes = [("text", [], None), ("edit", ["https://example.com/reference.png"], None)]
    for variant in variants:
        for mode, refs, ref_mode in modes:
            fields = (model.get("catalog_endpoints") or {}).get(mode, {}).get("fields", {})
            allowed = fields.get("resolution", {}).get("enum") or model["resolutions"]
            for resolution in model["resolutions"]:
                if resolution not in allowed:
                    continue
                aspect = model.get("default_aspect")
                if ref_mode:
                    aspects = model.get("aspects_" + ref_mode) or model["aspects"]
                    if aspect not in aspects:
                        aspect = aspects[0]
                chosen_options = dict(options)
                if variant is not None:
                    chosen_options["variant"] = variant
                params = dict(model=model_id, prompt="Price quote", aspect=aspect,
                              resolution=resolution, format=model.get("default_format"),
                              duration=model.get("default_duration"), ref_mode=ref_mode,
                              options=chosen_options)
                yield model_id, variant, mode, resolution, params, refs


def quote(case, key):
    model_id, variant, mode, resolution, params, refs = case
    endpoint, payload = server.build_payload(params, refs, 0)
    list_price, discounted = server.provider.quote_price(server.http, server.BASE, endpoint, payload, key)
    return dict(model=model_id, variant=variant, mode=mode, resolution=resolution,
                list_price=list_price, discounted_price=discounted)


def recommend(model, results):
    """Require equal list price in every mode and variant, after mode fallback."""
    prices = defaultdict(dict)
    for row in results:
        prices[(row["variant"], row["mode"])][row["resolution"]] = row["list_price"]
    candidates = []
    for resolution in model["resolutions"]:
        if all(abs(group.get(resolution, next(iter(group.values()))) - next(iter(group.values()))) < 1e-8
               for group in prices.values()):
            candidates.append(resolution)
    return candidates[-1] if candidates else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", help="Model IDs; default: hidden models with multiple resolutions")
    parser.add_argument("--details", action="store_true", help="Print prices for each mode and variant")
    parser.add_argument("--json", type=Path, help="Save all quotes and recommendations as JSON")
    args = parser.parse_args()
    selected = args.models or [key for key, model in server.MODELS.items()
                               if model.get("remote_price") and len(model["resolutions"]) > 1]
    unknown = set(selected) - server.MODELS.keys()
    if unknown:
        parser.error("Unknown model ID: " + ", ".join(sorted(unknown)))
    for model_id in selected:
        if len(server.MODELS[model_id]["resolutions"]) < 2:
            parser.error(f"{model_id} has fewer than two selectable resolutions")
    server.auto_unlock()
    key = server.get_key()
    cases = [case for model_id in selected for case in quote_cases(model_id, server.MODELS[model_id])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(quote, case, key) for case in cases]
        rows = []
        errors = []
        for case, future in zip(cases, futures):
            try:
                rows.append(future.result())
            except Exception as exc:
                errors.append(f"{case[0]} {case[1] or ''} {case[2]} {case[3]}: {exc}")
    by_model = defaultdict(list)
    for row in rows:
        by_model[row["model"]].append(row)
    recommendations = {}
    for model_id in selected:
        model = server.MODELS[model_id]
        if any(error.startswith(model_id + " ") for error in errors):
            print(f"{model_id}: incomplete quotes")
            continue
        recommendation = recommend(model, by_model[model_id])
        recommendations[model_id] = recommendation
        print(f"{model_id}: current {model['default_resolution']} -> {recommendation}")
        if args.details:
            groups = defaultdict(dict)
            for row in by_model[model_id]:
                groups[(row["variant"], row["mode"])][row["resolution"]] = row["list_price"]
            for (variant, mode), prices in groups.items():
                print(f"  {variant or 'default'} / {mode}: {prices}")
    if args.json:
        args.json.write_text(json.dumps(dict(recommendations=recommendations, quotes=rows, errors=errors), indent=2) + "\n")
    for error in errors:
        print("ERROR", error, file=sys.stderr)
    print(f"Checked {len(rows)} quotes; {len(errors)} errors.")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())

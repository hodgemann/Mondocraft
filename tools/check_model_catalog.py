"""Check Mondocraft payloads against WaveSpeed's catalog, with optional free price quotes.

Run from the project root with a remembered or environment WaveSpeed key:
    python3 tools/check_model_catalog.py
    python3 tools/check_model_catalog.py --models new-video-id --quote

Use --catalog PATH to check against a saved GET /api/v3/models response offline.
No generation request is sent.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


def catalog_data(path):
    if path:
        response = json.loads(Path(path).read_text())
    else:
        server.auto_unlock()
        status, body = server.http("GET", server.BASE + "/models", key=server.get_key(), timeout=30)
        response = json.loads(body)
        if status != 200 or response.get("code") != 200:
            raise RuntimeError(f"Catalog request failed: {response.get('message') or status}")
    return {entry["model_id"]: entry for entry in response["data"]} if 'data' in response else response


def cases(model):
    if model.get("media_clip_range"):
        yield "merger", [], "edit"
    elif server.provider.is_video(model):
        if model.get("t2v"):
            yield "text", [], None
        if model.get("i2v"):
            yield "frames", ["https://example.com/frame.png"], "frames"
        if model.get("r2v"):
            yield "references", ["https://example.com/reference.png"], "refs"
    else:
        if not model.get("needs_image"):
            yield "text", [], None
        if model.get("edit") and model.get("max_refs", 1):
            n_refs = max(1, model.get("min_refs", 0))
            yield "edit", ["https://example.com/reference.png"] * n_refs, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", help="Saved GET /api/v3/models JSON response; otherwise fetch live")
    parser.add_argument("--models", nargs="+", help="Mondocraft model IDs; default: models using remote prices")
    parser.add_argument("--quote", action="store_true", help="Also call the free WaveSpeed price API")
    args = parser.parse_args()
    selected = args.models or [key for key, model in server.MODELS.items()
                               if model.get("remote_price") and server.model_provider(model) is server.provider]
    unknown = set(selected) - server.MODELS.keys()
    if unknown:
        parser.error("Unknown model ID: " + ", ".join(sorted(unknown)))
    catalog = catalog_data(args.catalog)
    if args.quote:
        server.auto_unlock()
        key = server.get_key()
    errors = []
    checked = 0
    for model_id in selected:
        model = server.MODELS[model_id]
        for variant in model.get("variants") or {None: None}:
            for case, refs, ref_mode in cases(model):
                options = {opt["key"]: opt["default"] for opt in model["options"]}
                if variant is not None:
                    options["variant"] = variant
                aspect = model.get("default_aspect")
                if ref_mode or (refs and model.get("aspects_edit")):
                    allowed = model.get("aspects_" + (ref_mode or "edit")) or model.get("aspects") or []
                    if aspect not in allowed:
                        aspect = allowed[0] if allowed else None
                params = dict(model=model_id, prompt="" if model.get("prompt_optional") else "Price quote", aspect=aspect,
                              resolution=model.get("default_resolution"), format=model.get("default_format"),
                              duration=model.get("default_duration"), ref_mode=ref_mode, options=options)
                if model.get('api_fields', {}).get('model'):
                    params['api_inputs'] = {'model': 'https://example.com/model.glb'}
                if model.get("media_clip_range"):
                    params["api_inputs"] = {"videos": [server.provider.MERGER_QUOTE_CLIP] * 2}
                try:
                    endpoint, payload = server.build_payload(params, refs, 0)
                    schema = catalog[endpoint]["api_schema"]["api_schemas"][0]["request_schema"]
                    undeclared = {opt["key"] for opt in model["options"] if opt.get("every_endpoint")}  # accepted, not in schemas
                    unknown_fields = sorted(set(payload) - set(schema["properties"]) - undeclared)
                    missing_fields = sorted(set(schema.get("required") or []) - set(payload))
                    if unknown_fields or missing_fields:
                        raise ValueError(f"unknown fields {unknown_fields}; missing required fields {missing_fields}")
                    if args.quote:
                        price, discounted = server.provider.quote_price(server.http, server.BASE, endpoint, payload, key)
                        print(f'{model_id} {case}: list ${price:g}; account ${discounted:g}')
                    checked += 1
                except (KeyError, TypeError, ValueError, server.provider.ProviderError) as exc:
                    errors.append(f"{model_id} {variant or ''} {case}: {exc}")
    for error in errors:
        print("ERROR", error)
    print(f"Checked {checked} payloads; {len(errors)} errors.")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())

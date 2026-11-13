"""Read-only inspection of fal's model catalog, schemas, and prices.

Usage: python3 tools/fal_inspect.py SEARCH_TERM [SEARCH_TERM ...]
       python3 tools/fal_inspect.py --prices ENDPOINT [ENDPOINT ...]
       python3 tools/fal_inspect.py SEARCH_TERM --save DIRECTORY
Prints endpoint metadata or prices. Never submits jobs or prints the key.
"""
import json
import sys
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


def main() -> None:
    entry = next((item for item in server._api_connections()
                  if urllib.parse.urlparse(item["base_url"]).hostname == "api.fal.ai"), None)
    if entry is None:
        raise SystemExit("No saved fal connection")
    if not sys.argv[1:] or (sys.argv[1].startswith("--") and sys.argv[1] != "--prices"):
        raise SystemExit("Usage: fal_inspect.py SEARCH_TERM [...] | --prices ENDPOINT [...]")
    if sys.argv[1:2] == ["--prices"]:
        if len(sys.argv) < 3:
            raise SystemExit("Give at least one endpoint ID after --prices")
        query = urllib.parse.urlencode([("endpoint_id", term) for term in sys.argv[2:]])
        req = urllib.request.Request("https://api.fal.ai/v1/models/pricing?" + query,
                                     headers={"Authorization": "Key " + entry["key"]})
        with urllib.request.urlopen(req, timeout=30) as response:
            payload = json.load(response)
        for item in payload["prices"]:
            print(item["endpoint_id"], item["unit_price"], item["unit"], item["currency"])
        return
    terms = sys.argv[1:]
    save = None
    if "--save" in terms:
        index = terms.index("--save")
        save = Path(terms[index + 1])
        save.mkdir(parents=True, exist_ok=True)
        terms = terms[:index]
    for term in terms:
        query = urllib.parse.urlencode({"q": term, "status": "active", "limit": 10, "expand": "openapi-3.0"})
        req = urllib.request.Request("https://api.fal.ai/v1/models?" + query,
                                     headers={"Authorization": "Key " + entry["key"]})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as error:
            print(term, error.code, error.read().decode()[:500])
            continue
        print(f"{term}: {len(payload['models'])} results; more={payload.get('has_more')}")
        for item in payload["models"]:
            if save:
                (save / (item["endpoint_id"].replace("/", "_") + ".json")).write_text(json.dumps(item, indent=2) + "\n")
            meta = item.get("metadata") or {}
            api = item.get("openapi") or {}
            schema = "schema" if "paths" in api else (api.get("error") or {}).get("code", "none")
            print(item["endpoint_id"], "|", meta.get("category"), "|", meta.get("display_name"),
                  "|", meta.get("date", "")[:10], "|", schema)


if __name__ == "__main__":
    main()

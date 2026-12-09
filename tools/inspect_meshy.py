"""Read Meshy schemas and price descriptions without generating anything.

Usage: .venv/bin/python tools/inspect_meshy.py --output /tmp/meshy-catalog.json
Only GET /models is called; no credentials are printed.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.check_model_catalog import catalog_data
import server

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True)
parser.add_argument('--docs', action='store_true', help='Also save public WaveSpeed model pages')
args = parser.parse_args()
models = {k: v for k, v in catalog_data(None).items() if k.startswith('meshy/')}
Path(args.output).write_text(json.dumps(models, indent=2))
for key, entry in models.items():
    if key in ('meshy/relief', 'meshy/n1/retexture') or '/t2' in key or '/v7.5/' in key:
        print(key, json.dumps(entry, indent=2))
        if args.docs:
            status, body = server.http('GET', 'https://wavespeed.ai/models/' + key, timeout=45)
            dest = Path(args.output).with_name(key.replace('/', '-') + '.html')
            dest.write_bytes(body)
            print('Page:', status, dest)

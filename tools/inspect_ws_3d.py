"""Re-read the nine non-Meshy WaveSpeed 3D endpoints without generating anything.

Usage: .venv/bin/python tools/inspect_ws_3d.py --output providers/wavespeed_3d_catalog.json
Only GET /models is called; no credentials are printed. Compare the result with the checked-in
catalog before replacing it: schema changes can move options, defaults and reference fields.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.check_model_catalog import catalog_data
import server

ENDPOINTS = (
    'tripo3d/v2.5/multiview-to-3d', 'tripo3d/v2.5/image-to-3d',
    'tripo3d/h3.5/multiview-to-3d', 'tripo3d/h3.5/image-to-3d', 'tripo3d/h3.5/text-to-3d',
    'bytedance/seed3d-3.0/image-to-3d', 'wavespeed-ai/idol/image-to-3d',
    'wavespeed-ai/hunyuan-3d-v3.6/text-to-3d', 'wavespeed-ai/hunyuan-3d-v3.6/image-to-3d',
)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', required=True)
args = parser.parse_args()
catalog = catalog_data(None)
missing = [e for e in ENDPOINTS if e not in catalog]
if missing:
    raise SystemExit('Not in GET /models: ' + ', '.join(missing))
models = {e: catalog[e] for e in ENDPOINTS}
Path(args.output).write_text(json.dumps(models, indent=2))
for key, entry in models.items():
    schema = entry['api_schema']['api_schemas'][0]['request_schema']
    print(key, '| base', entry['base_price'], '| required', schema['required'])
    for name, prop in schema['properties'].items():
        print('   ', name, prop.get('type'), 'default', repr(prop.get('default')), 'enum', prop.get('enum'))

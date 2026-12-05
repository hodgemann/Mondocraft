# WaveSpeed 3D (non-Meshy) and fal 3D/Seedream-US verification

Verified on 2026-12-01 using WaveSpeed's authenticated **GET /api/v3/models**, free
**POST /api/v3/model/price** quotes, fal's free **GET /v1/models/pricing** reads and the
public model pages. No generation was submitted. The nine WaveSpeed request schemas are
saved in `providers/wavespeed_3d_catalog.json`; the Tripo H3.5 trio was re-read the same way
on 2026-12-04, and the other six schemas were byte-identical to the saved copies.

| WaveSpeed endpoint | Inputs | List price at the shipped defaults |
| --- | --- | --- |
| [tripo3d/v2.5/image-to-3d](https://wavespeed.ai/models/tripo3d/v2.5/image-to-3d) | One source image | $0.324 (standard texture, v3.5 texture model, PBR on) |
| [tripo3d/v2.5/multiview-to-3d](https://wavespeed.ai/models/tripo3d/v2.5/multiview-to-3d) | 2–4 views, order front, left, back, right; front required | $0.324 (same defaults) |
| [tripo3d/h3.5/image-to-3d](https://wavespeed.ai/models/tripo3d/h3.5/image-to-3d) | One source image | $0.48 (standard geometry, standard texture, PBR on) |
| [tripo3d/h3.5/multiview-to-3d](https://wavespeed.ai/models/tripo3d/h3.5/multiview-to-3d) | 2–4 views, order front, left, back, right; front required | $0.48 (same defaults) |
| [tripo3d/h3.5/text-to-3d](https://wavespeed.ai/models/tripo3d/h3.5/text-to-3d) | Prompt, optional negative prompt | $0.48 (same defaults) |
| [bytedance/seed3d-3.0/image-to-3d](https://wavespeed.ai/models/bytedance/seed3d-3.0/image-to-3d) | Front view + optional back/left/right/top/bottom | $0.70 (low geometry, 4K texture) |
| [wavespeed-ai/idol/image-to-3d](https://wavespeed.ai/models/wavespeed-ai/idol/image-to-3d) | One source image | $0.05 (262,144 gaussians) |
| [wavespeed-ai/hunyuan-3d-v3.6/text-to-3d](https://wavespeed.ai/models/wavespeed-ai/hunyuan-3d-v3.6/text-to-3d) | Prompt, optional style | $3.00 (Normal, 8K, PBR on) |
| [wavespeed-ai/hunyuan-3d-v3.6/image-to-3d](https://wavespeed.ai/models/wavespeed-ai/hunyuan-3d-v3.6/image-to-3d) | Front view + up to 7 named extra views | $2.10 (Normal single view, 8K, PBR on) |

Cheapest-best defaults, each confirmed by a free quote to cost the same as the lower tier:

- Tripo texture model `v3.5-20260815` is the same $0.324 as `v2.5-20250123` at standard quality.
  Detailed $0.432, extreme (8K) $0.540, untextured $0.216, quad $0.378, smart_low_poly and
  generate_parts $0.432. Multiview takes its views as a positional array in slot order, no gaps.
- Tripo H3.5 needs no default override: its own schema defaults are already the cheapest tier.
  Free quotes 2026-12-04 (identical for all three endpoints): standard geometry with standard or
  fast textures $0.48, detailed textures $0.60, extreme (8K) $0.72; detailed geometry $0.54
  geometry-only, $0.66 with standard textures, $0.90 with extreme; separate parts $0.72. `fast`
  costs the same as `standard` and is the lesser setting, so `standard` stays the default. PBR on,
  texture on, delight off and export_uv on are the maker's own defaults and free. H3.5 has no
  `texture_version`, `quad` or `smart_low_poly` field; it adds `geometry_quality` (standard up to
  2M faces, detailed up to 5M), and its text-to-3d endpoint adds `image_seed` and a negative
  prompt while dropping `orientation`, `texture_alignment` and `enable_image_autofix`.
- Seed3D geometry `low` is $0.70 at 4K; medium/high/ultra are $0.80/$1.10/$1.20 and ultra at 8K
  $3.80; 8K adds $0.25. The catalog's own default is medium, so `low` is set explicitly.
- Hunyuan `texture_resolution` 8K and `enable_pbr` on are free: Normal text-to-3d is $3.00 at
  2K/4K/8K alike (Geometry $1.20); image-to-3d single view $2.10 (Geometry $0.90), multi-view $3.00.
- Idol outputs a Gaussian-splat `.ply`; it downloads as a file tile, not the mesh viewer.

All twelve additions (the nine WaveSpeed endpoints and the three fal models) are opt-in: none is a
program default or in the picker until the user ticks it under Options → Models.

Named views keep their own slot: `params["refs"]` carries the slot each URL came from, so a gap
(front + top only) never shifts a view into another view's field. Quotes and other callers without
slot info fill the views in order from the front. Drafts reopen with the gaps preserved.

Release dates (maker launch preferred; a provider variant carries the base model's date):
Tripo 2.5 both 2025-01-23 (VAST launch, `v2.5-20250123` tag); Tripo H3.5 all three 2026-11-25
(VAST announcement "Tripo H3.5 Preview: A New Standard for True Fidelity and 3D Printability",
https://www.tripo3d.ai/blog/tripo-h3-5); Idol 2026-11-16 (WaveSpeed record);
Hunyuan 3.6 all three 2026-11-27 (Tencent launch). Seed3D 3.0 has no confirmed launch date, so it
is left undated rather than given an invented one.

## fal additions

| fal endpoint | Inputs | Price |
| --- | --- | --- |
| [hunyuan-3d/v3.6/image-to-3d](https://fal.ai/models/hunyuan-3d/v3.6/image-to-3d) | Front view + up to 7 named extra views | Normal $1.40 single / $2.00 multi; Geometry $0.60 / $0.80 |
| [bytedance/seedream/v5/pro/us/text-to-image](https://fal.ai/models/bytedance/seedream/v5/pro/us/text-to-image) | Prompt | $0.0675 up to 1536², double above |
| [bytedance/seedream/v5/pro/us/edit](https://fal.ai/models/bytedance/seedream/v5/pro/us/edit) | Prompt + up to 10 references | Same output rate; first input free, +$0.0045 per extra reference |

fal's pricing API bills Hunyuan at $0.02 per compute unit, so the estimate scales the page rate by
the live unit price. The page price is flat across texture resolution and PBR, so the shipped
defaults (Normal, 8K, PBR on, PNG textures) are free upgrades. Seedream Pro US dimensions round down
to multiples of 16 so a chosen tier never crosses its price boundary; `auto` uses the `auto_1K/1.5K/2K`
presets. Transparent background needs exactly one alpha reference and PNG output. Both Seedream US
models carry the base model's release date 2026-07-08; Hunyuan 3.6 is 2026-11-27.

Cross-provider money bags: fal Hunyuan image-to-3d ($1.40) is cheaper than WaveSpeed ($2.10);
WaveSpeed Seedream 5 Pro ($0.045 less its discount) is cheaper than fal Seedream Pro US ($0.0675).

Recheck schemas and prices without generating:

```sh
.venv/bin/python tools/inspect_ws_3d.py --output /tmp/ws-3d-catalog.json
.venv/bin/python tools/check_model_catalog.py --catalog /tmp/ws-3d-catalog.json --models tripo3d-v2.5-image-to-3d tripo3d-v2.5-multiview-to-3d tripo3d-h3.5-image-to-3d tripo3d-h3.5-multiview-to-3d tripo3d-h3.5-text-to-3d bytedance-seed3d-3.0-image-to-3d wavespeed-ai-idol-image-to-3d wavespeed-ai-hunyuan-3d-v3.6-text-to-3d wavespeed-ai-hunyuan-3d-v3.6-image-to-3d --quote
```

Offline/mocked regression coverage:

```sh
.venv/bin/python -m unittest tests.test_ws_3d tests.test_meshy tests.test_fal
node --test tests/test_ui_core.js
node tools/ui_check.js
```

The browser checks select each new model, confirm its offered options, reference slots and named-view
labels, and read the release tooltips. They never press Generate.
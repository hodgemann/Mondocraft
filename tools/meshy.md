# Meshy integration verification

Verified on 2026-11-10 using WaveSpeed's authenticated **GET /api/v3/models**,
six public model pages, and free **POST /api/v3/model/price** quotes. No generation
was submitted. The six request schemas are saved in `providers/meshy_catalog.json`.

| WaveSpeed endpoint | Inputs | Outputs and list prices |
| --- | --- | --- |
| [meshy/t2.5/text-to-3d](https://wavespeed.ai/models/meshy/t2.5/text-to-3d) | Prompt, optional texture image | GLB; geometry $0.20, textured 2K/4K $0.60, 8K $0.80 |
| [meshy/t2.5/image-to-3d](https://wavespeed.ai/models/meshy/t2.5/image-to-3d) | One source image, optional separate texture image/prompt | Same formats and prices |
| [meshy/t2/text-to-3d](https://wavespeed.ai/models/meshy/t2/text-to-3d) | Prompt, optional texture image | Same formats and prices; older T2 remains in Options |
| [meshy/t2/image-to-3d](https://wavespeed.ai/models/meshy/t2/image-to-3d) | One source image, optional separate texture image/prompt | Same formats and prices |
| [meshy/relief](https://wavespeed.ai/models/meshy/relief) | One source image | GLB, binary STL, 16-bit PNG depth map; $0.80, including depth-map-only mode |
| [meshy/n1/retexture](https://wavespeed.ai/models/meshy/n1/retexture) | Existing GLB/glTF/FBX/OBJ/STL and 1–4 images | Textured model; $0.40 |

T2.5 defaults to 30,000 triangles; T2 supports 15,000. The full textured model is
the default. Rigging adds $0.20 and animation adds $0.12 (animation also needs
rigging). Outputs are ordered base, rigged, animated by the provider. All returned
URLs are saved in order, with companion names kept together in a per-job folder.
The download path does not decode or change any 3D output, including depth maps.

[Meshy's retexture documentation](https://docs.meshy.ai/en/api/retexture) says the
first reference is the main/front view and the other views have no fixed order.
N1 therefore has one highlighted slot. The other endpoints take one source image;
no additional reference priority is inferred. Maker documentation for the geometry:
[Text to 3D](https://docs.meshy.ai/en/api/text-to-3d),
[Image to 3D](https://docs.meshy.ai/en/api/image-to-3d).

Recheck schemas and prices without generating:

```sh
.venv/bin/python tools/inspect_meshy.py --output /tmp/meshy-catalog.json --docs
.venv/bin/python tools/check_model_catalog.py --catalog /tmp/meshy-catalog.json --models meshy-t2.5-text-to-3d meshy-t2.5-image-to-3d meshy-t2-text-to-3d meshy-t2-image-to-3d meshy-relief meshy-n1-retexture --quote
```

Offline/mocked regression coverage:

```sh
.venv/bin/python -m unittest tests.test_meshy
node --test tests/test_ui_core.js
node tools/ui_check.js --only-3d
node tools/ui_check.js
```

The browser checks use local triangles and stubbed results, validate linked glTF
geometry and STL loading, retain an edit across result navigation, and open the
native N1 file chooser. They never press Generate. Detailed painting, materials,
decals and stereo editor checks remain opt-in with `--3d-extended`.

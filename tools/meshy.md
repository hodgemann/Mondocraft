# Meshy integration verification

Verified on 2026-11-10 using WaveSpeed's authenticated **GET /api/v3/models**,
public model pages, and free **POST /api/v3/model/price** quotes. Meshy 7.5 was
read the same way on 2026-12-09. No generation was submitted. The nine request
schemas are saved in `providers/meshy_catalog.json`.

| WaveSpeed endpoint | Inputs | Outputs and list prices |
| --- | --- | --- |
| [meshy/t2.5/text-to-3d](https://wavespeed.ai/models/meshy/t2.5/text-to-3d) | Prompt, optional texture image | GLB; geometry $0.20, textured 2K/4K $0.60, 8K $0.80 |
| [meshy/t2.5/image-to-3d](https://wavespeed.ai/models/meshy/t2.5/image-to-3d) | One source image, optional separate texture image/prompt | Same formats and prices |
| [meshy/t2/text-to-3d](https://wavespeed.ai/models/meshy/t2/text-to-3d) | Prompt, optional texture image | Same formats and prices; older T2 remains in Options |
| [meshy/t2/image-to-3d](https://wavespeed.ai/models/meshy/t2/image-to-3d) | One source image, optional separate texture image/prompt | Same formats and prices |
| [meshy/relief](https://wavespeed.ai/models/meshy/relief) | One source image | GLB, binary STL, 16-bit PNG depth map; $0.80, including depth-map-only mode |
| [meshy/n1/retexture](https://wavespeed.ai/models/meshy/n1/retexture) | Existing GLB/glTF/FBX/OBJ/STL and 1–4 images | Textured model; $0.40 |
| [meshy/v7.5/text-to-3d](https://wavespeed.ai/models/meshy/v7.5/text-to-3d) | Prompt, optional texture image or texture description | GLB; $1.20 at the shipped defaults |
| [meshy/v7.5/image-to-3d](https://wavespeed.ai/models/meshy/v7.5/image-to-3d) | One source image | Same price |
| [meshy/v7.5/multi-image-to-3d](https://wavespeed.ai/models/meshy/v7.5/multi-image-to-3d) | 1–4 images, front view first | Same price |

T2.5 defaults to 30,000 triangles; T2 supports 15,000. The full textured model is
the default. Rigging adds $0.20 and animation adds $0.12 (animation also needs
rigging). Outputs are ordered base, rigged, animated by the provider. All returned
URLs are saved in order, with companion names kept together in a per-job folder.
The download path does not decode or change any 3D output, including depth maps.

[Meshy's retexture documentation](https://docs.meshy.ai/en/api/retexture) says the
first reference is the main/front view and the other views have no fixed order.
N1 therefore has one highlighted slot. Meshy 7.5 multi-image does the same: the
first image is the front view, and with meshy-7.5 the order of the others does not
matter ([Multi-Image to 3D](https://docs.meshy.ai/en/api/v2/multi-image-to-3d)).
The other endpoints take one source image; no additional reference priority is
inferred. Maker documentation for the geometry:
[Text to 3D](https://docs.meshy.ai/en/api/text-to-3d),
[Image to 3D](https://docs.meshy.ai/en/api/image-to-3d).

Meshy 7.5 was added on 4 December 2026
([changelog](https://docs.meshy.ai/en/api/changelog)). It is opt-in. Free quotes
on 2026-12-09 priced the shipped defaults at $1.20 on all three endpoints: 4K
textures and PBR (the same as 2K without PBR; 8K is $1.40), the mesh left
unremeshed (Meshy's own default for 7.5; remeshing is the same $1.20), and image
enhancement on for the image endpoints. Geometry stays standard, because 2K and
4K geometry are both $1.40. A low-poly companion is $1.60 and stays off; its
detail defaults to high, the same price as low, and `low_poly_detail` is sent
only while the companion is on (Meshy returns 400 otherwise). Text takes a
texture image or a texture description, not both, and the description stops at
800 characters.

Recheck schemas and prices without generating:

```sh
.venv/bin/python tools/inspect_meshy.py --output /tmp/meshy-catalog.json --docs
.venv/bin/python tools/check_model_catalog.py --catalog /tmp/meshy-catalog.json --models meshy-t2.5-text-to-3d meshy-t2.5-image-to-3d meshy-t2-text-to-3d meshy-t2-image-to-3d meshy-relief meshy-n1-retexture meshy-v7.5-text-to-3d meshy-v7.5-image-to-3d meshy-v7.5-multi-image-to-3d --quote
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

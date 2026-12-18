"""tools/build_venice_catalog.py on a small saved model list. No network.

Run: .venv/bin/python -m unittest discover -s tests -p test_build_venice_catalog.py
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_venice_catalog as build  # noqa: E402


def model(model_id, kind, name, constraints, pricing, privacy="anonymized"):
    return {"id": model_id, "type": kind, "created": 1765065600,
            "model_spec": {"name": name, "privacy": privacy, "constraints": constraints, "pricing": pricing}}


MODELS = [
    model("tiered", "image", "Tiered", {"aspectRatios": ["1:1", "16:9"], "defaultAspectRatio": "1:1",
                                        "resolutions": ["1K", "2K"], "defaultResolution": "1K",
                                        "promptCharacterLimit": 32768, "steps": {"default": 20, "max": 30}},
          {"resolutions": {"1K": {"usd": .13, "diem": .13}, "2K": {"usd": .14, "diem": .14}},
           "upscale": {"2x": {"usd": .02, "diem": .02}}}),
    model("tiered-edit", "inpaint", "Tiered", {"aspectRatios": ["auto", "1:1"], "maxInputImages": 14,
                                               "combineImages": True},
          {"inpaint": {"usd": .13, "diem": .13}, "inputImages": {"included": 1, "additional": {"usd": .0023, "diem": .0023}}}),
    model("flat", "image", "Flat", {"widthHeightDivisor": 8}, {"generation": {"usd": .01, "diem": .01}}, privacy="private"),
    model("solo-edit", "inpaint", "Solo", {"aspectRatios": ["auto"], "combineImages": False}, {"inpaint": {"usd": .04, "diem": .04}}),
    model("chat", "text", "Chat", {}, {}),
]


class BuildVeniceCatalogTests(unittest.TestCase):
    def build(self, models=MODELS):
        with patch.object(build, "IMAGE_MODELS", ("tiered", "flat")), patch.object(build, "EDIT_ONLY_MODELS", ("solo-edit",)), \
                patch.object(build, "IGNORES_SEED", {"tiered"}), patch.object(build, "NEGATIVE_PROMPT", {"flat"}):
            return build.image_catalog(models)

    def test_pairs_each_image_model_with_its_edit_model(self):
        catalog = self.build()
        self.assertEqual(list(catalog), ["venice-tiered", "venice-flat", "venice-solo-edit"])
        tiered = catalog["venice-tiered"]
        self.assertEqual(tiered["label"], "Tiered")
        self.assertEqual(tiered["generate"], {
            "id": "tiered", "created": "2025-12-07", "privacy": "anonymized",
            "constraints": {"aspectRatios": ["1:1", "16:9"], "defaultAspectRatio": "1:1", "resolutions": ["1K", "2K"],
                            "defaultResolution": "1K"},
            "pricing": {"resolutions": {"1K": .13, "2K": .14}}, "seed": False, "negative": False})
        self.assertEqual(tiered["edit"]["id"], "tiered-edit")
        self.assertEqual(tiered["edit"]["pricing"], {"inpaint": .13, "inputImages": {"included": 1, "additional": .0023}})
        self.assertEqual(tiered["edit"]["constraints"], {"aspectRatios": ["auto", "1:1"], "maxInputImages": 14,
                                                         "combineImages": True})

    def test_models_without_an_edit_model_and_edit_only_models(self):
        catalog = self.build()
        flat = catalog["venice-flat"]
        self.assertNotIn("edit", flat)
        self.assertEqual((flat["generate"]["seed"], flat["generate"]["negative"], flat["generate"]["privacy"]),
                         (True, True, "private"))
        self.assertEqual(flat["generate"]["pricing"], {"generation": .01})
        solo = catalog["venice-solo-edit"]
        self.assertEqual((solo["label"], list(solo)), ("Solo", ["label", "edit"]))

    def test_a_model_venice_no_longer_lists_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, "image model flat"):
            self.build([m for m in MODELS if m["id"] != "flat"])
        with self.assertRaisesRegex(ValueError, "edit model solo-edit"):
            self.build([m for m in MODELS if m["id"] != "solo-edit"])


VIDEO_CONSTRAINTS = {"model_type": "text-to-video", "aspect_ratios": ["16:9", "9:16"], "resolutions": ["720p", "1080p"],
                     "durations": ["5s", "10s"], "audio": True, "audio_configurable": True, "audio_input": False,
                     "prompt_character_limit": 2500}
VIDEOS = [model("clip-text-to-video-basic", "video", "Clip", VIDEO_CONSTRAINTS, None),
          model("clip-image-to-video-basic", "video", "Clip", dict(VIDEO_CONSTRAINTS, aspect_ratios=[]), None),
          model("clip-reference-to-video-basic", "video", "Clip R2V", VIDEO_CONSTRAINTS, None)]
for _video in VIDEOS:
    del _video["model_spec"]["pricing"]


class BuildVeniceVideoCatalogTests(unittest.TestCase):
    def build(self, models=VIDEOS):
        with patch.object(build, "VIDEO_FAMILIES", (("clip", "-basic"),)):
            return build.video_catalog(models)

    def test_text_and_image_to_video_models_form_one_family(self):
        family = self.build()["venice-clip"]
        self.assertEqual((family["label"], list(family)), ("Clip", ["label", "text", "frames"]))
        self.assertEqual(family["text"], {
            "id": "clip-text-to-video-basic", "created": "2025-12-07", "privacy": "anonymized",
            "constraints": {"aspect_ratios": ["16:9", "9:16"], "resolutions": ["720p", "1080p"],
                            "durations": ["5s", "10s"], "audio_configurable": True}})
        self.assertEqual(family["frames"]["id"], "clip-image-to-video-basic")
        self.assertEqual(family["frames"]["constraints"]["aspect_ratios"], [])

    def test_a_missing_task_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, "video model clip-image-to-video-basic"):
            self.build([m for m in VIDEOS if "image-to-video" not in m["id"]])


if __name__ == "__main__":
    unittest.main()

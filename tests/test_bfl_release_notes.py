"""Black Forest Labs new-model announcements from its release notes; no network."""
import unittest

from providers import ProviderError
from providers import bfl

NOTES = """# Release Notes

**November 5, 2026**

## FLUX Relight — Change the Light in Any Photo

### Endpoint

`POST /v1/flux-tools/relight-v1`

**October 22, 2026**

## FLUX 3 Image: Custom Output Sizes

`POST /v1/flux-3-image` has new size options.

[FLUX 3 Image API reference](https://docs.bfl.ml/api-reference/utility/generate-an-image-with-flux-3.md)

**October 20, 2026**

## Auto Top-Up for Credits

Your balance refills itself.

**October 12, 2026**

## FLUX 3 Video Upscale v2 — Sharper Results

`POST /v1/flux-tools/video-upscale-v2`

**October 3, 2026**

## API Deprecations

`POST /v1/flux-pro-1.0` is retired.

**October 1, 2026**

## FLUX 3 Image

Use `POST /v1/flux-3-image`.

[FLUX 3 Image API reference](https://docs.bfl.ml/api-reference/utility/generate-an-image-with-flux-3.md)

**September 1, 2025**

## FLUX.2 \\[max] Launch

Introducing **FLUX.2 \\[max]**.
"""


class BflReleaseNoteTests(unittest.TestCase):
    def test_entries_are_parsed_newest_first(self):
        entries = bfl.release_note_entries(NOTES)
        self.assertEqual([e["date"] for e in entries][:2], ["2026-11-05", "2026-10-22"])
        self.assertEqual(entries[-1]["title"], "FLUX.2 [max] Launch")
        self.assertEqual(entries[0]["endpoints"], ["flux-tools/relight-v1"])

    def test_only_model_and_tool_releases_count(self):
        releases = bfl.model_releases(bfl.release_note_entries(NOTES))
        self.assertEqual([(r["id"], r["type"]) for r in releases], [
            ("flux-tools/relight-v1", "image"), ("flux-tools/video-upscale-v2", "video"),
            ("flux-3-image", "image"), ("flux-2-max-launch", "image")])
        self.assertTrue(all(r["provider"] == "bfl" and r["url"] == bfl.RELEASE_NOTES_PAGE for r in releases))

    def test_recent_models_is_one_public_read(self):
        calls = []

        def http(method, url, **kw):
            calls.append((method, url, kw))
            return 200, NOTES.encode()
        self.assertEqual(len(bfl.recent_models(http, bfl.BASE, "secret")), 4)
        self.assertEqual(calls, [("GET", bfl.RELEASE_NOTES, {"timeout": 30})])  # the API key is never sent
        with self.assertRaises(ProviderError):
            bfl.recent_models(lambda *a, **k: (200, b"<html>redesigned</html>"), bfl.BASE, "k")
        with self.assertRaises(ProviderError):
            bfl.recent_models(lambda *a, **k: (404, b""), bfl.BASE, "k")


if __name__ == "__main__":
    unittest.main()

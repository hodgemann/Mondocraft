"""video_frame: ffmpeg grabs the frame the browser shows at a given time."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import video_frame as vf  # noqa: E402


class FrameOffset(unittest.TestCase):
    def test_last_frame_at_or_before(self):
        times = [0.0, 0.1, 0.2, 0.3]
        self.assertEqual(vf.frame_offset(times, 0), 0.0)
        self.assertEqual(vf.frame_offset(times, 0.25), 0.2)
        self.assertEqual(vf.frame_offset(times, 0.29999), 0.3)  # rounding: within EPS of the next frame
        self.assertEqual(vf.frame_offset(times, 9), 0.3)

    def test_counts_from_the_first_frame(self):
        self.assertAlmostEqual(vf.frame_offset([1.0, 1.04, 1.08], 0.05), 0.04)

    def test_scale_filter_reads_tags(self):
        self.assertIn("in_color_matrix=bt709:in_range=limited", vf.scale_filter({}))
        self.assertIn("in_color_matrix=smpte170m:in_range=full",
                      vf.scale_filter({"color_space": "smpte170m", "color_range": "pc"}))


@unittest.skipUnless(vf.available(), "ffmpeg is not installed")
class Grab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.video = Path(cls.dir.name) / "t.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10", "-t", "2",
                        "-pix_fmt", "yuv420p", str(cls.video)], check=True)
        cls.info = vf.probe(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def frame(self, n):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.video), "-vf",
                               f"select=eq(n\\,{n})," + vf.scale_filter(self.info), "-frames:v", "1",
                               "-c:v", "png", "-f", "image2pipe", "-"], capture_output=True, check=True).stdout

    def test_grabs_the_frame_on_screen(self):
        for n, t in ((0, 0), (2, 0.2), (2, 0.25), (2, 0.299), (3, 0.3), (19, 1.95), (19, 30)):
            with self.subTest(t=t):
                self.assertEqual(vf.grab(self.video, t), self.frame(n))

    def test_png_at_full_size(self):
        png = vf.grab(self.video, 1)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")), (160, 120))

    def test_not_a_video(self):
        bad = Path(self.dir.name) / "bad.mp4"
        bad.write_bytes(b"not a video")
        with self.assertRaises(vf.FrameError):
            vf.grab(bad, 0)


if __name__ == "__main__":
    unittest.main()

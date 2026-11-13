"""C2PA removal: the manifest (with its small preview image) goes, every other byte stays."""
import struct
import unittest
import zlib

from c2pa_strip import PNG_SIG, strip_c2pa


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


IHDR = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
IDAT = chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
IEND = chunk(b"IEND", b"")
MANIFEST = b"jumbc2pa c2pa.thumbnail.claim \xff\xd8\xff preview \xff\xd9"


class StripC2paTests(unittest.TestCase):
    def test_png_loses_its_cabx_chunk_and_keeps_everything_else(self):
        plain = PNG_SIG + IHDR + IDAT + IEND
        self.assertEqual(strip_c2pa(PNG_SIG + IHDR + chunk(b"caBX", MANIFEST) + IDAT + IEND), plain)
        self.assertEqual(strip_c2pa(plain), plain)

    def test_jpeg_loses_its_app11_segments_and_keeps_the_scan(self):
        seg = lambda marker, data: bytes([0xFF, marker]) + struct.pack(">H", len(data) + 2) + data
        head, scan = b"\xff\xd8" + seg(0xE0, b"JFIF\x00"), seg(0xDA, b"\x01\x02") + b"\xff\xeb fake marker in data \xff\xd9"
        self.assertEqual(strip_c2pa(head + seg(0xEB, MANIFEST) + seg(0xEB, MANIFEST) + scan), head + scan)

    def test_other_data_comes_back_unchanged(self):
        for blob in (b"", b"RIFF....WEBP", b"\x00\x00\x00\x18ftypmp42"):
            self.assertEqual(strip_c2pa(blob), blob)


if __name__ == "__main__":
    unittest.main()

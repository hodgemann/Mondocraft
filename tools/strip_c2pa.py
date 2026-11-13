#!/usr/bin/env python3
"""Remove C2PA content credentials (and the small preview image inside them) from image files, in place.

Usage (from the project root):
    python3 tools/strip_c2pa.py FILE [FILE ...]

New downloads are already stripped by server.py. This repairs images saved before that, for viewers that showed
the C2PA preview instead of the image. Pixels are left exactly as they were; files without C2PA are not touched.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from c2pa_strip import strip_c2pa  # noqa: E402


def main(paths: list[str]) -> int:
    for name in paths:
        path = Path(name)
        blob = path.read_bytes()
        clean = strip_c2pa(blob)
        if clean == blob:
            print(f"{path}: no C2PA")
            continue
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(clean)
        tmp.replace(path)
        print(f"{path}: removed {len(blob) - len(clean)} bytes of C2PA")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if sys.argv[1:] else print(__doc__) or 2)

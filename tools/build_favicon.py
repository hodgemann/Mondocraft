#!/usr/bin/env python3
"""Crop the goose artwork and build the browser icon with ImageMagick.

Usage: python3 tools/build_favicon.py SOURCE.png [OUTPUT.ico]
Requires ImageMagick's `convert`; this is a development tool, never a download step.
The source artwork is left untouched. Override --crop for a different source image.
"""
import argparse
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", nargs="?", type=Path, default=Path(__file__).resolve().parents[1] / "favicon.ico")
    parser.add_argument("--crop", default="800x800+160+60")
    parser.add_argument("--sizes", default="48,32,16", help="ICO sizes, largest first")
    args = parser.parse_args()
    subprocess.run(["convert", str(args.source.resolve()), "-crop", args.crop, "+repage",
                    "-filter", "Lanczos", "-define", f"icon:auto-resize={args.sizes}", str(args.output.resolve())], check=True)


if __name__ == "__main__":
    main()

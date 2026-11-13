#!/usr/bin/env python3
"""Rebuild Windows goose icons and wizard artwork from the approved original.

Usage: python3 tools/build_windows_art.py SOURCE.png
Requires ImageMagick's convert. Leaves the original artwork unchanged.
"""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    output = ROOT / 'packaging/windows'
    for name, crop in (('app.ico', '800x800+160+60'), ('installer.ico', '1024x1024+0+0')):
        subprocess.run([sys.executable, str(ROOT / 'tools/build_favicon.py'), str(source),
                        str(output / name), '--crop', crop, '--sizes', '256,128,64,48,32,16'], check=True)
    # Keep the complete bordered square rather than stretching it into the tall panel.
    # Supply native and 200% images so the wizard stays sharp on high-DPI screens.
    for scale in (1, 2):
        for name, width, height in (('wizard', 164, 314), ('wizard-small', 58, 58)):
            suffix = '' if scale == 1 else '-2x'
            side = width * scale
            subprocess.run(['convert', str(source), '-filter', 'Lanczos', '-resize', f'{side}x{side}',
                            '-background', '#260c0c', '-gravity', 'center', '-extent', f'{side}x{height * scale}',
                            '-alpha', 'off', '-type', 'TrueColor', 'BMP3:' + str(output / f'{name}{suffix}.bmp')], check=True)


if __name__ == '__main__':
    main()

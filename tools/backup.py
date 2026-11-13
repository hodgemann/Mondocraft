#!/usr/bin/env python3
"""Archive the program to a zip file: the files in the last commit, nothing else.

Usage (from anywhere in the project):
    python3 tools/backup.py [OUTPUT.zip]

The zip holds the committed version of every tracked file. Ignored data (secrets/, config.json, prompts,
history and the others in .gitignore) and uncommitted changes are left out. Tracked private documentation
is included: this is a local backup, not a publication filter. Without OUTPUT.zip it writes
mondocraft-YYYYMMDD-HHMMSS-<commit>.zip next to the project folder.
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()


def main(argv: list[str]) -> int:
    commit = git("rev-parse", "--short", "HEAD")
    if argv:
        out = Path(argv[0]).resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = ROOT.parent / f"mondocraft-{stamp}-{commit}.zip"
    git("archive", "--format=zip", "--prefix=mondocraft/", "-o", str(out), "HEAD")
    print(f"{out} ({out.stat().st_size:,} bytes, commit {commit})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

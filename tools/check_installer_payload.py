#!/usr/bin/env python3
r"""Verify a built installer's payload against its payload-manifest.json.

Usage: python3 tools/check_installer_payload.py [VERSION]
Compares `innoextract --list` of dist/Mondocraft-VERSION-windows-x64-setup.exe
(the VERSION file's content when no argument is given) against
build/windows/dist/Mondocraft/payload-manifest.json. The payload must equal the
manifest plus payload-manifest.json itself plus the tmp/legacy-runtime.txt
dontcopy entry, exactly. Exit 0 on a match, 1 on any divergence, 2 when the
installer or manifest is missing or cannot be parsed. Run it after every
Windows build, before publication (AGENTS.md, Commits).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = re.compile(r'^\s*-\s*"([^"]+)"')


def payload_paths(listing):
    """Every path an `innoextract --list` run printed, verbatim."""
    return {match.group(1) for line in listing.splitlines() if (match := ENTRY.match(line))}


def compare(manifest, paths):
    """(missing, extra) between the manifest and the installer payload."""
    actual = set()
    for path in paths:
        actual.add(path[4:] if path.startswith('app/') else path)
    expected = set(manifest) | {'payload-manifest.json', 'tmp/legacy-runtime.txt'}
    return sorted(expected - actual), sorted(actual - expected)


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else (ROOT / 'VERSION').read_text().strip()
    installer = ROOT / 'dist' / f'Mondocraft-{version}-windows-x64-setup.exe'
    manifest_file = ROOT / 'build/windows/dist/Mondocraft/payload-manifest.json'
    if not installer.is_file():
        print('Installer not found: ' + str(installer), file=sys.stderr)
        return 2
    if not manifest_file.is_file():
        print('Manifest not found: ' + str(manifest_file), file=sys.stderr)
        return 2
    result = subprocess.run(['innoextract', '--list', str(installer)], capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr.strip() or 'innoextract failed', file=sys.stderr)
        return 2
    manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
    missing, extra = compare(manifest, payload_paths(result.stdout))
    if not missing and not extra:
        print(f'OK: {installer.name} payload matches payload-manifest.json '
              f'({len(manifest)} manifest files plus the manifest and the temp entry)')
        return 0
    for path in missing:
        print('missing from payload: ' + path)
    for path in extra:
        print('unexpected in payload: ' + path)
    return 1


if __name__ == '__main__':
    sys.exit(main())
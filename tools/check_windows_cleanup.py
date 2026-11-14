#!/usr/bin/env python3
"""Exercise the installer's actual Pascal cleanup in a disposable Windows folder.

Usage (Windows build Python): python tools/check_windows_cleanup.py --iscc PATH/ISCC.exe
Compiles a tiny harness with the production cleanup procedure and ownership list;
no shortcuts, uninstall registration, provider calls or real installation changes.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from build_windows import ROOT, PACKAGE, BUILD, sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iscc', required=True, type=Path)
    args = parser.parse_args()
    for name, digest in json.loads((PACKAGE / 'compiler.json').read_text()).items():
        assert sha256(args.iscc.parent / name) == digest, 'Pinned compiler required'
    records = dict(line.split('|') for line in (PACKAGE / 'legacy-runtime.txt').read_text().splitlines())
    payload = BUILD / 'dist/Mondocraft/runtime'
    # Use two real unchanged license files from distinct old runtime directories.
    fixtures = []
    for name, digest in records.items():
        source = payload / name
        if name.startswith('third-party/') and source.is_file() and 'license' in name.lower() and sha256(source) == digest:
            if all(Path(name).parent != Path(other).parent for other in fixtures):
                fixtures.append(name)
        if len(fixtures) == 2:
            break
    assert len(fixtures) == 2
    with tempfile.TemporaryDirectory(prefix='Mondocraft-cleanup-') as temporary:
        folder = Path(temporary)
        app = folder / 'app'
        app.mkdir()
        for name in fixtures:
            target = app / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(payload / name, target)
        modified = app / 'locales/de.json'
        modified.parent.mkdir()
        modified.write_text('modified neutral fixture')
        personal = app / Path(fixtures[0]).parent / 'personal.txt'
        personal.write_text('neutral user file')
        saved = app / 'prompts.json'
        saved.write_text('[]')
        procedure = (PACKAGE / 'Mondocraft.iss').read_text().split('procedure CurStepChanged(', 1)[1]
        recipe = folder / 'cleanup.iss'
        recipe.write_text('[Setup]\nAppName=Mondocraft cleanup check\nAppVersion=1\n'
                          f'DefaultDirName={app}\nOutputDir={folder}\nOutputBaseFilename=cleanup\n'
                          'PrivilegesRequired=lowest\nUninstallable=no\nCreateUninstallRegKey=no\n'
                          'DisableDirPage=yes\nDisableProgramGroupPage=yes\n'
                          '[Files]\nSource: "' + str(PACKAGE / 'legacy-runtime.txt') + '"; Flags: dontcopy\n'
                          '[Code]\nprocedure CurStepChanged(' + procedure)
        subprocess.run([str(args.iscc), str(recipe)], check=True, capture_output=True)
        subprocess.run([str(folder / 'cleanup.exe'), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'], check=True)
        for name in fixtures:
            assert not (app / name).exists(), 'Unchanged owned file retained'
        assert not (app / Path(fixtures[1]).parent).exists(), 'Empty legacy directory retained'
        assert personal.read_text() == 'neutral user file'
        assert modified.read_text() == 'modified neutral fixture'
        assert saved.read_text() == '[]'
        print('Native installer cleanup passed: unchanged files and empty directories removed; modified, unknown and saved files preserved.')


if __name__ == '__main__':
    main()

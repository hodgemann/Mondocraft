#!/usr/bin/env python3
r"""Build the local Windows x64 installer from persistent source, using Windows Python 3.10.

Usage (Windows): C:\Python\Python310\python.exe tools\build_windows.py --bootstrap
Then: build\windows\venv\Scripts\python.exe tools\build_windows.py --iscc PATH\ISCC.exe
Use --freeze-lock once after reviewing dependency changes. No provider calls are made.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import urllib.request
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/windows'
PACKAGE = ROOT / 'packaging/windows'
ASSETS = {
    'ffmpeg-7.0-essentials_build.zip': 'https://github.com/GyanD/codexffmpeg/releases/download/7.0/ffmpeg-7.0-essentials_build.zip',
    'innosetup-6.4.3.exe': 'https://github.com/jrsoftware/issrc/releases/download/is-6_4_3/innosetup-6.4.3.exe',
}
RUNTIME_DATA = ('index.html', 'ui_core.js', 'tooltips.js', 'themes.js', 'themes.css',
                'viewer3d.html', 'favicon.ico', 'VERSION', 'LICENSE', 'docs/setup.md',
                'providers/video_catalog.json', 'providers/meshy_catalog.json',
                'providers/wavespeed_3d_catalog.json', 'providers/venice_catalog.json')
PRIVATE_NAMES = {'config.json', 'history.jsonl', 'prompts.json', 'remix_rejections.json',
                 'prompt_rejections.json', 'model_updates.json', 'refurls.json',
                 'AGENTS.md', 'CLAUDE.md', 'TODO.md', 'UI_STYLE_BIBLE.md', 'mondo_check.md'}
# ISCC 6.4.3 over the \\wsl.localhost build path logs Compressing lines for these
# zero-byte files and then leaves them out of the payload — proven 2026-12-10 by
# diffing build logs 1.124.10-1.143.0 against `innoextract --list`. All four are
# inert: two Cython declaration stubs and two empty test-package markers that
# Python 3 namespace packages cover. Removing them before the manifest is written
# keeps payload-manifest.json identical to the installer payload;
# tools/check_installer_payload.py verifies that after every build.
DROPPED_ZERO_BYTE_FILES = (
    'runtime/spacy/pipeline/_parser_internals/__init__.pxd',
    'runtime/thinc/extra/__init__.pxd',
    'runtime/spacy/tests/lang/af/__init__.py',
    'runtime/spacy/tests/lang/th/__init__.py',
)


def run(*command):
    subprocess.run([str(x) for x in command], cwd=ROOT, check=True)


def sha256(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else _hash(stream)


def _hash(stream):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(block)
    return digest.hexdigest()


def download(name):
    cache = BUILD / 'downloads'
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / name
    hashes = json.loads((PACKAGE / 'downloads.json').read_text())
    if not target.exists():
        print('Downloading ' + name, flush=True)
        partial = target.with_suffix('.part')
        urllib.request.urlretrieve(ASSETS[name], partial)
        partial.replace(target)
    if sha256(target) != hashes[name]:
        raise ValueError('Download checksum mismatch: ' + name)
    return target


def bootstrap(environment):
    if not (environment / 'Scripts/python.exe').exists():
        venv.create(environment, with_pip=True)
    python = environment / 'Scripts/python.exe'
    run(python, '-m', 'pip', 'install', 'pip==24.3.1', 'setuptools==70.3.0', 'wheel==0.45.1')
    lock = PACKAGE / 'requirements.lock'
    run(python, '-m', 'pip', 'install', '--only-binary=:all:', '-r', lock if lock.exists() else PACKAGE / 'requirements.in')
    run(python, '-m', 'pip', 'check')
    print('Build environment ready: ' + str(python), flush=True)


def third_party():
    dest = BUILD / 'third-party'
    dest.mkdir(parents=True, exist_ok=True)
    inventory = []
    for dist in importlib.metadata.distributions():
        name = dist.metadata['Name']
        inventory.append({'name': name, 'version': dist.version,
                          'license': dist.metadata.get('License'),
                          'project_url': dist.metadata.get_all('Project-URL', [])})
        for file in dist.files or []:
            if any(word in str(file).lower() for word in ('license', 'copying', 'notice', 'copyright')) and '.dist-info' in str(file):
                source = Path(dist.locate_file(file))
                if source.is_file():
                    target = dest / name / str(file).split('.dist-info/', 1)[-1]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    shutil.copy2(python_license, dest / 'Python-LICENSE.txt')
    (dest / 'packages.json').write_text(json.dumps(inventory, indent=2), encoding='utf-8')
    ffmpeg = BUILD / 'ffmpeg'
    if not (ffmpeg / 'bin/ffmpeg.exe').exists():
        with zipfile.ZipFile(download('ffmpeg-7.0-essentials_build.zip')) as archive:
            for entry in archive.infolist():
                relative = Path(*Path(entry.filename).parts[1:])
                if '..' in relative.parts or relative.is_absolute():
                    raise ValueError('Unsafe archive path.')
                if entry.is_dir() or not relative.parts:
                    continue
                if relative.parts[0] == 'bin' and relative.name not in ('ffmpeg.exe', 'ffprobe.exe'):
                    continue
                target = ffmpeg / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open('wb') as output:
                    shutil.copyfileobj(source, output)
    notices = dest / 'FFmpeg'
    notices.mkdir(exist_ok=True)
    for file in ffmpeg.iterdir():
        if file.is_file():
            shutil.copy2(file, notices / file.name)
    (notices / 'SOURCES.txt').write_text(
        'Separate FFmpeg command-line programs, GPLv3. Used only to read reference video frames.\n'
        'Binary archive: ' + ASSETS['ffmpeg-7.0-essentials_build.zip'] + '\n'
        'Corresponding source and build configuration: https://github.com/GyanD/codexffmpeg/releases/tag/7.0\n'
        'FFmpeg source: https://github.com/FFmpeg/FFmpeg/tree/n7.0\n', encoding='utf-8')


def remove_iscc_dropped_files(folder):
    """Delete the known ISCC-dropped zero-byte files so the manifest matches the payload."""
    removed = []
    for relative in DROPPED_ZERO_BYTE_FILES:
        target = Path(folder) / relative
        if target.is_file():
            target.unlink()
            removed.append(relative)
    return removed


def audit_payload(folder):
    """Inspect only built runtime files; never open private source catalogs."""
    folder = Path(folder)
    resources = folder / 'runtime'
    if not (folder / 'Mondocraft.exe').is_file():
        raise ValueError('Missing launcher.')
    for name in RUNTIME_DATA:
        if not (resources / name).is_file():
            raise ValueError('Missing runtime data: ' + name)
    for file in folder.rglob('*'):
        relative = file.relative_to(folder)
        if file.is_symlink() or file.name in PRIVATE_NAMES or relative.parts[0] in ('secrets', 'downloads', 'workspaces', 'dev', '.git'):
            raise ValueError('Private or unsafe payload path: ' + relative.as_posix())
    stray = sorted(p.name for p in (resources / 'locales').glob('*') if p.suffix != '.json')
    if stray:
        raise ValueError('Non-language file in runtime/locales: ' + ', '.join(stray))
    if len(list((resources / 'locales').glob('*.json'))) != 56:
        raise ValueError('Incomplete language data.')
    manifest = {p.relative_to(folder).as_posix(): sha256(p) for p in sorted(folder.rglob('*'))
                if p.is_file() and p.name != 'payload-manifest.json'}
    (folder / 'payload-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return manifest


def version_resource(version):
    parts = tuple(int(x) for x in version.split('.')) + (0,)
    (BUILD / 'version.txt').write_text(
        'VSVersionInfo(ffi=FixedFileInfo(filevers=' + repr(parts) + ', prodvers=' + repr(parts) +
        ', mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), '
        "kids=[StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', 'Mondocraft'), "
        "StringStruct('ProductName', 'Mondocraft'), StringStruct('FileVersion', '" + version +
        "'), StringStruct('ProductVersion', '" + version + "')])]), VarFileInfo([VarStruct('Translation', [1033,1200])])])", encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bootstrap', action='store_true')
    parser.add_argument('--freeze-lock', action='store_true')
    parser.add_argument('--iscc', type=Path)
    parser.add_argument('--venv', type=Path, default=BUILD / 'venv', help='Dedicated build environment (use an NTFS path under WSL)')
    args = parser.parse_args()
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 10) or struct.calcsize('P') != 8:
        parser.error('Use 64-bit Windows Python 3.10.')
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.bootstrap:
        bootstrap(args.venv)
        return
    if Path(sys.prefix).resolve() != args.venv.resolve():
        parser.error('Use the dedicated build interpreter; pass its location with --venv if needed.')
    if args.freeze_lock:
        frozen = subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True)
        (PACKAGE / 'requirements.lock').write_text(frozen, encoding='utf-8', newline='\n')
        return
    if not args.iscc or not args.iscc.is_file():
        parser.error('Pass the pinned Inno Setup 6.4.3 ISCC.exe with --iscc.')
    compiler_files = json.loads((PACKAGE / 'compiler.json').read_text())
    if any(not (args.iscc.parent / name).is_file() or sha256(args.iscc.parent / name) != digest
           for name, digest in compiler_files.items()):
        parser.error('Compiler must match the pinned Inno Setup 6.4.3 files; its capacity-check paths were audited.')
    third_party()
    # Fail before a long freeze if a dependency changed its import behavior.
    run(sys.executable, '-c', 'import spacy, en_core_web_lg, cryptography; assert en_core_web_lg.load(disable=["ner"])("A carpenter repairs a gate.").has_annotation("DEP")')
    version = (ROOT / 'VERSION').read_text().strip()
    version_resource(version)
    run(sys.executable, '-m', 'PyInstaller', '--clean', '--noconfirm',
        '--workpath', BUILD / 'pyinstaller', '--distpath', BUILD / 'dist', PACKAGE / 'Mondocraft.spec')
    payload = BUILD / 'dist/Mondocraft'
    removed = remove_iscc_dropped_files(payload)
    if removed:
        print('Removed zero-byte files ISCC 6.4.3 drops from the payload: ' + ', '.join(removed), flush=True)
    manifest = audit_payload(payload)
    run(payload / 'Mondocraft.exe', '--self-check')
    run(args.iscc, '/DAppVersion=' + version, '/DBuildRoot=' + str(ROOT), PACKAGE / 'Mondocraft.iss')
    installer = ROOT / 'dist' / f'Mondocraft-{version}-windows-x64-setup.exe'
    digest = sha256(installer)
    installer.with_suffix('.exe.sha256').write_text(digest + '  ' + installer.name + '\n')
    print(json.dumps({'installer': str(installer), 'bytes': installer.stat().st_size,
                      'sha256': digest, 'runtime_files': len(manifest)}, indent=2))


if __name__ == '__main__':
    main()

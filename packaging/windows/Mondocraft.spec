# Run through tools/build_windows.py, from the repository root on Windows.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parents[1]
datas = [(str(root / name), '.') for name in (
    'index.html', 'ui_core.js', 'tooltips.js', 'themes.js', 'themes.css',
    'viewer3d.html', 'favicon.ico', 'VERSION', 'LICENSE')]
# Language files only: locales/ also holds the development-only GLOSSARY.md.
datas += [(str(path), 'locales') for path in sorted((root / 'locales').glob('*.json'))]
datas += [(str(root / 'docs/setup.md'), 'docs')]
datas += [(str(root / 'providers' / name), 'providers') for name in (
    'video_catalog.json', 'meshy_catalog.json', 'wavespeed_3d_catalog.json', 'venice_catalog.json')]
datas += [(str(root / 'build/windows/third-party'), 'third-party')]
datas += [(str(root / 'build/windows/ffmpeg/bin' / name), 'bin') for name in ('ffmpeg.exe', 'ffprobe.exe')]
binaries = []
hiddenimports = collect_submodules('providers') + ['mcp_server']
for package in ('spacy', 'thinc', 'en_core_web_lg'):
    data, binary, hidden = collect_all(package)
    datas += data
    binaries += binary
    hiddenimports += hidden
datas += copy_metadata('spacy', recursive=True)

a = Analysis([str(root / 'windows_entry.py')], pathex=[str(root)],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=['tkinter', 'pytest', 'IPython', 'matplotlib', 'torch', 'tensorflow'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Mondocraft',
          console=True, contents_directory='runtime', upx=False,
          icon=str(root / 'packaging/windows/app.ico'), version=str(root / 'build/windows/version.txt'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Mondocraft')

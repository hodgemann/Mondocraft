# Windows installer

[Setup](setup.md) · [Development](development.md)

`Mondocraft-VERSION-windows-x64-setup.exe` installs for the current user, without an
administrator prompt. Choose the installation folder or accept
`%LOCALAPPDATA%\Programs\Mondocraft`. The folder must be writable by that user.
The Start menu shortcut opens `Mondocraft.exe`; a desktop shortcut is optional.
The program uses the cropped goose icon. Setup uses the bordered goose artwork
for its file icon, welcome and completion panels, and wizard header.

The installer includes Python, cryptography, every provider module, all languages,
the 3D viewer, spaCy and the large English Remix model, and FFmpeg/ffprobe for
reference-frame extraction. No Python installation or WSL is needed on the target
computer. Closing the console quits the program. Opening it again while it is
running opens its browser page. `Mondocraft.exe --port 9000` overrides the saved
port; `PORT` is also supported. `Mondocraft.exe --mcp` runs the existing MCP stdio
service, with its existing consent caps and separate-process behavior.

When testing beside a WSL or source copy on the same PC, use
`Mondocraft.exe --port 9000`, or stop the other copy first. Both copies default
to port 8765; a launcher opens an existing Mondocraft server on its chosen port.

This build targets **64-bit Windows 8.1 and newer**. Windows 8.0 and 32-bit Windows
are excluded. Compatibility on the older PC must be checked there; packaging
checks on a newer Windows system do not establish compatibility on Windows 8.1.
The runtime uses Windows Python 3.10 and cryptography 42.0.5 to retain the older
Windows target. Do not upgrade cryptography to a wheel built with Rust 1.78+.

## Uninstall and updates

Uninstall from Windows Settings or Control Panel. Close Mondocraft first.
Program files, shortcuts, root settings, API credentials, history and caches are
removed. The uninstall question defaults to **No**: keep generated files and
saved prompts. Silent uninstall also keeps them. The prompt encryption key
`secrets/prompts.key` stays with retained saved prompts so they remain readable.
Choosing Yes deletes `downloads`, `prompts.json` and `workspaces` inside the
installation folder, and the prompt key. Files in external folders are kept.

Bundled dependencies and page assets live in `runtime`; the executable and saved work
stay in the installation home. Version 1.124.10 removes unchanged runtime files
from the flat 1.123.1 layout on upgrade. Modified files and unknown files are kept;
old runtime directories are removed only when empty.

Install a later version into the same folder to update. Setup retains files
created by the app. Never add personal files to the packaged runtime.

## Repeatable local build

Build from the persistent source repository. Use 64-bit Windows Python 3.10 and
the pinned Inno Setup 6.4.3 compiler. The `build/` and `dist/` folders are ignored.
Runtime data uses an explicit list in `packaging/windows/Mondocraft.spec`; source
is imported as Python modules rather than copied recursively. Private documents,
settings, credentials, workspaces and generated outputs are excluded.

```powershell
C:\Python\Python310\python.exe tools\build_windows.py --bootstrap
build\windows\venv\Scripts\python.exe tools\build_windows.py --iscc 'PATH\ISCC.exe'
```

On WSL, keep the Windows dependency environment and compiler on NTFS: pass the
same `--venv` directory to bootstrap and build. Source, PyInstaller work files,
payload and final installer remain in the persistent repository. A Windows venv
on WSL's case-sensitive filesystem cannot reliably find its site-packages.

The bootstrap uses `packaging/windows/requirements.lock`, including the English
model wheel's checksum. To review dependency updates, change `requirements.in`,
resolve it in a fresh environment and use `--freeze-lock`; review the resulting
lock before building. Download checksums for FFmpeg 7.0 and the compiler are in
`packaging/windows/downloads.json`. Install the pinned compiler from its official
release; `download('innosetup-6.4.3.exe')` in the build helper verifies the cached
installer against the recorded checksum. The helper refuses another compiler
version because its disk-access behavior has not been audited. `compiler.json`
pins the compiler and setup-engine files themselves, including the engine used
by the uninstaller.

The builder preserves third-party notices and package versions in `third-party/`,
checks payload exclusions and data completeness, records every runtime file's
SHA-256 in `payload-manifest.json`, and runs `Mondocraft.exe --self-check` before
compiling Setup. That offline check loads the packaged English parser, encryption,
providers and video-frame tools and starts one harmless frozen Python worker.
It starts no server, reads no user catalog and calls no provider. The resulting
installer gets a versioned filename and `.exe.sha256` file under `dist/`.
Build repeatability means the same pinned inputs and recipe; PE timestamps and
compiler metadata mean installers are not promised to be byte-identical.

Run focused source checks in an isolated copy prepared with
`tools/prepare_checks.py`, following the project's private-file backup rules:

```sh
python -m unittest discover -s tests -p test_windows_package.py
```

Run `tools/check_windows_cleanup.py --iscc PATH/ISCC.exe` with the Windows build
Python to exercise the production upgrade-cleanup procedure in a disposable
folder. It verifies unchanged-file and empty-directory removal, and preservation
of modified files, unknown files and saved prompts, without changing the real
installation or registering an uninstaller.

Regenerate the icons from the approved artwork, without altering the original:

```sh
python3 tools/build_favicon.py SOURCE.png packaging/windows/app.ico --sizes 256,128,64,48,32,16
python3 tools/build_favicon.py SOURCE.png packaging/windows/installer.ico --crop 1024x1024+0+0 --sizes 256,128,64,48,32,16
```

`python3 tools/build_windows_art.py SOURCE.png` rebuilds both icons and the standard
wizard panel/header images, including 200% images for high-DPI displays.

## No drive-capacity probes

No installer or launcher script enumerates drives or queries their capacity or
free space. Cached information is acceptable; waking a drive for that information
is forbidden. The installer uses Inno's standard `CreateInputDirPage` control with
its built-in folder Browse dialog. The page preserves destination choice without
the built-in directory page's free-space check. Opening Browse is a user action;
the installer does not open it or scan other drives automatically.

In the pinned compiler's source, the only automatic callers of
`GetSpaceOnNearestMountPoint` are `CheckSelectDirPage` and
`CheckSelectComponentsPage` in `Setup.WizardForm.pas`. `DisableDirPage=yes` skips
the first; having no `[Components]` section skips the second. Skipped pages do not
run their Next-button checks, in interactive or silent installation. The custom
page only sets `WizardForm.DirEdit.Text`; the existing page-transition code
copies that into the installation destination. Do not enable either built-in
page, add capacity-query script calls or change compiler without re-auditing.
The source regression checks pin these constraints. Physical drive sleep is a
manual check on the target PC.

Primary sources:

- [Inno Setup 6.4.3 wizard source](https://github.com/jrsoftware/issrc/blob/is-6_4_3/Projects/Src/Setup.WizardForm.pas)
- [Inno Setup input-directory page](https://jrsoftware.org/ishelp/topic_isxfunc_createinputdirpage.htm)
- [PyInstaller 6.11.1 Windows requirements](https://pyinstaller.org/en/v6.11.1/requirements.html)
- [Python 3.10 Windows support](https://docs.python.org/3.10/using/windows.html)
- [FFmpeg build archive](https://github.com/GyanD/codexffmpeg/releases/tag/7.0)

The package is unsigned. Installation and the app have been checked on Windows 11;
Windows 8.1 compatibility remains a target-PC check.

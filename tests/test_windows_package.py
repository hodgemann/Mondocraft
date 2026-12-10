"""Offline checks: python -m unittest discover -s tests -p test_windows_package.py."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import windows_runtime as launcher

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build_windows', ROOT / 'tools/build_windows.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
spec = importlib.util.spec_from_file_location('check_installer_payload', ROOT / 'tools/check_installer_payload.py')
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class LauncherTests(unittest.TestCase):
    def test_port_precedence_and_bounds_without_writes(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True):
            root = Path(temporary)
            self.assertEqual(launcher.configured_port(root), 8765)
            config = root / 'config.json'
            config.write_text('{"listen_port": 9123}')
            before = config.stat().st_mtime_ns
            self.assertEqual(launcher.configured_port(root), 9123)
            with patch.dict(os.environ, {'PORT': '9234'}):
                self.assertEqual(launcher.configured_port(root), 9234)
                self.assertEqual(launcher.configured_port(root, 9345), 9345)
            self.assertEqual(config.stat().st_mtime_ns, before)
            for bad in (0, 65536, 'broken'):
                with self.assertRaises(ValueError):
                    launcher.port_number(bad)

    def test_existing_instance_opens_browser_without_starting_server(self):
        lock, server = Mock(existing=True), Mock()
        with patch.object(launcher, 'ready', return_value=True), patch.object(launcher.webbrowser, 'open') as opened:
            self.assertEqual(launcher.launch(Path('app'), 8765, server, lambda root: lock), 0)
        server.assert_not_called()
        opened.assert_called_once_with('http://127.0.0.1:8765')
        lock.close.assert_called_once()

    def test_unrelated_listener_is_never_used_or_killed(self):
        lock, server = Mock(existing=False), Mock()
        with patch.object(launcher, 'ready', return_value=False), patch.object(launcher, 'occupied', return_value=True), patch.object(launcher.webbrowser, 'open') as opened:
            with self.assertRaisesRegex(RuntimeError, 'another program'):
                launcher.launch(Path('app'), 8765, server, lambda root: lock)
        server.assert_not_called()
        opened.assert_not_called()
        lock.close.assert_called_once()

    def test_new_instance_starts_once_and_opens_after_readiness(self):
        lock = Mock(existing=False)
        started = threading.Event()
        browser_open = threading.Event()
        def server(port):
            self.assertEqual(port, 9123)
            started.set()
            self.assertTrue(browser_open.wait(3))
        def open_browser(url):
            self.assertTrue(started.is_set())
            self.assertEqual(url, 'http://127.0.0.1:9123')
            browser_open.set()
        with patch.object(launcher, 'ready', side_effect=lambda port: started.is_set()), patch.object(launcher, 'occupied', return_value=False), patch.object(launcher.webbrowser, 'open', side_effect=open_browser):
            self.assertEqual(launcher.launch(Path('app'), 9123, server, lambda root: lock), 0)
        lock.close.assert_called_once()

    def test_concurrent_start_waits_instead_of_starting_twice(self):
        lock, server = Mock(existing=True), Mock()
        with patch.object(launcher, 'ready', return_value=False), patch.object(launcher, 'wait_and_open', return_value=True):
            self.assertEqual(launcher.launch(Path('app'), 8765, server, lambda root: lock), 0)
        server.assert_not_called()
        lock.close.assert_called_once()

    def test_failed_start_releases_mutex(self):
        lock = Mock(existing=False)
        with patch.object(launcher, 'ready', return_value=False), patch.object(launcher, 'occupied', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'failed'):
                launcher.launch(Path('app'), 8765, Mock(side_effect=RuntimeError('failed')), lambda root: lock)
        lock.close.assert_called_once()

    def test_readiness_requires_mondocraft_json_and_no_proxy(self):
        response = Mock(status=200, headers={'Server': 'mondocraft Python/3.10'})
        response.read.return_value = b'[]'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch.object(launcher.urllib.request, 'build_opener', return_value=opener) as factory:
            self.assertTrue(launcher.ready(8765))
            self.assertEqual(factory.call_args.args[0].proxies, {})
            response.headers['Server'] = 'another-app'
            self.assertFalse(launcher.ready(8765))
            response.headers['Server'] = 'mondocraft Python/3.10'
            response.read.return_value = b'<html>Error</html>'
            self.assertFalse(launcher.ready(8765))


class PackageTests(unittest.TestCase):
    def payload(self, folder):
        (folder / 'Mondocraft.exe').write_text('launcher')
        folder = folder / 'runtime'
        for name in builder.RUNTIME_DATA:
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('fixture')
        (folder / 'locales').mkdir()
        for index in range(56):
            (folder / 'locales' / f'{index}.json').write_text('{}')

    def test_payload_manifest_and_private_file_refusal(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            self.payload(folder)
            manifest = builder.audit_payload(folder)
            self.assertEqual(manifest['runtime/VERSION'], builder.sha256(folder / 'runtime/VERSION'))
            (folder / 'config.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'Private'):
                builder.audit_payload(folder)

    def test_missing_viewer_and_language_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            self.payload(folder)
            (folder / 'runtime/locales/0.json').unlink()
            with self.assertRaisesRegex(ValueError, 'language'):
                builder.audit_payload(folder)
            (folder / 'runtime/viewer3d.html').unlink()
            with self.assertRaisesRegex(ValueError, 'viewer3d'):
                builder.audit_payload(folder)

    def test_development_files_under_locales_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            self.payload(folder)
            (folder / 'runtime/locales/GLOSSARY.md').write_text('# glossary')
            with self.assertRaisesRegex(ValueError, 'GLOSSARY.md'):
                builder.audit_payload(folder)

    def test_iscc_dropped_zero_byte_files_are_removed_before_the_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            self.payload(folder)
            for relative in builder.DROPPED_ZERO_BYTE_FILES:
                target = folder / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('')
            sibling = folder / 'runtime/spacy/lang/af/__init__.py'
            sibling.parent.mkdir(parents=True, exist_ok=True)
            sibling.write_text('real module')
            removed = builder.remove_iscc_dropped_files(folder)
            self.assertEqual(sorted(removed), sorted(builder.DROPPED_ZERO_BYTE_FILES))
            for relative in builder.DROPPED_ZERO_BYTE_FILES:
                self.assertFalse((folder / relative).exists())
            self.assertTrue(sibling.is_file())
            self.assertEqual(builder.remove_iscc_dropped_files(folder), [])
            manifest = builder.audit_payload(folder)
            self.assertNotIn('runtime/thinc/extra/__init__.pxd', manifest)
            self.assertNotIn('runtime/spacy/tests/lang/af/__init__.py', manifest)

    def test_payload_check_accepts_an_exact_match(self):
        manifest = {'Mondocraft.exe': 'x', 'runtime/VERSION': 'y'}
        listing = ('Listing "Mondocraft" - setup data version 6.4.3 (unicode)\n'
                   ' - "app/Mondocraft.exe" (1.0 MiB)\n'
                   ' - "app/runtime/VERSION" (1.0 B)\n'
                   ' - "app/payload-manifest.json" (1.0 B)\n'
                   ' - "tmp/legacy-runtime.txt" [temp] (1.0 B)\n'
                   'Done.\n')
        self.assertEqual(checker.compare(manifest, checker.payload_paths(listing)), ([], []))

    def test_payload_check_flags_missing_and_unexpected_files(self):
        manifest = {'Mondocraft.exe': 'x', 'runtime/VERSION': 'y',
                    'runtime/spacy/tests/lang/af/__init__.py': 'z'}
        listing = (' - "app/Mondocraft.exe" (1.0 MiB)\n'
                   ' - "app/payload-manifest.json" (1.0 B)\n'
                   ' - "tmp/legacy-runtime.txt" [temp] (1.0 B)\n'
                   ' - "app/unexpected.pyd" (1.0 B)\n')
        missing, extra = checker.compare(manifest, checker.payload_paths(listing))
        self.assertEqual(missing, ['runtime/VERSION', 'runtime/spacy/tests/lang/af/__init__.py'])
        self.assertEqual(extra, ['unexpected.pyd'])

    def test_spec_collects_only_language_json(self):
        spec = (Path(builder.__file__).resolve().parents[1] / 'packaging/windows/Mondocraft.spec').read_text()
        self.assertNotIn("(str(root / 'locales'), 'locales')", spec)
        self.assertIn("(root / 'locales').glob('*.json')", spec)

    def test_legacy_cleanup_contains_only_exact_owned_files(self):
        from pathlib import PurePosixPath
        import re
        for line in (ROOT / 'packaging/windows/legacy-runtime.txt').read_text().splitlines():
            name, digest = line.split('|')
            self.assertFalse(PurePosixPath(name).is_absolute())
            self.assertNotIn('..', PurePosixPath(name).parts)
            self.assertNotIn(name, builder.PRIVATE_NAMES)
            self.assertNotIn(name.split('/')[0], ('runtime', 'secrets', 'workspaces', 'downloads'))
            self.assertRegex(digest, r'^[a-f0-9]{64}$')
        source = (ROOT / 'packaging/windows/Mondocraft.iss').read_text()
        self.assertIn("StringChangeEx(Relative, '/', '\\', True)", source)
        self.assertIn('GetSHA256OfFile(FileName), Digest', source)
        self.assertIn('RemoveDir(Dirs[I])', source)
        self.assertNotIn('DelTree(Folder', source)

    def test_capacity_checks_stay_unreachable_and_folder_choice_remains(self):
        source = (ROOT / 'packaging/windows/Mondocraft.iss').read_text()
        active = '\n'.join(line for line in source.splitlines() if not line.lstrip().startswith((';', '{')))
        self.assertIn('DisableDirPage=yes', active)
        self.assertNotIn('[Components]', active)
        self.assertIn('CreateInputDirPage(', active)
        self.assertIn('WizardForm.DirEdit.Text := Folder', active)
        for forbidden in ('GetSpaceOnDisk(', 'GetSpaceOnDisk64(', 'GetLogicalDrives(', 'GetDiskFreeSpace'):
            self.assertNotIn(forbidden, active)
        self.assertIn('MB_YESNO or MB_DEFBUTTON2', active)
        self.assertIn('if not UninstallSilent then', active)
        self.assertIn('not DeleteWork', active)
        self.assertIn("CompareText(FindRec.Name, 'prompts.key')", active)

    def test_icons_have_distinct_multi_size_images(self):
        import struct
        icons = []
        for name in ('app.ico', 'installer.ico'):
            data = (ROOT / 'packaging/windows' / name).read_bytes()
            reserved, kind, count = struct.unpack_from('<HHH', data)
            self.assertEqual((reserved, kind), (0, 1))
            self.assertEqual(count, 6)
            icons.append(data)
        self.assertNotEqual(*icons)

    def test_goose_artwork_is_used_on_wizard_pages_as_well_as_file_icon(self):
        import struct
        source = (ROOT / 'packaging/windows/Mondocraft.iss').read_text()
        self.assertIn('SetupIconFile=installer.ico', source)
        self.assertIn('WizardImageFile=wizard.bmp,wizard-2x.bmp', source)
        self.assertIn('WizardSmallImageFile=wizard-small.bmp,wizard-small-2x.bmp', source)
        for name, dimensions in (('wizard.bmp', (164, 314)), ('wizard-2x.bmp', (328, 628)),
                                 ('wizard-small.bmp', (58, 58)), ('wizard-small-2x.bmp', (116, 116))):
            data = (ROOT / 'packaging/windows' / name).read_bytes()
            self.assertEqual(data[:2], b'BM')
            self.assertEqual(struct.unpack_from('<ii', data, 18), dimensions)


if __name__ == '__main__':
    unittest.main()

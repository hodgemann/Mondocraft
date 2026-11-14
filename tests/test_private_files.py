"""Synthetic private files only: python -m unittest discover -s tests -p test_private_files.py."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import private_files as pf


class PrivateFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / 'secrets'
        self.path = self.directory / 'sample.key'

    def test_sid_policy_and_inheritance(self):
        sid = 'S-1-5-21-123-456-789-1001'
        self.assertEqual(pf._policy(sid, False),
                         f'D:P(A;;FA;;;{sid})(A;;FA;;;S-1-5-18)(A;;FA;;;S-1-5-32-544)')
        self.assertEqual(pf._policy(sid, True).count(';OICI;'), 3)
        self.assertNotIn('OICI', pf._policy(sid, False))

    @unittest.skipIf(os.name == 'nt', 'POSIX modes and symlinks')
    def test_modes_repeat_and_no_program_root_changes(self):
        before = self.root.stat().st_mode
        self.directory.mkdir(mode=0o755)
        for value in (b'first', b'second'):
            pf.atomic_write(self.path, value, self.directory)
            self.assertEqual(self.path.read_bytes(), value)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(before, self.root.stat().st_mode)
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    @unittest.skipIf(os.name == 'nt', 'POSIX umask')
    def test_private_stage_mode_is_exact_even_under_restrictive_umask(self):
        mask = os.umask(0o777)
        try:
            pf.atomic_write(self.path, b'new', self.directory)
        finally:
            os.umask(mask)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)

    def test_replace_failure_preserves_original_and_removes_stage(self):
        pf.atomic_write(self.path, b'old', self.directory)
        with patch.object(Path, 'replace', side_effect=PermissionError('replace denied')):
            with self.assertRaises(PermissionError):
                pf.atomic_write(self.path, b'new', self.directory)
        self.assertEqual(self.path.read_bytes(), b'old')
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_partial_write_failure_removes_owned_stage(self):
        self.directory.mkdir()
        stage = self.directory / 'sample.restore-new'
        class Broken:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def write(self, data):
                raise OSError('write failed')
        real = os.fdopen
        def broken(fd, mode):
            real(fd, mode).close()
            return Broken()
        with patch.object(pf.os, 'fdopen', broken), self.assertRaises(OSError):
            pf.stage(stage, b'new', self.directory)
        self.assertFalse(stage.exists())

    def test_stage_copies_path_and_cleans_up_on_copy_failure(self):
        source = self.root / 'source'
        source.write_bytes(b'synthetic restored bytes')
        pf.atomic_write(self.path, source, self.directory)
        self.assertEqual(self.path.read_bytes(), source.read_bytes())
        with patch.object(pf.shutil, 'copyfileobj', side_effect=OSError('copy failed')):
            with self.assertRaises(OSError):
                pf.atomic_write(self.path, source, self.directory)
        self.assertEqual(self.path.read_bytes(), source.read_bytes())
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_stale_stage_is_never_overwritten_or_removed(self):
        self.directory.mkdir()
        stage = self.directory / 'sample.restore-new'
        stage.write_bytes(b'other attempt')
        with self.assertRaises(FileExistsError):
            pf.stage(stage, b'new', self.directory)
        self.assertEqual(stage.read_bytes(), b'other attempt')

    @unittest.skipIf(os.name == 'nt', 'POSIX links')
    def test_outside_links_and_hardlinks_leave_targets_untouched(self):
        outside = self.root / 'outside'
        outside.mkdir()
        target = outside / 'target'
        target.write_bytes(b'original')
        mode = target.stat().st_mode
        self.directory.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(PermissionError):
            pf.atomic_write(self.path, b'new', self.directory)
        self.directory.unlink()
        self.directory.mkdir()
        for link in ('symbolic', 'hard'):
            if link == 'symbolic':
                self.path.symlink_to(target)
            else:
                os.link(target, self.path)
            with self.assertRaises(PermissionError):
                pf.protect_existing(self.path, self.directory)
            with self.assertRaises(PermissionError):
                pf.atomic_write(self.path, b'new', self.directory)
            self.path.unlink()
        with self.assertRaises(PermissionError):
            pf.protect_existing(target, self.directory)
        self.assertEqual(target.read_bytes(), b'original')
        self.assertEqual(target.stat().st_mode, mode)

    def test_reparse_attribute_rejected(self):
        from types import SimpleNamespace
        fake = SimpleNamespace(st_mode=0o100600, st_nlink=1, st_file_attributes=0x400)
        with patch.object(Path, 'lstat', return_value=fake), self.assertRaises(PermissionError):
            pf._checked(self.path)

    def test_windows_directory_security_precedes_staging_and_failure_propagates(self):
        self.directory.mkdir()
        events = []
        class Windows:
            def __init__(self):
                from unittest.mock import Mock
                self.k = Mock()
                self.k.CreateDirectoryW.return_value = True
            @contextmanager
            def attributes(self, directory):
                events.append('descriptor')
                yield None
            def open(self, path, pin=False):
                if not pin:
                    events.append('open')
                return 123
            def restrict(self, handle, directory):
                events.append('restrict')
                raise PermissionError('ACL denied')
        with patch.object(pf, 'WINDOWS', True), patch.object(pf, '_Windows', Windows), patch.object(pf, 'stage') as stage:
            with self.assertRaises(PermissionError):
                pf.atomic_write(self.path, b'new', self.directory)
            stage.assert_not_called()
        self.assertEqual(events, ['descriptor', 'open', 'restrict'])

    def test_windows_stage_checks_descriptor_before_bytes_and_cleans_failure(self):
        import sys
        from types import SimpleNamespace
        self.directory.mkdir()
        path = self.directory / 'sample.restore-new'
        events = []
        class Windows:
            k = SimpleNamespace(CloseHandle=os.close)
            @contextmanager
            def attributes(self, directory):
                self_test.assertFalse(directory)
                events.append('descriptor')
                yield None
            def open(self, target, create=False, attributes=None):
                self_test.assertTrue(create)
                events.append('create')
                return os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            def verify(self, handle, directory):
                self_test.assertEqual(path.read_bytes(), b'')
                events.append('verify')
        self_test = self
        def transfer(handle, flags):
            events.append('stream')
            return handle
        with patch.object(pf, 'WINDOWS', True), patch.object(pf, '_Windows', Windows), \
                patch.dict(sys.modules, {'msvcrt': SimpleNamespace(open_osfhandle=transfer)}), \
                patch.object(os, 'O_BINARY', 0, create=True):
            pf.stage(path, b'new', self.directory)
            self.assertEqual(events, ['descriptor', 'create', 'verify', 'stream'])
            self.assertEqual(path.read_bytes(), b'new')
            path.unlink()
            with patch.object(Windows, 'verify', side_effect=PermissionError('ACL not retained')):
                with self.assertRaises(PermissionError):
                    pf.stage(path, b'new', self.directory)
            self.assertFalse(path.exists())

    def test_atomic_collision_does_not_remove_another_attempt(self):
        self.directory.mkdir()
        collision = self.directory / 'sample.key.fixed.tmp'
        collision.write_bytes(b'other attempt')
        with patch.object(pf.secrets, 'token_hex', return_value='fixed'), self.assertRaises(FileExistsError):
            pf.atomic_write(self.path, b'new', self.directory)
        self.assertEqual(collision.read_bytes(), b'other attempt')

    def test_ordinary_write_does_not_touch_secret_acls(self):
        other = self.root / 'workspace' / 'prompts.json'
        with patch.object(pf, '_Windows', side_effect=AssertionError('not a secret')):
            pf.atomic_write(other, b'neutral')
        self.assertEqual(other.read_bytes(), b'neutral')

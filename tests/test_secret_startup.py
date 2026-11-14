"""Synthetic startup ACL migration: python -m unittest discover -s tests -p test_secret_startup.py."""
from contextlib import ExitStack
import ast
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import private_files as pf


class SecretStartupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / 'secrets'
        self.secure = set()
        self.changed = []
        self.denied = set()
        test = self

        class Windows:
            k = Mock()
            def open(self, path, directory=True, pin=False):
                path = Path(path)
                if path in test.denied:
                    raise PermissionError(f'Access denied: {path}')
                return path
            def is_private(self, handle, directory):
                return handle in test.secure
            def restrict(self, handle, directory):
                test.changed.append(handle)
                test.secure.add(handle)
        self.win = Windows
        self.addCleanup(patch.stopall)
        patch.object(pf, 'WINDOWS', True).start()
        patch.object(pf, '_Windows', Windows).start()

    def test_absent_directory_is_not_created(self):
        pf.harden_existing(self.directory)
        self.assertFalse(self.directory.exists())
        self.assertEqual(self.changed, [])
        self.win.k.CloseHandle.assert_not_called()

    def test_empty_directory_and_idempotent_second_start(self):
        self.directory.mkdir()
        pf.harden_existing(self.directory)
        pf.harden_existing(self.directory)
        self.assertEqual(self.changed, [self.directory])

    def test_legacy_mixed_and_scratch_files_preserve_bytes_times_and_skip_subdirs(self):
        self.directory.mkdir()
        names = ['prompts.key', 'api-connections.json', 'provider.key',
                 'provider.key.restore-old', 'provider.key.restore-new',
                 'provider.key.12345678.tmp', 'other-file']
        files = [self.directory / name for name in names]
        for path in files:
            path.write_bytes(b'synthetic secret')
        subdir = self.directory / 'unrelated'
        subdir.mkdir()
        nested = subdir / 'nested.key'
        nested.write_bytes(b'do not traverse')
        files.append(nested)
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
        self.secure.add(files[0])
        pf.harden_existing(self.directory)
        self.assertEqual(set(self.changed), {self.directory, *files[1:-1]})
        changes = list(self.changed)
        pf.harden_existing(self.directory)
        self.assertEqual(self.changed, changes)
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files})
        self.assertNotIn(subdir, self.secure)

    def test_inaccessible_foreign_file_partial_failure_and_retry(self):
        self.directory.mkdir()
        first, foreign = (self.directory / n for n in ('a.key', 'z.key'))
        first.write_bytes(b'first')
        foreign.write_bytes(b'foreign owner bytes')
        self.denied.add(foreign)
        with self.assertRaisesRegex(PermissionError, 'Could not protect existing secrets.*Access denied'):
            pf.harden_existing(self.directory)
        self.assertEqual(self.changed, [self.directory, first])
        self.assertEqual(foreign.read_bytes(), b'foreign owner bytes')
        self.denied.clear()
        pf.harden_existing(self.directory)
        self.assertEqual(self.changed, [self.directory, first, foreign])
        self.assertEqual(first.read_bytes(), b'first')
        self.assertEqual(foreign.read_bytes(), b'foreign owner bytes')

    def test_directory_access_denied_never_changes_children(self):
        self.directory.mkdir()
        self.denied.add(self.directory)
        with self.assertRaisesRegex(PermissionError, 'Access denied'):
            pf.harden_existing(self.directory)
        self.assertEqual(self.changed, [])

    def test_posix_does_not_inspect_or_migrate(self):
        with patch.object(pf, 'WINDOWS', False), patch.object(Path, 'lstat', side_effect=AssertionError):
            pf.harden_existing(self.directory)

    def test_links_at_directory_child_and_ancestor_are_rejected(self):
        outside = self.root / 'outside'
        outside.mkdir()
        target = outside / 'target.key'
        target.write_bytes(b'untouched')
        before = target.stat()
        self.directory.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(PermissionError):
            pf.harden_existing(self.directory)
        self.directory.unlink()
        self.directory.mkdir()
        for destination in (target, outside):
            link = self.directory / 'link'
            link.symlink_to(destination, target_is_directory=destination.is_dir())
            with self.assertRaises(PermissionError):
                pf.harden_existing(self.directory)
            link.unlink()
        ancestor = self.root / 'ancestor'
        ancestor.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(PermissionError):
            pf.harden_existing(ancestor / 'secrets')
        self.assertEqual(target.read_bytes(), b'untouched')
        self.assertEqual(target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertNotIn(outside, self.secure)
        self.assertNotIn(target, self.secure)

    def test_reparse_point_attribute_rejected_before_open(self):
        from types import SimpleNamespace
        self.directory.mkdir()
        child = self.directory / 'junction'
        child.mkdir()
        original = Path.lstat
        def tagged(path):
            if path == child:
                return SimpleNamespace(st_mode=0o040755, st_file_attributes=0x400)
            return original(path)
        with patch.object(Path, 'lstat', tagged), self.assertRaises(PermissionError):
            pf.harden_existing(self.directory)
        self.assertNotIn(child, self.secure)


class StartupOrderingTests(unittest.TestCase):
    def test_main_calls_hardening_before_any_workspace_or_credential_read(self):
        import server
        import mcp_server
        class Stop(Exception):
            pass
        for main in (server.main, mcp_server.main):
            events = []
            with self.subTest(main=main.__module__), ExitStack() as stack:
                stack.enter_context(patch('sys.argv', ['mondocraft']))
                stack.enter_context(patch.object(server, 'configure_output_streams'))
                stack.enter_context(patch.object(server.private_files, 'harden_existing',
                                                side_effect=lambda p: events.append(('harden', p))))
                for name in ('load_config', 'use_workspace', 'load_history', 'auto_unlock', '_api_connections'):
                    def read(*args, _name=name, **kwargs):
                        events.append((_name, None))
                        raise Stop()
                    stack.enter_context(patch.object(server, name, side_effect=read))
                with self.assertRaises(Stop):
                    main()
                self.assertEqual(events[0], ('harden', server._secrets_dir()))
                self.assertEqual(len(events), 2)

    def test_permission_failure_stops_both_entry_points_without_stdout(self):
        import server
        import mcp_server
        for main in (server.main, mcp_server.main):
            with self.subTest(main=main.__module__), ExitStack() as stack:
                stack.enter_context(patch('sys.argv', ['mondocraft']))
                stack.enter_context(patch.object(server, 'configure_output_streams'))
                out = stack.enter_context(patch('sys.stdout', new_callable=io.StringIO))
                stack.enter_context(patch.object(server.private_files, 'harden_existing',
                                                side_effect=PermissionError('synthetic ACL access denied')))
                reads = [stack.enter_context(patch.object(server, name)) for name in
                         ('load_config', 'use_workspace', 'load_history', 'auto_unlock', '_api_connections')]
                with self.assertRaisesRegex(PermissionError, 'synthetic ACL access denied'):
                    main()
                for read in reads:
                    read.assert_not_called()
                self.assertEqual(out.getvalue(), '')

    def test_hardening_calls_only_in_main_not_import_or_arbitrary_reads(self):
        for filename in ('server.py', 'mcp_server.py'):
            tree = ast.parse(Path(filename).read_text())
            def walk(node, scope=None):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scope = node.name
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'harden_existing':
                    self.assertEqual(scope, 'main', filename)
                for child in ast.iter_child_nodes(node):
                    walk(child, scope)
            walk(tree)

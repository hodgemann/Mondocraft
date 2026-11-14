#!/usr/bin/env python3
"""Opt-in native ACL check: python tools/check_windows_private_files.py

Run with Windows Python from a source checkout. Creates only its own disposable
Windows temp directory; never accepts an installation/secrets path. Checks actual
helper ACLs and the actual server restore function (loaded by AST to avoid server
imports/dependencies). No API calls or user files. Fails on unsupported ACL storage.
"""
import ast
from contextlib import ExitStack
import ctypes
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import private_files as pf


def restore_function(directory):
    tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_apply_plan')
    scope = {'Path': Path, 'ExitStack': ExitStack, 'private_files': pf, '_secrets_dir': lambda: directory}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'server.py', 'exec'), scope)
    return scope['_apply_plan']


def assert_acl(path, directory=False):
    win = pf._Windows()
    # Verification uses the real OS security descriptor, not chmod's mode projection.
    handle = win.k.CreateFileW(str(path), 0x20080, 0, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        win.verify(handle, directory)
        text = win.sddl(handle)
        assert ';;;BU)' not in text and ';;;WD)' not in text, text
        assert text.startswith('D:P'), text
    finally:
        win.k.CloseHandle(handle)


def set_test_dacl(path, text):
    """Deliberately broaden only a disposable test object, never an installation."""
    win = pf._Windows()
    with win.descriptor(text) as sd:
        present, defaulted, acl = pf.W.BOOL(), pf.W.BOOL(), ctypes.c_void_p()
        win.check(win.a.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)))
        h = win.k.CreateFileW(str(path), 0x60080, 0, None, 3, 0x02200000, None)
        if h == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            error = win.a.SetSecurityInfo(h, 1, 0x80000004, None, None, acl, None)
            if error:
                raise ctypes.WinError(error)
        finally:
            win.k.CloseHandle(h)


def main():
    if os.name != 'nt':
        raise SystemExit('Run this opt-in check with native Windows Python.')
    with tempfile.TemporaryDirectory(prefix='Mondocraft ACL é space ') as temporary:
        # Legacy install: directory and children inherit broad access, including
        # abandoned stages. Hardening changes ACLs without touching stored bytes.
        legacy_parent = Path(temporary) / 'legacy'
        legacy_parent.mkdir()
        set_test_dacl(legacy_parent, 'D:P(A;OICI;FA;;;WD)')
        legacy = legacy_parent / 'secrets'
        legacy.mkdir()
        legacy_files = [legacy / name for name in ('prompts.key', 'api.key',
                        'api.key.restore-old', 'api.key.restore-new', 'api.key.123.tmp')]
        for path in legacy_files:
            path.write_bytes(b'synthetic legacy bytes')
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in legacy_files}
        pf.harden_existing(legacy)
        assert_acl(legacy, True)
        for path in legacy_files:
            assert_acl(path)
        with patch.object(pf._Windows, 'restrict', side_effect=AssertionError('Second pass rewrote ACL')):
            pf.harden_existing(legacy)
        assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in legacy_files}
        # Injected access failure midway leaves originals intact; a retry protects
        # only the remaining broad file.
        last = legacy_files[-1]
        set_test_dacl(last, 'D:P(A;;FA;;;WD)')
        original_open = pf._Windows.open
        def blocked(self, path, *args, **kwargs):
            if Path(path) == last:
                raise PermissionError('synthetic inaccessible legacy file')
            return original_open(self, path, *args, **kwargs)
        with patch.object(pf._Windows, 'open', blocked):
            try:
                pf.harden_existing(legacy)
            except PermissionError:
                pass
            else:
                raise AssertionError('Startup access failure did not propagate')
        pf.harden_existing(legacy)
        assert_acl(last)
        assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in legacy_files}
        directory = Path(temporary) / 'secrets'
        secret = directory / 'synthetic.key'
        pf.atomic_write(secret, b'first', directory)
        assert secret.read_bytes() == b'first'
        pf.atomic_write(secret, b'second', directory)
        assert secret.read_bytes() == b'second'
        assert_acl(directory, True)
        assert_acl(secret)
        # Replace a deliberately broad explicit ACL on an original before rollback.
        set_test_dacl(secret, 'D:P(A;;FA;;;WD)')
        # Existing broad directory grants are replaced before bytes are staged.
        set_test_dacl(directory, 'D:P(A;OICI;FA;;;WD)')
        apply = restore_function(directory)
        apply([(secret, b'restored')])
        assert secret.read_bytes() == b'restored'
        assert_acl(secret)
        assert_acl(directory, True)
        # Observe both rollback and stage ACLs at the moment replacement occurs.
        real = Path.replace
        def observe(path, target):
            if path.name.endswith('.restore-new'):
                assert_acl(path)
                assert_acl(secret.with_name(secret.name + '.restore-old'))
                raise PermissionError('synthetic replacement failure')
            return real(path, target)
        with patch.object(Path, 'replace', observe):
            try:
                apply([(secret, b'never committed')])
            except PermissionError:
                pass
            else:
                raise AssertionError('Injected restore failure did not propagate')
        assert secret.read_bytes() == b'restored'
        # Deny the real API's WRITE_DAC by requesting it through a read-only handle.
        # This injects no fake Win32 return value and never alters installation ACLs.
        real_open = pf._Windows.open
        def read_only(self, path, create=False, attributes=None, directory=True, pin=False):
            if create or pin:
                return real_open(self, path, create, attributes, directory, pin)
            h = self.k.CreateFileW(str(path), 0x20080, 0, None, 3, 0x02200000, None)
            if h == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            return h
        set_test_dacl(secret, 'D:P(A;;FA;;;WD)')
        for operation in (lambda: pf.atomic_write(secret, b'forbidden', directory),
                          lambda: apply([(secret, b'forbidden')]),
                          lambda: pf.harden_existing(directory)):
            with patch.object(pf._Windows, 'open', read_only):
                try:
                    operation()
                except PermissionError:
                    pass
                else:
                    raise AssertionError('Real Win32 permission failure did not propagate')
            assert secret.read_bytes() == b'restored'
        pf.harden_existing(directory)
        assert sorted(p.name for p in directory.iterdir()) == ['synthetic.key']
        assert_acl(directory, True)
        assert_acl(secret)
    print('PASS: native protected ACL creation, replacement, restore, rollback, permission failure, legacy startup and idempotent second pass.')


if __name__ == '__main__':
    main()

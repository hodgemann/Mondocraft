"""Atomic private writes; Windows ACLs apply only to the explicitly supplied secret directory.

No import-time filesystem changes. Windows uses token SIDs and protected DACLs,
with exclusive, non-following handles; no elevation, recursive ACL walk or shell.
"""
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes as W
import os
from pathlib import Path
import stat
import secrets
import shutil

WINDOWS = os.name == 'nt'


def _policy(sid, directory):
    flags = 'OICI' if directory else ''
    return 'D:P' + ''.join(f'(A;{flags};FA;;;{s})' for s in dict.fromkeys((sid, 'S-1-5-18', 'S-1-5-32-544')))


class _Windows:
    def __init__(self):
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.a = ctypes.WinDLL('advapi32', use_last_error=True)
        P, D, B, H = ctypes.c_void_p, W.DWORD, W.BOOL, W.HANDLE
        signatures = (
            (self.k, 'GetCurrentProcess', [], H),
            (self.k, 'CloseHandle', [H], B),
            (self.k, 'LocalFree', [P], P),
            (self.k, 'CreateFileW', [W.LPCWSTR, D, D, P, D, D, H], H),
            (self.k, 'CreateDirectoryW', [W.LPCWSTR, P], B),
            (self.k, 'GetFileInformationByHandleEx', [H, ctypes.c_int, P, D], B),
            (self.a, 'OpenProcessToken', [H, D, P], B),
            (self.a, 'GetTokenInformation', [H, ctypes.c_int, P, D, P], B),
            (self.a, 'ConvertSidToStringSidW', [P, P], B),
            (self.a, 'ConvertStringSecurityDescriptorToSecurityDescriptorW', [W.LPCWSTR, D, P, P], B),
            (self.a, 'GetSecurityDescriptorDacl', [P, P, P, P], B),
            (self.a, 'SetSecurityInfo', [H, ctypes.c_int, D, P, P, P, P], D),
            (self.a, 'GetSecurityInfo', [H, ctypes.c_int, D, P, P, P, P, P], D),
            (self.a, 'ConvertSecurityDescriptorToStringSecurityDescriptorW', [P, D, D, P, P], B),
        )
        for lib, name, args, result in signatures:
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result

    def check(self, result):
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())
        return result

    def sid(self):
        token, size = W.HANDLE(), W.DWORD()
        self.check(self.a.OpenProcessToken(self.k.GetCurrentProcess(), 8, ctypes.byref(token)))
        try:
            self.a.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if ctypes.get_last_error() != 122:
                raise ctypes.WinError(ctypes.get_last_error())
            buf = ctypes.create_string_buffer(size.value)
            self.check(self.a.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)))
            # TOKEN_USER starts with SID_AND_ATTRIBUTES, whose first field is PSID.
            sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            out = ctypes.c_void_p()
            self.check(self.a.ConvertSidToStringSidW(sid, ctypes.byref(out)))
            try:
                return ctypes.wstring_at(out)
            finally:
                self.k.LocalFree(out)
        finally:
            self.k.CloseHandle(token)

    @contextmanager
    def descriptor(self, text):
        out = ctypes.c_void_p()
        self.check(self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(out), None))
        try:
            yield out
        finally:
            self.k.LocalFree(out)

    @contextmanager
    def attributes(self, directory):
        class SA(ctypes.Structure):
            _fields_ = [('length', W.DWORD), ('descriptor', ctypes.c_void_p), ('inherit', W.BOOL)]
        with self.descriptor(_policy(self.sid(), directory)) as sd:
            sa = SA(ctypes.sizeof(SA), sd, False)
            yield ctypes.byref(sa)

    def open(self, path, create=False, attributes=None, directory=True, pin=False):
        # Secret handles are exclusive: no renames or recursive ACL propagation.
        # Ancestors are only pinned against deletion; their ACLs are never changed.
        access = 0x80 if pin else 0x60080 | (0x40000000 if create else 0)
        h = self.k.CreateFileW(str(path), access, 3 if pin else 0, attributes,
                               1 if create else 3, 0x02200000, None)
        if h == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            tags = (W.DWORD * 2)()
            self.check(self.k.GetFileInformationByHandleEx(h, 9, tags, ctypes.sizeof(tags)))
            if tags[0] & 0x400:
                raise PermissionError(f'Reparse point is not a private file: {path}')
            if bool(tags[0] & 0x10) != (directory and not create):
                raise PermissionError(f'Unexpected private file type: {path}')
            return h
        except BaseException:
            self.k.CloseHandle(h)
            if create:
                Path(path).unlink(missing_ok=True)
            raise

    def restrict(self, handle, directory):
        with self.descriptor(_policy(self.sid(), directory)) as sd:
            present, defaulted, acl = W.BOOL(), W.BOOL(), ctypes.c_void_p()
            self.check(self.a.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)))
            if not present.value or not acl.value:
                raise PermissionError('Private DACL is missing')
            error = self.a.SetSecurityInfo(handle, 1, 0x80000004, None, None, acl, None)
            if error:
                raise ctypes.WinError(error)
            self.verify(handle, directory)

    def descriptor_text(self, sd):
        text = ctypes.c_void_p()
        self.check(self.a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 4, ctypes.byref(text), None))
        try:
            return ctypes.wstring_at(text)
        finally:
            self.k.LocalFree(text)

    def verify(self, handle, directory):
        if not self.is_private(handle, directory):
            raise PermissionError('Filesystem did not retain the private DACL')

    def is_private(self, handle, directory):
        with self.descriptor(_policy(self.sid(), directory)) as sd:
            # Windows records auto-inheritance processing as AI even for protected ACLs.
            actual = self.sddl(handle)
            head, sep, aces = actual.partition('(')
            return head.replace('AI', '') + sep + aces == self.descriptor_text(sd)

    def sddl(self, handle):
        sd = ctypes.c_void_p()
        error = self.a.GetSecurityInfo(handle, 1, 4, None, None, None, None, ctypes.byref(sd))
        if error:
            raise ctypes.WinError(error)
        try:
            return self.descriptor_text(sd)
        finally:
            self.k.LocalFree(sd)


def _checked(path, directory=False, missing=False):
    try:
        s = path.lstat()
    except FileNotFoundError:
        if missing:
            return
        raise
    if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
        raise PermissionError(f'Private path is a link or reparse point: {path}')
    if directory:
        if not stat.S_ISDIR(s.st_mode):
            raise PermissionError(f'Private path is not a directory: {path}')
    elif not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise PermissionError(f'Private path is not a single regular file: {path}')


def _child(path, directory):
    if path.parent != directory or path.name in ('.', '..'):
        raise PermissionError(f'Private file is outside the secret directory: {path}')
    _checked(path, missing=True)


@contextmanager
def secret_directory(directory):
    """Secure only this directory, pinning its Windows handle until the operation ends."""
    directory = Path(os.path.abspath(directory))
    for parent in reversed((directory, *directory.parents)):
        _checked(parent, directory=True, missing=parent == directory)
    if WINDOWS:
        win = _Windows()
        with ExitStack() as handles:
            for parent in reversed(directory.parents):
                ancestor = win.open(parent, pin=True)
                handles.callback(win.k.CloseHandle, ancestor)
            with win.attributes(True) as sa:
                if not win.k.CreateDirectoryW(str(directory), sa) and ctypes.get_last_error() != 183:
                    raise ctypes.WinError(ctypes.get_last_error())
            h = win.open(directory)
            handles.callback(win.k.CloseHandle, h)
            win.restrict(h, True)
            yield directory
    else:
        directory.mkdir(mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        yield directory


def protect_existing(path, directory):
    """Protect a checked immediate file before it becomes a restore rollback file."""
    path, directory = Path(path).absolute(), Path(directory).absolute()
    _child(path, directory)
    if not path.exists():
        return
    if WINDOWS:
        win = _Windows()
        h = win.open(path, directory=False)
        try:
            win.restrict(h, False)
        finally:
            win.k.CloseHandle(h)
    else:
        os.chmod(path, 0o600)


def harden_existing(directory):
    """Explicit Windows startup migration; no creation, content reads or recursion.

    Protect every immediate regular file, including abandoned stages/rollbacks.
    Ordinary subdirectories are left alone; links and special files fail closed.
    Exclusive checked handles pin the directory and its ancestors throughout.
    No ownership changes: inaccessible objects stop startup for the user to fix.
    """
    if not WINDOWS:
        return
    directory = Path(os.path.abspath(directory))
    try:
        directory.lstat()
    except FileNotFoundError:
        return
    try:
        for parent in reversed((directory, *directory.parents)):
            _checked(parent, directory=True)
        win = _Windows()
        with ExitStack() as handles:
            for parent in reversed(directory.parents):
                ancestor = win.open(parent, pin=True)
                handles.callback(win.k.CloseHandle, ancestor)
            h = win.open(directory)
            handles.callback(win.k.CloseHandle, h)
            if not win.is_private(h, True):
                win.restrict(h, True)
            for path in sorted(directory.iterdir()):
                # lstat never follows a directory link. Check links before skipping
                # subdirectories, and never enumerate anything beneath them.
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    _checked(path, directory=True)
                    continue
                _checked(path)
                child = win.open(path, directory=False)
                try:
                    if not win.is_private(child, False):
                        win.restrict(child, False)
                finally:
                    win.k.CloseHandle(child)
    except OSError as exc:
        raise PermissionError(f'Could not protect existing secrets in {directory}: {exc}') from exc


def stage(path, data, directory=None):
    """Exclusively create a stage with restrictive access before writing any bytes.

    Data is bytes or a source Path copied in bounded chunks.
    Caller holds secret_directory when supplying directory. Existing stages are
    never followed, truncated or removed. Remove only this attempt on failure.
    """
    path = Path(path).absolute()
    if directory is not None:
        _child(path, Path(directory).absolute())
    created = False
    try:
        if WINDOWS and directory is not None:
            import msvcrt
            win = _Windows()
            with win.attributes(False) as sa:
                h = win.open(path, create=True, attributes=sa)
            created = True
            try:
                win.verify(h, False)
                fd = msvcrt.open_osfhandle(h, os.O_WRONLY | os.O_BINARY)
            except BaseException:
                win.k.CloseHandle(h)
                raise
        else:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
        try:
            if not WINDOWS:
                os.fchmod(fd, 0o600)
            stream = os.fdopen(fd, 'wb')
        except BaseException:
            os.close(fd)
            raise
        with stream:
            if isinstance(data, Path):
                with data.open('rb') as source:
                    shutil.copyfileobj(source, stream, 1 << 20)
            else:
                stream.write(data)
    except BaseException:
        if created:
            path.unlink(missing_ok=True)
        raise


def atomic_write(path, data, directory=None):
    """Atomic replacement; every failure preserves the previous file's bytes."""
    path = Path(path).absolute()
    @contextmanager
    def parent():
        if directory is not None:
            with secret_directory(directory) as d:
                _child(path, d)
                yield d
        else:
            path.parent.mkdir(mode=0o700, exist_ok=True)
            yield None
    with parent() as d:
        # Random names avoid stale-stage collisions; stage() still uses CREATE_NEW.
        tmp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
        staged = False
        try:
            stage(tmp, data, d)
            staged = True
            tmp.replace(path)
        finally:
            if staged:
                tmp.unlink(missing_ok=True)

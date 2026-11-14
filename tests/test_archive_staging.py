"""Disk-backed archive reads. Run: python -m unittest discover -s tests -p test_archive_staging.py"""
import io
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backup


class ArchiveStaging(unittest.TestCase):
    def test_plain_and_aes_stream_and_cleanup(self):
        content = os.urandom(3 * backup.CHUNK + 123)
        for password in (None, 'synthetic-password'):
            archive = backup.write_zip({'../unsafe-name': content, 'empty': b''}, password)
            class Bounded(io.BytesIO):
                def read(inner, n=-1):
                    # Directory read is separately bounded; no whole archive/member reads.
                    self.assertLessEqual(n, backup.CHUNK)
                    return super().read(n)
            with backup.staged_zip(Bounded(archive), password) as files:
                path = files['../unsafe-name']
                self.assertTrue(path.name.isdecimal())
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual(files['empty'].read_bytes(), b'')
            self.assertFalse(path.parent.exists())

    def test_password_tamper_and_limits_cleanup(self):
        archive = backup.write_zip({'a': b'A' * 1000}, 'pw')
        for password, error in ((None, backup.PasswordNeeded), ('wrong', backup.WrongPassword)):
            with self.assertRaises(error), backup.staged_zip(archive, password):
                self.fail('accepted password')
        damaged = bytearray(archive)
        name, extra = struct.unpack('<HH', damaged[26:30])
        damaged[30 + name + extra + backup.SALT + backup.VERIFIER] ^= 1
        with self.assertRaises(ValueError), backup.staged_zip(bytes(damaged), 'pw'):
            self.fail('accepted tamper')
        forged = bytearray(archive)
        struct.pack_into('<I', forged, forged.index(b'PK\x01\x02') + 24, 1)
        with self.assertRaises(ValueError), backup.staged_zip(bytes(forged), 'pw'):
            self.fail('accepted expansion beyond declared member size')

    def test_duplicate_names_count_and_exception_removes_stages(self):
        import warnings
        import zipfile
        buf = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with zipfile.ZipFile(buf, 'w') as z:
                z.writestr('same', b'ab')
                z.writestr('same', b'cd')
        damaged = bytearray(buf.getvalue())
        damaged[damaged.index(b'PK\x01\x02') + 16] ^= 1
        with self.assertRaises(ValueError), backup.staged_zip(bytes(damaged)):
            self.fail('skipped validation of an overwritten duplicate')
        with self.assertRaisesRegex(RuntimeError, 'synthetic'):
            with backup.staged_zip(buf.getvalue()) as files:
                path = files['same']
                self.assertEqual(path.read_bytes(), b'cd')
                raise RuntimeError('synthetic')
        self.assertFalse(path.parent.exists())

    def test_large_expansion_has_bounded_python_allocations(self):
        import tracemalloc
        for password in (None, 'pw'):
            archive = backup.write_zip({'large-output': b'A' * (32 << 20)}, password)
            tracemalloc.start()
            try:
                with backup.staged_zip(archive, password) as files:
                    self.assertEqual(files['large-output'].stat().st_size, 32 << 20)
                _, peak = tracemalloc.get_traced_memory()
                self.assertLess(peak, 12 << 20)
            finally:
                tracemalloc.stop()

    def test_text_reader_does_not_impose_a_size_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'text'
            content = b' ' * (17 << 20) + b'[]'
            path.write_bytes(content)
            self.assertEqual(backup.text_bytes(path), content)

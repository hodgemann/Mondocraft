"""Streaming archive indexes, JSON and encryption. Neutral generated fixtures only.
Run: python -m unittest discover -s tests -p test_archive_stream.py
"""
import io
import json
import tempfile
import tracemalloc
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import archive_stream as stream
import backup
import private_files


class IncrementalJSON(unittest.TestCase):
    def test_chunk_boundaries_types_and_invalid_documents(self):
        values = [None, True, False, 1234567, -0.12345, 'a\\"雪', [1, {'a': [2, 3, 0.12345, -1.2e-50]}], {'雪': '\x00\n'}]
        for chunk in (1, 2, 7, 31):
            with patch.object(stream, 'CHUNK', chunk):
                text = ' \n' + json.dumps(values, ensure_ascii=True) + ' \t'
                self.assertEqual(list(stream.json_array(text)), values)
                text = json.dumps({'a': values, 'b': 1234567})
                self.assertEqual(dict(stream.json_object(text)), json.loads(text))
                reader = stream.JSONReader(io.StringIO(text))
                copied = io.StringIO()
                reader.copy(copied)
                reader.finish()
                self.assertEqual(json.loads(copied.getvalue()), json.loads(text))
                stream.validate(text)
        for bad in ('', '[1,]', '{"a":}', '[1 2]', '[truefalse]', '[] {}', '{"a":1,}', '["unterminated]'):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                stream.validate(bad)

    def test_field_files_preserve_last_duplicate_and_unknown_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with private_files.secret_directory(directory):
                store = stream.Store(directory / 'index')
                try:
                    text = '{"workspaces":[{"id":"old"}],"unknown":{"a":[1,2]},"workspaces":[{"id":"new"}]}'
                    fields = stream.field_files(text, store, directory)
                    actual = {key: json.loads(path.read_text()) for key, path in fields.items()}
                    self.assertEqual(actual, json.loads(text))
                finally:
                    store.close()

    def test_array_memory_tracks_one_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'catalog.json'
            count = 60000
            stream.write_array(path, ({'id': str(i), 'text': 'neutral catalog entry ' * 16} for i in range(count)))
            self.assertGreater(path.stat().st_size, 16 << 20)
            tracemalloc.start()
            try:
                self.assertEqual(sum(1 for _ in stream.json_array(path)), count)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertLess(peak, 2 << 20)

    def test_rejection_merge_matches_existing_semantics(self):
        import server
        cases = [({'a': ['x'], 'b': 3}, {'a': ['y', 'y'], 'b': [4], 'c': []}),
                 (['x'], ['x', 'y', 'y']), ({'a': [1, {'x': 1}]}, {'a': [True, {'x': 1.0}]}),
                 ({'a': []}, {'b': [2]}), ({}, []), ([], {}), (None, {'a': [2]}), (None, {})]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            store = stream.Store(directory / 'index')
            try:
                for old, new in cases:
                    old_path, new_path, target = (directory / n for n in ('old', 'new', 'merged'))
                    old_path.write_text(json.dumps(old))
                    new_path.write_text(json.dumps(new))
                    actual = stream.merge_rejections(old_path if old is not None else None, new_path, target, store)
                    expected = new if old is None else server._merge_rejections(old, new)
                    self.assertEqual(json.loads(actual.read_text()) if actual is not None else None, expected if expected else None)
            finally:
                store.close()


class CoalescedWarmup(unittest.TestCase):
    def test_repeated_reload_work_uses_one_runner_and_latest_state_rerun(self):
        import server
        import threading
        started, release = threading.Event(), threading.Event()
        calls = []
        def work():
            calls.append(1)
            if len(calls) == 1:
                started.set()
                self.assertTrue(release.wait(5))
        with patch.object(server, '_warm_remix', work), patch.object(server, '_remix_warmups', 0):
            worker = threading.Thread(target=server.warm_remix)
            worker.start()
            self.assertTrue(started.wait(5))
            try:
                for _ in range(20):
                    server.warm_remix()
                self.assertEqual(len(calls), 1)
                self.assertTrue(server.remix_warming())
            finally:
                release.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(calls), 2)
            self.assertFalse(server.remix_warming())


class DiskStoreFailures(unittest.TestCase):
    def test_sqlite_disk_full_becomes_a_filesystem_error(self):
        import errno
        with tempfile.TemporaryDirectory() as tmp:
            store = stream.Store(Path(tmp) / 'index')
            try:
                pages = store.db.execute('PRAGMA page_count').fetchone()[0]
                store.db.execute(f'PRAGMA max_page_count={pages}')
                records = store.mapping()
                with self.assertRaises(OSError) as caught:
                    records['synthetic'] = b'x' * (1 << 20)
                self.assertEqual(caught.exception.errno, errno.ENOSPC)
            finally:
                store.close()


class StreamedFernet(unittest.TestCase):
    def test_existing_format_both_directions_and_auth_before_plaintext(self):
        from cryptography.fernet import Fernet, InvalidToken
        key = Fernet.generate_key()
        cipher = Fernet(key)
        magic = b'MCPE1:'
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with private_files.secret_directory(directory):
                for size in (0, 1, 65535, 65536, 65537, 2 << 20):
                    source, encrypted, decoded = (directory / n for n in ('plain', 'encrypted', 'decoded'))
                    content = (b'neutral encrypted catalog \xc3\xa9' * (size // 27 + 1))[:size]
                    source.write_bytes(content)
                    stream.fernet_encrypt_file(source, encrypted, key, magic)
                    self.assertEqual(cipher.decrypt(encrypted.read_bytes()[len(magic):]), content)
                    encrypted.write_bytes(magic + cipher.encrypt(content))
                    stream.fernet_decrypt_file(encrypted, decoded, key, magic)
                    self.assertEqual(decoded.read_bytes(), content)
                token = bytearray(encrypted.read_bytes())
                token[len(token) // 2] ^= 1
                encrypted.write_bytes(token)
                decoded.write_bytes(b'original')
                with self.assertRaises(InvalidToken):
                    stream.fernet_decrypt_file(encrypted, decoded, key, magic)
                self.assertEqual(decoded.read_bytes(), b'original')

    def test_keys_are_the_two_halves_of_the_fernet_key(self):
        import base64
        raw = bytes(range(32))
        self.assertEqual(stream.fernet_keys(base64.urlsafe_b64encode(raw)), (raw[:16], raw[16:]))
        self.assertEqual(stream.fernet_keys(base64.urlsafe_b64encode(raw).decode()), (raw[:16], raw[16:]))
        for bad in (base64.urlsafe_b64encode(raw[:31]), b'not base64!', b''):
            with self.subTest(key=bad), self.assertRaisesRegex(ValueError, '32 url-safe base64-encoded bytes'):
                stream.fernet_keys(bad)


class DiskZipDirectory(unittest.TestCase):
    def test_large_directory_uses_bounded_python_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'many-comments.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                for i in range(150):
                    info = zipfile.ZipInfo(str(i))
                    info.comment = b'x' * 60000
                    archive.writestr(info, b'output')
            self.assertGreater(path.stat().st_size, 8 << 20)
            with path.open('rb') as source:
                tracemalloc.start()
                try:
                    with backup.staged_zip(source) as files:
                        self.assertEqual(len(files), 150)
                        self.assertEqual(files['149'].read_bytes(), b'output')
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
            self.assertLess(peak, 3 << 20)

    def test_legacy_zipcrypto_interoperability(self):
        import struct
        import zlib
        password, content = b'neutral-password', b'complete legacy output bytes'
        plain = io.BytesIO()
        with zipfile.ZipFile(plain, 'w', zipfile.ZIP_STORED) as archive:
            archive.writestr('a', content)
        data = bytearray(plain.getvalue())
        central = data.index(b'PK\x01\x02')
        crc = zlib.crc32(content)
        keys = [305419896, 591751049, 878082192]
        table = [zipfile._gen_crc(i) for i in range(256)]
        def update(value):
            keys[0] = (keys[0] >> 8) ^ table[(keys[0] ^ value) & 255]
            keys[1] = ((keys[1] + (keys[0] & 255)) * 134775813 + 1) & 0xffffffff
            keys[2] = (keys[2] >> 8) ^ table[(keys[2] ^ (keys[1] >> 24)) & 255]
        for value in password:
            update(value)
        encrypted = bytearray()
        for value in b'0' * 11 + bytes([crc >> 24]) + content:
            k = keys[2] | 2
            encrypted.append(value ^ ((k * (k ^ 1)) >> 8) & 255)
            update(value)
        struct.pack_into('<H', data, 6, 1)
        struct.pack_into('<I', data, 18, len(encrypted))
        struct.pack_into('<H', data, central + 8, 1)
        struct.pack_into('<I', data, central + 20, len(encrypted))
        data[31:central] = encrypted
        end = data.index(b'PK\x05\x06')
        struct.pack_into('<I', data, end + 16, central + 12)
        with backup.staged_zip(bytes(data), password.decode()) as files:
            self.assertEqual(files['a'].read_bytes(), content)
        with self.assertRaises(backup.WrongPassword), backup.staged_zip(bytes(data), 'wrong'):
            self.fail('accepted wrong legacy password')

    def test_overlapping_headers_are_refused_before_extraction(self):
        import struct
        source = io.BytesIO()
        with zipfile.ZipFile(source, 'w') as archive:
            archive.writestr('a', b'first')
            archive.writestr('b', b'second')
        data = bytearray(source.getvalue())
        first = data.index(b'PK\x01\x02')
        second = data.index(b'PK\x01\x02', first + 4)
        struct.pack_into('<I', data, second + 42, 0)
        with self.assertRaises(ValueError), backup.staged_zip(bytes(data)):
            self.fail('accepted overlapping headers')

    def test_zip64_offset_above_four_gib_without_large_disk_allocation(self):
        # A virtual prefix works on Windows too: no sparse-filesystem assumption
        # and no multi-GiB output, allocation or download is needed.
        class OffsetFile:
            base = (4 << 30) + 123
            def __init__(self):
                self.body, self.pos = io.BytesIO(), self.base
            def tell(self):
                return self.pos
            def seekable(self):
                return True
            def seek(self, offset, whence=0):
                end = self.base + len(self.body.getvalue())
                self.pos = offset if whence == 0 else (self.pos if whence == 1 else end) + offset
                if self.pos < 0:
                    raise ValueError('negative seek')
                return self.pos
            def write(self, data):
                self.body.seek(self.pos - self.base)
                size = self.body.write(data)
                self.pos += size
                return size
            def read(self, size=-1):
                if size < 0:
                    size = self.base + len(self.body.getvalue()) - self.pos
                if size > 1 << 20:
                    raise AssertionError('reader tried to materialize the virtual archive')
                prefix = b'\0' * min(size, max(0, self.base - self.pos))
                self.pos += len(prefix)
                self.body.seek(max(0, self.pos - self.base))
                data = prefix + self.body.read(size - len(prefix))
                self.pos += len(data) - len(prefix)
                return data
            def flush(self):
                pass
        source = OffsetFile()
        with zipfile.ZipFile(source, 'w') as archive:
            archive.writestr('downloads/neutral.bin', b'complete output bytes')
        source.seek(0)
        with backup.staged_zip(source) as files:
            self.assertEqual(files['downloads/neutral.bin'].read_bytes(), b'complete output bytes')

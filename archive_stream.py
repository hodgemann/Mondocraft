"""Disk-backed archive indexes and incremental JSON readers.

Internal temporary data only. No persistent application data or format changes.
"""
import io
import json
import pickle
import re
import sqlite3
from collections.abc import MutableMapping, Sequence
from pathlib import Path

CHUNK = 64 * 1024


class _Connection(sqlite3.Connection):
    def execute(self, *args, **kwargs):
        try:
            return super().execute(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            import errno
            code = getattr(exc, 'sqlite_errorcode', 0) & 255
            # Python 3.10 does not expose sqlite_errorcode/error constants yet.
            message = str(exc).lower()
            if not code:
                if 'disk is full' in message:
                    code = 13
                elif 'readonly' in message or 'read-only' in message:
                    code = 8
                elif 'disk i/o' in message or 'unable to open' in message:
                    code = 10
            if code in (13, 10, 8, 14):
                raise OSError(errno.ENOSPC if code == 13 else errno.EIO, str(exc)) from exc
            raise


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, factory=_Connection)
        try:
            self.db.execute('PRAGMA cache_size=-2048')
            self.db.execute('PRAGMA temp_store=FILE')
            self.db.execute('CREATE TABLE kv (space TEXT, key TEXT, value BLOB, PRIMARY KEY(space,key))')
            self.db.execute('CREATE TABLE rows (space TEXT, id INTEGER, value BLOB, PRIMARY KEY(space,id))')
            self.serial = 0
        except BaseException:
            self.db.close()
            raise

    def name(self):
        self.serial += 1
        return str(self.serial)

    def mapping(self):
        return DiskMap(self, self.name())

    def sequence(self):
        return DiskRows(self, self.name())

    def close(self):
        self.db.close()


class DiskMap(MutableMapping):
    def __init__(self, store, name):
        self.store, self.name = store, name

    def __getitem__(self, key):
        row = self.store.db.execute('SELECT value FROM kv WHERE space=? AND key=?', (self.name, key)).fetchone()
        if row is None:
            raise KeyError(key)
        # Only our own serialized objects enter this database, never archive bytes.
        return pickle.loads(row[0])

    def __setitem__(self, key, value):
        self.store.db.execute('INSERT INTO kv VALUES (?,?,?) ON CONFLICT(space,key) DO UPDATE SET value=excluded.value', (self.name, key, pickle.dumps(value)))

    def __delitem__(self, key):
        cursor = self.store.db.execute('DELETE FROM kv WHERE space=? AND key=?', (self.name, key))
        if not cursor.rowcount:
            raise KeyError(key)

    def __iter__(self):
        for row in self.store.db.execute('SELECT key FROM kv WHERE space=? ORDER BY rowid', (self.name,)):
            yield row[0]

    def items(self):
        for key, value in self.store.db.execute('SELECT key,value FROM kv WHERE space=? ORDER BY rowid', (self.name,)):
            yield key, pickle.loads(value)

    def __len__(self):
        return self.store.db.execute('SELECT count(*) FROM kv WHERE space=?', (self.name,)).fetchone()[0]


class DiskRows(Sequence):
    def __init__(self, store, name):
        self.store, self.name, self.count = store, name, 0

    def append(self, value):
        self.store.db.execute('INSERT INTO rows VALUES (?,?,?)', (self.name, self.count, pickle.dumps(value)))
        self.count += 1

    def __len__(self):
        return self.count

    def __getitem__(self, index):
        if index < 0:
            index += self.count
        row = self.store.db.execute('SELECT value FROM rows WHERE space=? AND id=?', (self.name, index)).fetchone()
        if row is None:
            raise IndexError(index)
        return pickle.loads(row[0])

    def __setitem__(self, index, value):
        self.store.db.execute('UPDATE rows SET value=? WHERE space=? AND id=?', (pickle.dumps(value), self.name, index))

    def __iter__(self):
        for row in self.store.db.execute('SELECT value FROM rows WHERE space=? ORDER BY id', (self.name,)):
            yield pickle.loads(row[0])


class JSONReader:
    """Keep a chunk plus the current record, rather than an entire JSON catalog."""
    def __init__(self, stream):
        self.stream, self.buffer, self.pos, self.eof = stream, '', 0, False
        self.decoder = json.JSONDecoder()

    def fill(self):
        self.buffer = self.buffer[self.pos:]
        self.pos = 0
        part = self.stream.read(CHUNK)
        self.buffer += part
        self.eof = not part

    def peek(self):
        while True:
            while self.pos < len(self.buffer) and self.buffer[self.pos] in ' \r\n\t':
                self.pos += 1
            if self.pos < len(self.buffer):
                return self.buffer[self.pos]
            if self.eof:
                return ''
            self.fill()

    def take(self, char):
        if self.peek() != char:
            raise ValueError('Invalid JSON.')
        self.pos += 1

    def value(self):
        first = self.peek()
        if not first:
            raise ValueError('Incomplete JSON.')
        if first in '-0123456789':
            parts = []
            while True:
                start = self.pos
                while self.pos < len(self.buffer) and self.buffer[self.pos] not in ' \r\n\t,]}:':
                    if self.buffer[self.pos] not in '0123456789+-.eEInfinity':
                        raise ValueError('Invalid JSON number.')
                    self.pos += 1
                parts.append(self.buffer[start:self.pos])
                if self.pos < len(self.buffer) or self.eof:
                    return json.loads(''.join(parts))
                self.fill()
        if first not in '[{"tfnNI':
            raise ValueError('Invalid JSON value.')
        while True:
            try:
                result, end = self.decoder.raw_decode(self.buffer, self.pos)
                if end == len(self.buffer) and not self.eof:
                    self.fill()
                    continue
                self.pos = end
                return result
            except json.JSONDecodeError as exc:
                if self.eof:
                    raise
                tail = self.buffer[exc.pos:]
                partial = any(word.startswith(tail) for word in ('true', 'false', 'null', 'NaN', 'Infinity', '-Infinity'))
                partial |= bool(re.fullmatch(r'[.eE+0-9-]+', tail))
                partial |= exc.msg.startswith('Unterminated string')
                partial |= exc.msg.startswith('Invalid \\u') and len(tail) < 6
                if exc.pos < len(self.buffer) and not partial:
                    raise
                self.fill()

    def array(self):
        self.take('[')
        if self.peek() == ']':
            self.pos += 1
            return
        while True:
            yield self.value()
            if self.peek() == ']':
                self.pos += 1
                return
            self.take(',')

    def fields(self):
        self.take('{')
        if self.peek() == '}':
            self.pos += 1
            return
        while True:
            key = self.value()
            if not isinstance(key, str):
                raise ValueError('Invalid JSON object key.')
            self.take(':')
            yield key
            if self.peek() == '}':
                self.pos += 1
                return
            self.take(',')

    def skip(self):
        if self.peek() == '{':
            for _ in self.fields():
                self.skip()
        elif self.peek() == '[':
            self.take('[')
            if self.peek() == ']':
                self.pos += 1
                return
            while True:
                self.skip()
                if self.peek() == ']':
                    self.pos += 1
                    return
                self.take(',')
        else:
            self.value()

    def copy(self, out):
        """Copy/validate one JSON value without retaining its container contents."""
        if self.peek() == '{':
            out.write('{')
            sep = ''
            for key in self.fields():
                out.write(sep + json.dumps(key) + ':')
                self.copy(out)
                sep = ','
            out.write('}')
        elif self.peek() == '[':
            self.take('[')
            out.write('[')
            if self.peek() != ']':
                while True:
                    self.copy(out)
                    if self.peek() == ']':
                        break
                    self.take(',')
                    out.write(',')
            self.take(']')
            out.write(']')
        else:
            json.dump(self.value(), out)

    def finish(self):
        if self.peek():
            raise ValueError('Extra JSON data.')


def text_stream(value):
    return value.open('r', encoding='utf-8') if isinstance(value, Path) else io.StringIO(value)


def json_array(value):
    with text_stream(value) as stream:
        reader = JSONReader(stream)
        yield from reader.array()
        reader.finish()


def json_object(value):
    with text_stream(value) as stream:
        reader = JSONReader(stream)
        for key in reader.fields():
            yield key, reader.value()
        reader.finish()


def validate(value):
    with text_stream(value) as stream:
        reader = JSONReader(stream)
        reader.skip()
        reader.finish()


def write_array(path, entries):
    with path.open('w', encoding='utf-8') as stream:
        stream.write('[')
        sep = ''
        for entry in entries:
            stream.write(sep)
            json.dump(entry, stream, ensure_ascii=True)
            sep = ',\n'
        stream.write(']')


def write_object(path, entries):
    with path.open('w', encoding='utf-8') as stream:
        stream.write('{')
        sep = ''
        for key, value in entries:
            stream.write(sep)
            json.dump(key, stream)
            stream.write(':')
            json.dump(value, stream)
            sep = ',\n'
        stream.write('}')


def fernet_keys(key):
    """The signing and encryption keys of a Fernet key: the first and last 16 of the 32 bytes its URL-safe base64
    encodes (Fernet specification). Read from the key itself: since cryptography 51.0 the Fernet object no longer
    exposes them."""
    import base64
    import binascii
    try:
        raw = base64.urlsafe_b64decode(key)
    except (binascii.Error, ValueError) as exc:
        raise ValueError('Fernet key must be 32 url-safe base64-encoded bytes.') from exc
    if len(raw) != 32:
        raise ValueError('Fernet key must be 32 url-safe base64-encoded bytes.')
    return raw[:16], raw[16:]


def fernet_encrypt_file(source, target, key, magic):
    """Write the existing Fernet file format without buffering the plaintext/token. `key` is the Fernet key."""
    import base64
    import hashlib
    import hmac
    import os
    import struct
    import time
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    signing_key, encryption_key = fernet_keys(key)
    iv = os.urandom(16)
    encryptor = Cipher(algorithms.AES(encryption_key), modes.CBC(iv)).encryptor()
    padder = padding.PKCS7(128).padder()
    auth = hmac.new(signing_key, digestmod=hashlib.sha256)
    with source.open('rb') as inp, target.open('wb') as out:
        out.write(magic)
        carry = b''
        def emit(part, signed=True):
            nonlocal carry
            if signed:
                auth.update(part)
            data = carry + part
            size = len(data) // 3 * 3
            out.write(base64.urlsafe_b64encode(data[:size]))
            carry = data[size:]
        emit(b'\x80' + struct.pack('>Q', int(time.time())) + iv)
        while True:
            part = inp.read(CHUNK)
            if not part:
                break
            emit(encryptor.update(padder.update(part)))
        emit(encryptor.update(padder.finalize()) + encryptor.finalize())
        emit(auth.digest(), signed=False)
        out.write(base64.urlsafe_b64encode(carry))


def fernet_decrypt_file(source, target, key, magic):
    """Verify the entire existing token before streaming plaintext to a private file. `key` is the Fernet key."""
    import base64
    import hashlib
    import hmac
    from cryptography.fernet import InvalidToken
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    import private_files
    signing_key, encryption_key = fernet_keys(key)
    binary = target.with_name(target.name + '.token')
    private_files.stage(binary, b'', target.parent)
    try:
        with source.open('rb') as inp, binary.open('wb') as out:
            if inp.read(len(magic)) != magic:
                raise InvalidToken
            carry = b''
            while True:
                part = inp.read(CHUNK)
                if not part:
                    break
                data = carry + part
                size = len(data) // 4 * 4
                try:
                    out.write(base64.urlsafe_b64decode(data[:size]))
                except ValueError as exc:
                    raise InvalidToken from exc
                carry = data[size:]
            if carry:
                raise InvalidToken
        size = binary.stat().st_size
        if size < 73:
            raise InvalidToken
        with binary.open('rb') as inp:
            auth = hmac.new(signing_key, digestmod=hashlib.sha256)
            remaining = size - 32
            while remaining:
                part = inp.read(min(CHUNK, remaining))
                auth.update(part)
                remaining -= len(part)
            if not hmac.compare_digest(auth.digest(), inp.read(32)):
                raise InvalidToken
            inp.seek(0)
            header = inp.read(25)
            if header[:1] != b'\x80':
                raise InvalidToken
            decryptor = Cipher(algorithms.AES(encryption_key), modes.CBC(header[9:])).decryptor()
            unpadder = padding.PKCS7(128).unpadder()
            remaining = size - 25 - 32
            with target.open('wb') as out:
                while remaining:
                    part = inp.read(min(CHUNK, remaining))
                    remaining -= len(part)
                    out.write(unpadder.update(decryptor.update(part)))
                try:
                    out.write(unpadder.update(decryptor.finalize()) + unpadder.finalize())
                except ValueError as exc:
                    raise InvalidToken from exc
    finally:
        binary.unlink(missing_ok=True)


def _equality_key(value):
    # Match Python JSON value equality (1 == 1.0 == True), including dict order.
    def normal(v):
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, dict):
            return {k: normal(x) for k, x in v.items()}
        if isinstance(v, list):
            return [normal(x) for x in v]
        return v
    return json.dumps(normal(value), sort_keys=True)


def _rejection_parts(path, store):
    with text_stream(path) as stream:
        reader = JSONReader(stream)
        def part():
            if reader.peek() == '[':
                rows = store.sequence()
                for entry in reader.array():
                    rows.append(entry)
                return 'list', rows.name, len(rows)
            return 'value', reader.value()
        if reader.peek() == '{':
            parts = store.mapping()
            for key in reader.fields():
                parts[key] = part()
            result = 'dict', parts
        elif reader.peek() == '[':
            result = part()
        else:
            result = 'value', reader.value()
        reader.finish()
        return result


def merge_rejections(old, new, target, store):
    """The existing rejection merge semantics with lists and equality indexes on disk."""
    incoming = _rejection_parts(new, store)
    if old is None:
        if incoming[0] == 'dict':
            return new if len(incoming[1]) else None
        if incoming[0] == 'list':
            return new if incoming[2] else None
        return new if incoming[1] else None
    existing = _rejection_parts(old, store)
    if existing[0] != incoming[0] or existing[0] not in ('list', 'dict'):
        return None
    def rows(spec):
        result = DiskRows(store, spec[1])
        result.count = spec[2]
        return result
    def merge_list(left, right):
        kept = rows(left)
        seen = store.mapping()
        for entry in kept:
            seen[_equality_key(entry)] = True
        changed = False
        for entry in rows(right):
            if _equality_key(entry) not in seen:
                kept.append(entry)
                seen[_equality_key(entry)] = True
                changed = True
        return ('list', kept.name, len(kept)), changed
    changed = False
    if existing[0] == 'list':
        merged, changed = merge_list(existing, incoming)
        if changed:
            write_array(target, rows(merged))
    else:
        parts = existing[1]
        for key, right in incoming[1].items():
            left = parts.get(key)
            if left is None:
                empty = store.sequence()
                left = 'list', empty.name, 0
                parts[key] = left
            if left[0] != 'list' or right[0] != 'list':
                continue
            merged, extra = merge_list(left, right)
            parts[key] = merged
            changed |= extra
        if changed:
            with target.open('w', encoding='utf-8') as out:
                out.write('{')
                sep = ''
                for key, spec in parts.items():
                    out.write(sep + json.dumps(key) + ':')
                    if spec[0] == 'list':
                        out.write('[')
                        comma = ''
                        for entry in rows(spec):
                            out.write(comma)
                            json.dump(entry, out)
                            comma = ','
                        out.write(']')
                    else:
                        json.dump(spec[1], out)
                    sep = ','
                out.write('}')
    return target if changed else None


class FilePlan:
    """Reiterable destination plan with bounded-memory forward and reverse journals."""
    def __init__(self, store):
        self.store, self.data = store, store.mapping()

    def __setitem__(self, path, value):
        self.data[str(path)] = value

    def __iter__(self):
        for path, value in self.data.items():
            yield Path(path), value

    def append(self, pair):
        self[pair[0]] = pair[1]


def field_files(value, store, directory):
    """Keep only the last value of duplicate JSON keys, as json.loads does."""
    import uuid
    import private_files
    fields = store.mapping()
    with text_stream(value) as source:
        reader = JSONReader(source)
        for key in reader.fields():
            path = directory / ('field-' + uuid.uuid4().hex)
            private_files.stage(path, b'', directory)
            with path.open('w', encoding='utf-8') as out:
                reader.copy(out)
            fields[key] = path
        reader.finish()
    return fields

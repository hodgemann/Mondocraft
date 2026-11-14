"""Backup zips for Options → Backup and Restore: a plain zip, or one protected with a password in the WinZip AES-256
format (AE-2), which 7-Zip, WinZip, The Unarchiver and Mondocraft itself open. Built on `cryptography`, already a
dependency, so no zip library is added.

write_zip({name: bytes}, password) -> bytes
staged_zip(bytes or seekable file, password) -> context-managed {name: private Path}.
read_zip(bytes, password) -> {name: bytes}; raises PasswordNeeded, WrongPassword or ValueError (not a usable zip).
"""
import hashlib
import hmac
import io
import os
import struct
import time
import zipfile
import zlib
import tempfile
import sqlite3
from pathlib import Path
from contextlib import contextmanager

import private_files
import archive_stream

AES_METHOD = 99           # compression method of an AES-encrypted entry; the real method is in its extra field
AES_EXTRA = 0x9901
SALT, KEY, VERIFIER, MAC = 16, 32, 2, 10   # AES-256: 16-byte salt, 32-byte keys, 2-byte check, 10-byte HMAC
PBKDF2_ROUNDS = 1000      # fixed by the format
CHUNK = 1 << 20


class PasswordNeeded(ValueError):
    """The zip is protected and no password was given."""


class WrongPassword(ValueError):
    """The password does not open the zip."""


def _keys(password: str, salt: bytes) -> tuple[bytes, bytes, bytes]:
    k = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), salt, PBKDF2_ROUNDS, 2 * KEY + VERIFIER)
    return k[:KEY], k[KEY:2 * KEY], k[2 * KEY:]


def _ctr(key: bytes, data: bytes) -> bytes:
    """AES-CTR as WinZip AES uses it: a 16-byte little-endian block counter starting at 1 (the `cryptography` CTR
    mode counts big-endian, so the counter blocks are made here and encrypted with ECB)."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    out, block = bytearray(), 1
    for start in range(0, len(data), CHUNK):
        part = data[start:start + CHUNK]
        n = (len(part) + 15) // 16
        stream = enc.update(b"".join((block + i).to_bytes(16, "little") for i in range(n)))
        block += n
        out += (int.from_bytes(part, "little") ^ int.from_bytes(stream[:len(part)], "little")).to_bytes(len(part), "little")
    return bytes(out)


def _dos_time(t: float) -> tuple[int, int]:
    y, mo, d, h, mi, s = time.localtime(t)[:6]
    return (h << 11) | (mi << 5) | (s // 2), (max(y, 1980) - 1980) << 9 | (mo << 5) | d


def _encrypted_zip(files: dict[str, bytes], password: str) -> bytes:
    out, central = io.BytesIO(), []
    dtime, ddate = _dos_time(time.time())
    for name, data in files.items():
        raw = name.encode("utf-8")
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        packed = comp.compress(data) + comp.flush()
        salt = os.urandom(SALT)
        ekey, mkey, check = _keys(password, salt)
        cipher = _ctr(ekey, packed)
        body = salt + check + cipher + hmac.new(mkey, cipher, "sha1").digest()[:MAC]
        extra = struct.pack("<HHH2sBH", AES_EXTRA, 7, 2, b"AE", 3, zipfile.ZIP_DEFLATED)
        if len(body) >= 0xFFFFFFFF or len(data) >= 0xFFFFFFFF:
            raise ValueError("A file is too large for the backup.")
        offset = out.tell()
        # AE-2 stores no CRC: the HMAC checks the data instead. Flags: encrypted (bit 0), UTF-8 names (bit 11).
        fields = (51, 0x0801, AES_METHOD, dtime, ddate, 0, len(body), len(data), len(raw), len(extra))
        out.write(struct.pack("<IHHHHHIIIHH", 0x04034B50, *fields) + raw + extra + body)
        central.append(struct.pack("<IH", 0x02014B50, 0x0300 | 51) + struct.pack("<HHHHHIIIHH", *fields)
                       + struct.pack("<HHHII", 0, 0, 0, 0o100600 << 16, offset) + raw + extra)
    start = out.tell()
    out.write(b"".join(central))
    size = out.tell() - start
    out.write(struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(central), len(central), size, start, 0))
    return out.getvalue()


def write_zip(files: dict[str, bytes], password: str | None = None) -> bytes:
    """A zip of `files` (name → bytes, in order); AES-256 encrypted when a password is given."""
    if password:
        return _encrypted_zip(files, password)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, time.localtime()[:6])
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o100600 << 16
            z.writestr(info, data)
    return out.getvalue()


def _aes_method(info: zipfile.ZipInfo) -> int:
    extra = info.extra
    while len(extra) >= 4:
        hid, size = struct.unpack("<HH", extra[:4])
        if hid == AES_EXTRA and size >= 7:
            version, vendor, strength, method = struct.unpack("<H2sBH", extra[4:11])
            if vendor != b"AE" or strength != 3:
                raise ValueError("The zip uses an encryption strength other than AES-256.")
            return method
        extra = extra[4 + size:]
    raise ValueError("The zip's encryption is not readable.")


def read_zip(data: bytes, password: str | None = None) -> dict[str, bytes]:
    """Convenience materialization for callers explicitly requesting bytes.

    The application restore/import routes use staged_zip directly. Both APIs use
    the same streaming validator, ZIP64 support and integrity checks.
    """
    with staged_zip(data, password) as files:
        return {name: path.read_bytes() for name, path in files.items()}


def text_bytes(value):
    return value.read_bytes() if isinstance(value, Path) else value


def copy_value(value, out):
    if isinstance(value, Path):
        with value.open('rb') as source:
            while True:
                part = source.read(CHUNK)
                if not part:
                    break
                out.write(part)
    else:
        out.write(value)


def _stage_member(z, info, source, password, out, budget):
    used = 0
    def emit(part):
        nonlocal used
        used += len(part)
        if used > budget or used > info.file_size:
            raise ValueError("The zip is too large to restore.")
        out.write(part)
    if info.compress_type != AES_METHOD:
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("The zip uses a compression method Mondocraft does not read.")
        encrypted = bool(info.flag_bits & 1)
        if encrypted and not password:
            raise PasswordNeeded("The backup is protected with a password.")
        try:
            with z.open(info, pwd=password.encode('utf-8') if encrypted else None) as member:
                while True:
                    part = member.read(min(CHUNK, budget - used + 1))
                    if not part:
                        break
                    emit(part)
        except RuntimeError as exc:
            if encrypted:
                raise WrongPassword("Wrong password.") from exc
            raise
    else:
        if not password:
            raise PasswordNeeded("The backup is protected with a password.")
        method = _aes_method(info)
        if method not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("The zip uses a compression method Mondocraft does not read.")
        source.seek(info.header_offset)
        head = source.read(30)
        if len(head) != 30 or head[:4] != b'PK\x03\x04':
            raise ValueError("The zip is damaged.")
        name_len, extra_len = struct.unpack('<HH', head[26:30])
        name = source.read(name_len)
        source.seek(extra_len, 1)
        local_name = name.decode('utf-8' if info.flag_bits & 0x800 else 'cp437')
        if local_name != info.orig_filename or source.tell() + info.compress_size > info._end_offset:
            raise ValueError("The zip is damaged.")
        left = info.compress_size - SALT - VERIFIER - MAC
        if left < 0:
            raise ValueError("The zip is damaged.")
        salt, verifier = source.read(SALT), source.read(VERIFIER)
        ekey, mkey, check = _keys(password, salt)
        if not hmac.compare_digest(check, verifier):
            raise WrongPassword("Wrong password.")
        auth = hmac.new(mkey, digestmod='sha1')
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(ekey), modes.ECB()).encryptor()
        block, crc = 1, 0
        inflater = zlib.decompressobj(-15) if method == zipfile.ZIP_DEFLATED else None
        while left:
            cipher = source.read(min(CHUNK, left))
            if not cipher:
                raise ValueError("The zip is damaged.")
            left -= len(cipher)
            auth.update(cipher)
            n = (len(cipher) + 15) // 16
            stream = enc.update(b''.join((block + i).to_bytes(16, 'little') for i in range(n)))
            block += n
            packed = (int.from_bytes(cipher, 'little') ^ int.from_bytes(stream[:len(cipher)], 'little')).to_bytes(len(cipher), 'little')
            while True:
                part = inflater.decompress(packed, min(CHUNK, budget - used + 1, info.file_size - used + 1)) if inflater else packed
                crc = zlib.crc32(part, crc)
                emit(part)
                if not inflater or not inflater.unconsumed_tail:
                    break
                packed = inflater.unconsumed_tail
        if not hmac.compare_digest(auth.digest()[:MAC], source.read(MAC)):
            raise ValueError("The zip is damaged.")
        if inflater and (not inflater.eof or inflater.unused_data):
            raise ValueError("The zip is damaged.")
        if info.CRC and crc != info.CRC:
            raise ValueError("The zip is damaged.")
    if used != info.file_size:
        raise ValueError("The zip is damaged.")
    return used


@contextmanager
def staged_zip(data, password=None):
    """Validate members to private files with a disk-backed ZIP index and mapping."""
    source = io.BytesIO(data) if isinstance(data, bytes) else data
    try:
        source.seek(0)
        with tempfile.TemporaryDirectory(prefix='mondocraft-archive-') as tmp:
            directory = Path(tmp)
            with private_files.secret_directory(directory):
                private_files.stage(directory / 'index.sqlite', b'', directory)
                store = archive_stream.Store(directory / 'index.sqlite')
                try:
                    try:
                        archive = _DiskDirectoryZip(source, store)
                    except zipfile.BadZipFile as exc:
                        raise ValueError("The file is not a zip.") from exc
                    with archive as z:
                        files = store.mapping()
                        for index, info in enumerate(z.infolist()):
                            if info.is_dir():
                                continue
                            dest = directory / str(index)
                            private_files.stage(dest, b'', directory)
                            with dest.open('wb') as out:
                                _stage_member(z, info, source, password, out, info.file_size)
                            files[info.filename] = dest
                        yield files
                finally:
                    store.close()
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, struct.error) as exc:
        raise ValueError("The zip is damaged.") from exc


class _DiskDirectoryZip(zipfile.ZipFile):
    """Use stdlib local-header/decryption checks with a disk-backed central index."""
    def __init__(self, source, store):
        self.store = store
        super().__init__(source)

    def _RealGetContents(self):
        import inspect
        import pickle
        end = zipfile._EndRecData(self.fp)
        if end is None:
            raise zipfile.BadZipFile('File is not a zip file')
        size, offset = end[zipfile._ECD_SIZE], end[zipfile._ECD_OFFSET]
        location = end[zipfile._ECD_LOCATION]
        if end[zipfile._ECD_SIGNATURE] == zipfile.stringEndArchive64:
            self.fp.seek(location)
            if self.fp.read(4) != zipfile.stringEndArchive64:
                # Python versions before the ZIP64 location normalization fix.
                location -= zipfile.sizeEndCentDir64 + zipfile.sizeEndCentDir64Locator
        concat = location - size - offset
        self.start_dir = offset + concat
        self._comment = end[zipfile._ECD_COMMENT]
        if self.start_dir < 0:
            raise zipfile.BadZipFile('Bad central directory offset')
        db = self.store.db
        db.execute('CREATE TABLE zip_index (id INTEGER PRIMARY KEY, offset INTEGER, info BLOB)')
        db.execute('CREATE UNIQUE INDEX zip_offsets ON zip_index(offset)')
        crc_arg = len(inspect.signature(zipfile.ZipInfo._decodeExtra).parameters) > 1
        self.fp.seek(self.start_dir)
        consumed, index = 0, 0
        while consumed < size:
            raw = self.fp.read(zipfile.sizeCentralDir)
            if len(raw) != zipfile.sizeCentralDir:
                raise zipfile.BadZipFile('Truncated central directory')
            fields = struct.unpack(zipfile.structCentralDir, raw)
            if fields[0] != zipfile.stringCentralDir:
                raise zipfile.BadZipFile('Bad central directory signature')
            name_len, extra_len, comment_len = fields[12:15]
            name = self.fp.read(name_len)
            extra, comment = self.fp.read(extra_len), self.fp.read(comment_len)
            consumed += zipfile.sizeCentralDir + name_len + extra_len + comment_len
            if consumed > size or len(name) != name_len or len(extra) != extra_len or len(comment) != comment_len:
                raise zipfile.BadZipFile('Truncated central directory')
            info = zipfile.ZipInfo(name.decode('utf-8' if fields[5] & 0x800 else 'cp437'))
            info.extra, info.comment, info.header_offset = extra, comment, fields[18]
            (info.create_version, info.create_system, info.extract_version, info.reserved,
             info.flag_bits, info.compress_type, stamp, date, info.CRC,
             info.compress_size, info.file_size) = fields[1:12]
            if info.extract_version > zipfile.MAX_EXTRACT_VERSION:
                raise NotImplementedError('Unsupported ZIP version')
            info.volume, info.internal_attr, info.external_attr = fields[15:18]
            info._raw_time = stamp
            info.date_time = ((date >> 9) + 1980, (date >> 5) & 15, date & 31,
                              stamp >> 11, (stamp >> 5) & 63, (stamp & 31) * 2)
            if crc_arg:
                info._decodeExtra(zlib.crc32(name))
            else:
                info._decodeExtra()
            info.header_offset += concat
            if info.header_offset < 0 or info.header_offset >= self.start_dir:
                raise zipfile.BadZipFile('Invalid local header offset')
            try:
                db.execute('INSERT INTO zip_index VALUES (?,?,?)', (index, info.header_offset, pickle.dumps(info)))
            except sqlite3.IntegrityError as exc:
                raise zipfile.BadZipFile('Overlapping local headers') from exc
            index += 1

    def infolist(self):
        import pickle
        for offset, raw in self.store.db.execute('SELECT offset,info FROM zip_index ORDER BY id'):
            info = pickle.loads(raw)
            next_offset = self.store.db.execute('SELECT min(offset) FROM zip_index WHERE offset>?', (offset,)).fetchone()[0]
            info._end_offset = self.start_dir if next_offset is None else next_offset
            yield info

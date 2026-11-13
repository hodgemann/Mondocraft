"""Backup zips for Options → Backup and Restore: a plain zip, or one protected with a password in the WinZip AES-256
format (AE-2), which 7-Zip, WinZip, The Unarchiver and Mondocraft itself open. Built on `cryptography`, already a
dependency, so no zip library is added.

write_zip({name: bytes}, password) -> bytes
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

AES_METHOD = 99           # compression method of an AES-encrypted entry; the real method is in its extra field
AES_EXTRA = 0x9901
SALT, KEY, VERIFIER, MAC = 16, 32, 2, 10   # AES-256: 16-byte salt, 32-byte keys, 2-byte check, 10-byte HMAC
PBKDF2_ROUNDS = 1000      # fixed by the format
MAX_TOTAL = 4 * 1024 ** 3  # unpacked bytes a backup may hold; a zip claiming more is refused before unpacking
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


def _inflate(data: bytes, method: int, size: int) -> bytes:
    if method == zipfile.ZIP_STORED:
        return data
    if method != zipfile.ZIP_DEFLATED:
        raise ValueError("The zip uses a compression method Mondocraft does not read.")
    d = zlib.decompressobj(-15)
    out = d.decompress(data, size + 1)
    if len(out) != size:
        raise ValueError("The zip is damaged.")
    return out


def read_zip(data: bytes, password: str | None = None) -> dict[str, bytes]:
    """Every file in the zip, name → bytes. Damaged or tampered data raises ValueError; nothing is half read."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, OSError, EOFError) as e:
        raise ValueError("The file is not a zip.") from e
    if sum(i.file_size for i in infos) > MAX_TOTAL:
        raise ValueError("The zip is too large to restore.")
    out = {}
    for info in infos:
        try:
            if not info.flag_bits & 1:
                out[info.filename] = z.read(info)
                continue
            if not password:
                raise PasswordNeeded("The backup is protected with a password.")
            if info.compress_type != AES_METHOD:  # the old ZipCrypto scheme, which zipfile reads itself
                try:
                    out[info.filename] = z.read(info, pwd=password.encode("utf-8"))
                except RuntimeError as e:
                    raise WrongPassword("Wrong password.") from e
                continue
            method = _aes_method(info)
            head = data[info.header_offset:info.header_offset + 30]
            if len(head) < 30 or head[:4] != b"PK\x03\x04":
                raise ValueError("The zip is damaged.")
            name_len, extra_len = struct.unpack("<HH", head[26:30])
            start = info.header_offset + 30 + name_len + extra_len
            body = data[start:start + info.compress_size]
            if len(body) != info.compress_size or len(body) < SALT + VERIFIER + MAC:
                raise ValueError("The zip is damaged.")
            ekey, mkey, check = _keys(password, body[:SALT])
            if not hmac.compare_digest(check, body[SALT:SALT + VERIFIER]):
                raise WrongPassword("Wrong password.")
            cipher, mac = body[SALT + VERIFIER:-MAC], body[-MAC:]
            if not hmac.compare_digest(hmac.new(mkey, cipher, "sha1").digest()[:MAC], mac):
                raise ValueError("The zip is damaged.")
            plain = _inflate(_ctr(ekey, cipher), method, info.file_size)
            if info.CRC and zlib.crc32(plain) != info.CRC:  # AE-1 keeps a CRC as well
                raise ValueError("The zip is damaged.")
            out[info.filename] = plain
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
            raise ValueError("The zip is damaged.") from e
    return out

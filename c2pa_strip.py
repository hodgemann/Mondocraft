"""Remove C2PA content credentials from downloaded images.

Black Forest Labs embeds a C2PA manifest in its images, and the manifest carries a small JPEG preview (256 px on the
long side). Some image viewers show that preview, stretched, instead of the full image. Removing the manifest leaves
the image pixels exactly as they were.

PNG: drops the caBX chunks. JPEG: drops the APP11 segments (JUMBF boxes, where C2PA lives). Other data is returned
unchanged.
"""
import struct

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _strip_png(blob: bytes) -> bytes:
    out, i = [PNG_SIG], len(PNG_SIG)
    while i + 8 <= len(blob):
        length, kind = struct.unpack(">I4s", blob[i:i + 8])
        end = i + 12 + length
        if end > len(blob):  # truncated: keep the rest as it is
            out.append(blob[i:])
            break
        if kind != b"caBX":
            out.append(blob[i:end])
        i = end
        if kind == b"IEND":
            out.append(blob[i:])
            break
    return b"".join(out)


def _strip_jpeg(blob: bytes) -> bytes:
    out, i = [blob[:2]], 2
    while i + 4 <= len(blob) and blob[i] == 0xFF:
        marker = blob[i + 1]
        if marker == 0xDA:  # start of scan: the compressed image follows
            break
        length = struct.unpack(">H", blob[i + 2:i + 4])[0]
        if marker != 0xEB:  # APP11
            out.append(blob[i:i + 2 + length])
        i += 2 + length
    out.append(blob[i:])
    return b"".join(out)


def strip_c2pa(blob: bytes) -> bytes:
    """The image without its C2PA manifest; anything that isn't a PNG or JPEG comes back unchanged."""
    if blob.startswith(PNG_SIG):
        return _strip_png(blob)
    if blob.startswith(b"\xff\xd8"):
        return _strip_jpeg(blob)
    return blob

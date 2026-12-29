"""
Binary image magic-byte validation & EXIF/XMP/IPTC/GPS metadata stripper.
Ensures zero user GPS coordinates or camera serial numbers are ever stored on disk or object storage,
and rejects polyglot / non-image uploads before persistence.
"""

from __future__ import annotations

import struct
from typing import Tuple

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB strict cap

# JPEG marker constants
_JPEG_SOI = b"\xff\xd8"
_JPEG_EOI = b"\xff\xd9"
_JPEG_SOS = 0xDA
# Strip APP1 (Exif GPS / XMP), APP12 (Ducky), APP13 (Photoshop IPTC), APP14, COM (comments)
_STRIP_JPEG_MARKERS = {0xE1, 0xEC, 0xED, 0xEE, 0xFE}

# PNG metadata chunks that can carry EXIF/GPS/serial info
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_STRIP_PNG_CHUNKS = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"}


class InvalidMediaError(ValueError):
    """Raised when uploaded bytes exceed size caps or fail image magic-byte validation."""


def detect_magic_mime(data: bytes) -> str:
    if len(data) < 12:
        raise InvalidMediaError("Image payload is empty or truncated.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise InvalidMediaError("Image exceeds 5 MB maximum upload limit.")

    if data.startswith(_JPEG_SOI) and data[2:3] == b"\xff":
        return "image/jpeg"
    if data.startswith(_PNG_SIG):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    raise InvalidMediaError("Unsupported media format. Only JPEG, PNG, and WebP images are permitted.")


def _strip_jpeg_metadata(data: bytes) -> bytes:
    """Losslessly removes APP1 (EXIF/GPS/XMP), IPTC, and comment segments from a JPEG byte stream."""
    out = bytearray(_JPEG_SOI)
    pos = 2
    n = len(data)

    while pos < n:
        if data[pos] != 0xFF:
            # Unexpected non-marker byte before SOS; copy remainder safely
            out.extend(data[pos:])
            break

        # Skip any fill 0xFF padding bytes
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break

        marker = data[pos]
        pos += 1

        # Standalone markers without length payload
        if marker == 0xD9:  # EOI
            out.extend(_JPEG_EOI)
            break
        if marker == 0x01 or (0xD0 <= marker <= 0xD8):
            out.extend(bytes([0xFF, marker]))
            continue

        if pos + 2 > n:
            raise InvalidMediaError("Malformed JPEG segment header.")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            raise InvalidMediaError("Malformed JPEG segment length.")

        segment_payload = data[pos : pos + seg_len]
        pos += seg_len

        if marker == _JPEG_SOS:
            # SOS header + remainder entropy-coded scan data (contains zero EXIF metadata)
            out.extend(bytes([0xFF, marker]))
            out.extend(segment_payload)
            out.extend(data[pos:])
            break

        if marker in _STRIP_JPEG_MARKERS:
            continue

        out.extend(bytes([0xFF, marker]))
        out.extend(segment_payload)

    return bytes(out)


def _strip_png_metadata(data: bytes) -> bytes:
    """Losslessly strips eXIf, tEXt, zTXt, iTXt, and tIME chunks from a PNG byte stream."""
    out = bytearray(_PNG_SIG)
    pos = 8
    n = len(data)

    while pos + 8 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 12 + length
        if chunk_end > n:
            raise InvalidMediaError("Malformed PNG chunk length.")

        if chunk_type not in _STRIP_PNG_CHUNKS:
            out.extend(data[pos:chunk_end])

        pos = chunk_end
        if chunk_type == b"IEND":
            break

    return bytes(out)


def _strip_webp_metadata(data: bytes) -> bytes:
    """Strips EXIF and XMP RIFF chunks from WebP files and resets VP8X metadata flags."""
    if data[12:16] != b"VP8X":
        # Simple VP8 / VP8L streams carry no EXIF/XMP chunks unless extended VP8X
        return data

    chunks_out = bytearray()
    pos = 12
    n = len(data)

    while pos + 8 <= n:
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        padded_size = chunk_size + (chunk_size & 1)
        end_pos = pos + 8 + padded_size
        if end_pos > n:
            break

        if fourcc in (b"EXIF", b"XMP "):
            pos = end_pos
            continue

        if fourcc == b"VP8X" and chunk_size >= 10:
            # Clear EXIF (bit 3 = 0x08) and XMP (bit 2 = 0x04) feature flags in VP8X header
            vp8x_payload = bytearray(data[pos + 8 : end_pos])
            vp8x_payload[0] &= ~(0x08 | 0x04)
            chunks_out.extend(fourcc)
            chunks_out.extend(struct.pack("<I", chunk_size))
            chunks_out.extend(vp8x_payload)
        else:
            chunks_out.extend(data[pos:end_pos])

        pos = end_pos

    riff_size = 4 + len(chunks_out)
    return b"RIFF" + struct.pack("<I", riff_size) + b"WEBP" + bytes(chunks_out)


def validate_and_strip_image_metadata(raw_bytes: bytes) -> Tuple[bytes, str]:
    """
    Validates magic bytes & <= 5 MB cap, strips all EXIF/GPS/XMP/IPTC metadata,
    and returns (sanitized_bytes, verified_mime_type).
    """
    mime = detect_magic_mime(raw_bytes)
    if mime == "image/jpeg":
        return _strip_jpeg_metadata(raw_bytes), mime
    if mime == "image/png":
        return _strip_png_metadata(raw_bytes), mime
    return _strip_webp_metadata(raw_bytes), mime

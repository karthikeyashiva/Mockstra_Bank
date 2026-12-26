"""Magic-byte, Pillow, and pypdf binary validation for uploaded images and PDFs."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader

from app.security.hashing import sha256_bytes
from app.utils.errors import ApiError

ALLOWED_IMAGE_MIMES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MIN_PROFILE_IMAGE_WIDTH = 256
MIN_PROFILE_IMAGE_HEIGHT = 256


def sanitize_filename(raw_name: str | None, fallback: str) -> str:
    name = Path(raw_name or fallback).name.strip()
    return name[:180] if name else fallback


def validate_image_upload(
    raw_bytes: bytes,
    filename: str | None,
    max_bytes: int,
    min_width: int = MIN_PROFILE_IMAGE_WIDTH,
    min_height: int = MIN_PROFILE_IMAGE_HEIGHT,
) -> tuple[str, str, int, str]:
    """Validate an uploaded image strictly via signature + Pillow decode.

    Returns ``(clean_filename, canonical_mime_type, byte_size, sha256_hex)``.
    Preserves original bytes with zero lossy re-compression.
    """
    if not raw_bytes:
        raise ApiError("EMPTY_FILE", "Uploaded image file is empty.", 400)
    if len(raw_bytes) > max_bytes:
        raise ApiError(
            "FILE_TOO_LARGE",
            f"Image exceeds configured storage limit of {max_bytes // (1024 * 1024)} MB.",
            413,
        )

    clean_name = sanitize_filename(filename, "image.png")
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ApiError(
            "UNSUPPORTED_FILE_TYPE",
            "Only JPG, JPEG, PNG, and WebP images are accepted.",
            400,
        )

    # Magic-byte header verification
    is_jpeg = raw_bytes[:3] == b"\xff\xd8\xff"
    is_png = raw_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    is_webp = len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    if not (is_jpeg or is_png or is_webp):
        raise ApiError(
            "INVALID_FILE_SIGNATURE",
            "File signature does not match a valid JPEG, PNG, or WebP image.",
            400,
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, Exception):
        raise ApiError("CORRUPT_IMAGE", "Uploaded image could not be verified.", 400)

    canonical_mime = ALLOWED_IMAGE_MIMES.get(fmt)
    if not canonical_mime:
        raise ApiError(
            "UNSUPPORTED_FILE_TYPE",
            "Only JPG, JPEG, PNG, and WebP images are accepted.",
            400,
        )
    if width < min_width or height < min_height:
        raise ApiError(
            "IMAGE_TOO_SMALL",
            f"Image resolution must be at least {min_width} x {min_height} pixels.",
            400,
        )

    return clean_name, canonical_mime, len(raw_bytes), sha256_bytes(raw_bytes)


def validate_pdf_upload(
    raw_bytes: bytes,
    filename: str | None,
    max_bytes: int,
) -> tuple[str, str, int, str, int]:
    """Validate an uploaded PDF via %PDF- signature and pypdf parse.

    Returns ``(clean_filename, 'application/pdf', byte_size, sha256_hex, page_count)``.
    """
    if not raw_bytes:
        raise ApiError("EMPTY_FILE", "Uploaded PDF file is empty.", 400)
    if len(raw_bytes) > max_bytes:
        raise ApiError(
            "FILE_TOO_LARGE",
            f"PDF exceeds configured storage limit of {max_bytes // (1024 * 1024)} MB.",
            413,
        )

    clean_name = sanitize_filename(filename, "document.pdf")
    if Path(clean_name).suffix.lower() != ".pdf":
        raise ApiError("UNSUPPORTED_FILE_TYPE", "Only .pdf files are supported.", 400)

    if not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise ApiError(
            "INVALID_FILE_SIGNATURE",
            "Uploaded file does not have a valid PDF signature.",
            400,
        )

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        if reader.is_encrypted:
            raise ApiError("ENCRYPTED_PDF", "Encrypted or password-protected PDFs are not supported.", 400)
        page_count = max(1, len(reader.pages))
        # Probe first page stream cleanly so malformed object streams fail with 400 instead of 500
        _ = reader.pages[0].extract_text()
    except ApiError:
        raise
    except Exception:
        raise ApiError("CORRUPT_PDF", "Uploaded PDF could not be parsed safely.", 400)

    return clean_name, "application/pdf", len(raw_bytes), sha256_bytes(raw_bytes), page_count

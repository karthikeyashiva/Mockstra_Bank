"""Argon2id password/PIN/recovery hashing and HMAC/SHA-256 token utilities."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_ARGON2 = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

_WHITESPACE_RE = re.compile(r"\s+")


def hash_password(password: str) -> str:
    return _ARGON2.hash(password)


def verify_password(stored_hash: str, candidate: str) -> bool:
    try:
        return bool(_ARGON2.verify(stored_hash, candidate))
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_pin(pin: str) -> str:
    if not re.fullmatch(r"\d{4}", pin):
        raise ValueError("Card PIN must be exactly 4 digits.")
    return _ARGON2.hash(pin)


def verify_pin(stored_hash: str, candidate: str) -> bool:
    if not re.fullmatch(r"\d{4}", candidate):
        return False
    try:
        return bool(_ARGON2.verify(stored_hash, candidate))
    except (VerifyMismatchError, InvalidHashError):
        return False


def normalize_recovery_answer(answer: str) -> str:
    """Normalize Unicode (NFKC), whitespace, and casing before salted Argon2id hashing."""
    normalized_unicode = unicodedata.normalize("NFKC", answer or "")
    return _WHITESPACE_RE.sub(" ", normalized_unicode).strip().casefold()


def hash_recovery_answer(answer: str) -> str:
    normalized = normalize_recovery_answer(answer)
    if not normalized:
        raise ValueError("Recovery answer cannot be empty.")
    return _ARGON2.hash(normalized)


def verify_recovery_answer(stored_hash: str, candidate: str) -> bool:
    normalized = normalize_recovery_answer(candidate)
    if not normalized:
        return False
    try:
        if _ARGON2.verify(stored_hash, normalized):
            return True
    except (VerifyMismatchError, InvalidHashError):
        return False

    # Backwards-compatible fallback for historical hashes created prior to NFKC/casefold normalization.
    legacy_normalized = _WHITESPACE_RE.sub(" ", (candidate or "").strip().lower())
    if legacy_normalized and legacy_normalized != normalized:
        try:
            return bool(_ARGON2.verify(stored_hash, legacy_normalized))
        except (VerifyMismatchError, InvalidHashError):
            return False
    return False


def hash_otp(otp: str, email: str, purpose: str, secret_key: str) -> str:
    """Salted HMAC-SHA256 digest bound to normalized email, purpose, and server secret."""
    salt = secrets.token_hex(16)
    msg = f"{salt}:{email.strip().lower()}:{purpose}:{otp}".encode("utf-8")
    digest = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{salt}${digest}"


def verify_otp(stored_hash: str, otp: str, email: str, purpose: str, secret_key: str) -> bool:
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    msg = f"{salt}:{email.strip().lower()}:{purpose}:{otp}".encode("utf-8")
    candidate = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, candidate)


def generate_secure_otp(length: int = 6) -> str:
    """Generate cryptographically secure numeric OTP using Python secrets."""
    if length < 4 or length > 10:
        raise ValueError("OTP length must be between 4 and 10 digits.")
    upper = 10**length
    return f"{secrets.randbelow(upper):0{length}d}"


def digest_token(token: str) -> str:
    """Return deterministic SHA-256 hex digest for opaque tokens and card PANs."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)

"""OWNER: M1. Phone privacy primitives. Never log a raw phone number.

- phone_enc   = AES-GCM(key=CT_PHONE_ENC_KEY_HEX, nonce=12 random bytes) -> nonce || ciphertext   (IVR callback only)
- phone_hash  = HMAC-SHA256(epoch_salt, normalised_phone); epoch_salt = HMAC(CT_PHONE_HASH_SALT, epoch_index)
                epoch_index = days_since_unix_epoch // CT_PHONE_SALT_EPOCH_DAYS (90) -> salt rotates every 90 days
- phone_prefix = first 6 digits of the national number (linked-vote heuristic)"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import UTC, datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings


def normalise_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[2:]
    return digits.lstrip("0")[-10:]


def _key() -> bytes:
    k = bytes.fromhex(settings.phone_enc_key_hex)
    if len(k) not in (16, 24, 32):
        raise ValueError("CT_PHONE_ENC_KEY_HEX must be 16/24/32 bytes hex")
    return k


def encrypt(plain: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_key()).encrypt(nonce, plain.encode("utf-8"), None)


def decrypt(blob: bytes) -> str:
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], None).decode("utf-8")


def epoch_index(now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    return int(now.timestamp() // 86400) // settings.phone_salt_epoch_days


def phone_hash(phone: str, now: datetime | None = None) -> str:
    salt = hmac.new(settings.phone_hash_salt.encode(), str(epoch_index(now)).encode(), hashlib.sha256).digest()
    return hmac.new(salt, normalise_phone(phone).encode(), hashlib.sha256).hexdigest()


def phone_prefix(phone: str) -> str:
    return normalise_phone(phone)[:6]


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()

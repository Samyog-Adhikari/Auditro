"""Local break-glass authentication using Argon2id and mandatory TOTP 2FA."""
from __future__ import annotations

import base64
import hashlib

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

_HASHER = PasswordHasher()


def _fernet_for_secret(secret_key: str) -> Fernet:
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def hash_password(plain: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if len(plain) < 12:
        raise ValueError("Password must be at least 12 characters.")
    return _HASHER.hash(plain)


def verify_password(plain: str, password_hash: str | None) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    if not password_hash or not plain:
        return False
    try:
        return bool(_HASHER.verify(password_hash, plain))
    except VerifyMismatchError:
        return False


def generate_totp_secret() -> str:
    """Generate a new Base32 TOTP shared secret."""
    return pyotp.random_base32()


def encrypt_totp_secret(secret: str, secret_key: str) -> str:
    """Encrypt a TOTP Base32 secret for storage."""
    token = _fernet_for_secret(secret_key).encrypt(secret.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_totp_secret(encrypted: str, secret_key: str) -> str | None:
    """Decrypt a stored TOTP secret; return None on invalid ciphertext."""
    try:
        raw = _fernet_for_secret(secret_key).decrypt(encrypted.encode("utf-8"))
        return raw.decode("utf-8")
    except InvalidToken:
        return None


def verify_totp_code(encrypted_secret: str | None, code: str, secret_key: str) -> bool:
    """Verify a 6-digit TOTP code against an encrypted user secret."""
    if not encrypted_secret or not code:
        return False
    secret = decrypt_totp_secret(encrypted_secret, secret_key)
    if not secret:
        return False
    cleaned = code.strip().replace(" ", "")
    return bool(pyotp.TOTP(secret).verify(cleaned, valid_window=1))

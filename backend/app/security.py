"""Encryption of stored secrets (UniFi API keys)."""
import base64
import hashlib

from cryptography.fernet import Fernet

from .config import get_settings


def _fernet() -> Fernet:
    secret = get_settings().hub_secret_key
    if not secret:
        raise RuntimeError("HUB_SECRET_KEY is not set; it is required to store API keys")
    try:
        return Fernet(secret.encode())
    except ValueError:
        # Accept any passphrase by deriving a valid Fernet key from it.
        digest = hashlib.sha256(secret.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()

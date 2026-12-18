"""AES-256-GCM key vault, masking, fingerprints, and encrypted backup helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

_ENC_PREFIX = "v1"
_BACKUP_FORMAT = "freeai_manager_backup_v1"
_PBKDF2_ITERATIONS = 310_000


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii"))


def _parse_master_key(raw: str) -> bytes:
    raw = raw.strip()
    if len(raw) == 64:
        try:
            key = bytes.fromhex(raw)
            if len(key) == 32:
                return key
        except ValueError:
            pass
    try:
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    # Derive deterministic 32-byte key from arbitrary passphrase env var
    return hashlib.sha256(raw.encode("utf-8")).digest()


class KeyVault:
    """Encrypts and decrypts upstream provider API keys using AES-256-GCM."""

    def __init__(self, master_key_path: Path, env_key: str = "") -> None:
        if env_key:
            self._key = _parse_master_key(env_key)
        else:
            master_key_path.parent.mkdir(parents=True, exist_ok=True)
            if master_key_path.exists():
                self._key = _parse_master_key(master_key_path.read_text(encoding="utf-8"))
            else:
                self._key = secrets.token_bytes(32)
                master_key_path.write_text(self._key.hex(), encoding="utf-8")
                try:
                    os.chmod(master_key_path, 0o600)
                except OSError:
                    # Windows ACLs do not map POSIX chmod
                    pass
        self._aesgcm = AESGCM(self._key)

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        nonce = secrets.token_bytes(12)
        ct = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
        return f"{_ENC_PREFIX}:{_b64e(nonce)}:{_b64e(ct)}"

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        parts = ciphertext.split(":")
        if len(parts) != 3 or parts[0] != _ENC_PREFIX:
            raise ValueError("Unsupported encrypted key format")
        nonce = _b64d(parts[1])
        ct = _b64d(parts[2])
        return self._aesgcm.decrypt(nonce, ct, None).decode("utf-8")


def key_fingerprint(provider_id: str, raw_key: str, base_url: str = "") -> str:
    """Deterministic SHA-256 fingerprint for deduplication without decrypting."""
    norm_provider = (provider_id or "").strip().lower()
    norm_key = (raw_key or "").strip()
    norm_url = (base_url or "").strip().rstrip("/").lower()
    payload = f"{norm_provider}|{norm_url}|{norm_key}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def mask_key(raw_key: str) -> str:
    """Safe display preview of an API key."""
    key = (raw_key or "").strip()
    if not key:
        return "(keyless)"
    if len(key) <= 10:
        return f"{key[:2]}***{key[-2:]}" if len(key) > 4 else "****"
    prefix_len = 6
    for prefix in ("sk-proj-", "sk-svcacct-", "github_pat_", "sk-ant-", "sk-or-", "nvapi-", "gsk_", "csk-"):
        if key.startswith(prefix):
            prefix_len = len(prefix) + 2
            break
    prefix_len = min(prefix_len, len(key) - 5)
    return f"{key[:prefix_len]}...{key[-4:]}"


def _derive_backup_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=_PBKDF2_ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_backup_blob(payload: dict, passphrase: str) -> dict:
    if len(passphrase) < 8:
        raise ValueError("Passphrase must be at least 8 characters long")
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    derived = _derive_backup_key(passphrase, salt)
    plaintext = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ct = AESGCM(derived).encrypt(nonce, plaintext, None)
    return {
        "format": _BACKUP_FORMAT,
        "kdf": "pbkdf2_sha256",
        "iterations": _PBKDF2_ITERATIONS,
        "salt": _b64e(salt),
        "nonce": _b64e(nonce),
        "ciphertext": _b64e(ct),
    }


def decrypt_backup_blob(blob: dict, passphrase: str) -> dict:
    if blob.get("format") != _BACKUP_FORMAT:
        raise ValueError("Unsupported backup format")
    iterations = int(blob.get("iterations", _PBKDF2_ITERATIONS))
    if iterations < 100_000 or iterations > 2_000_000:
        raise ValueError("Invalid KDF iterations")
    salt = _b64d(str(blob["salt"]))
    nonce = _b64d(str(blob["nonce"]))
    ct = _b64d(str(blob["ciphertext"]))
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    derived = kdf.derive(passphrase.encode("utf-8"))
    plaintext = AESGCM(derived).decrypt(nonce, ct, None).decode("utf-8")
    return json.loads(plaintext)

"""Tests for AES-256-GCM vault, fingerprinting, masking, backup encryption, and SQLite WAL DB."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.crypto import KeyVault, decrypt_backup_blob, encrypt_backup_blob, key_fingerprint, mask_key
from app.db import Database


def test_vault_roundtrip_and_persistence(tmp_path: Path) -> None:
    key_file = tmp_path / ".master.key"
    v1 = KeyVault(key_file)
    secret = "gsk_super_secret_test_key_1234567890"
    enc = v1.encrypt(secret)
    assert enc.startswith("v1:")
    assert secret not in enc
    assert v1.decrypt(enc) == secret

    # Reload from persisted key file
    v2 = KeyVault(key_file)
    assert v2.decrypt(enc) == secret


def test_mask_and_fingerprint() -> None:
    assert mask_key("") == "(keyless)"
    assert mask_key("gsk_abcdef1234567890") == "gsk_ab...7890"
    assert mask_key("sk-proj-1234567890abcdef") == "sk-proj-12...cdef"
    assert key_fingerprint("groq", "gsk_abc") == key_fingerprint("GROQ", "gsk_abc ")
    assert key_fingerprint("groq", "gsk_abc") != key_fingerprint("cerebras", "gsk_abc")


def test_encrypted_backup_roundtrip() -> None:
    payload = {"keys": [{"platform": "groq", "key": "gsk_test123456", "label": "main"}]}
    blob = encrypt_backup_blob(payload, "strong-passphrase-123")
    assert blob["format"] == "freeai_manager_backup_v1"
    assert "gsk_test123456" not in str(blob)
    restored = decrypt_backup_blob(blob, "strong-passphrase-123")
    assert restored == payload

    with pytest.raises(Exception):
        decrypt_backup_blob(blob, "wrong-passphrase")


def test_db_wal_seed_and_prune(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.seed_defaults()
    mode = db.fetch_one("PRAGMA journal_mode;")
    assert mode and list(mode.values())[0].lower() == "wal"

    pools = db.fetch_all("SELECT slug FROM pools ORDER BY slug")
    slugs = {p["slug"] for p in pools}
    assert {"auto", "auto:assist_fast", "auto:vision", "auto:agent_smart", "auto:ai_task"}.issubset(slugs)

    assts = db.fetch_all("SELECT slug FROM assistants")
    assert any(a["slug"] == "home_assistant" for a in assts)

    for i in range(15):
        db.execute(
            "INSERT INTO request_logs (request_id, created_at, requested_model, status_code) VALUES (?, ?, 'auto', 200)",
            (f"req-{i}", float(i + 1)),
        )
    deleted = db.prune_old_logs(retention_days=1, max_rows=100)
    assert deleted >= 15
    db.close()

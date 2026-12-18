"""Tests for bulk import (FreeLLMAPI JSON, CSV, .env, raw prefixes, folder scan, encrypted export)."""

from __future__ import annotations

import json
from pathlib import Path


def test_import_freellmapi_json_preview_and_commit(client) -> None:
    payload = {
        "keys": [
            {"platform": "groq", "key": "gsk_11111111111111111111", "label": "groq-1"},
            {"platform": "google", "key": "AIzaSyTestKey12345678901234567890", "label": "gemini-1"},
            {"platform": "siliconflow_cn", "key": "sk-cn-9999999999999999", "label": "blocked-cn"},
            {"platform": "groq", "key": "gsk_11111111111111111111", "label": "groq-dup"},
        ],
        "routing": {"strategy": "fastest"},
    }
    prev = client.post(
        "/api/import/preview",
        json={"content": json.dumps(payload), "filename": "freellmapi.json"},
    )
    assert prev.status_code == 200
    data = prev.json()
    assert "freellmapi_json" in data["formats_detected"]
    assert data["has_routing_config"] is True
    assert data["summary"]["new"] == 2
    assert data["summary"]["duplicate"] == 1
    assert data["summary"]["china_gated"] == 1

    # Ensure raw keys are NOT leaked in preview response
    assert "gsk_11111111111111111111" not in json.dumps(data)

    commit = client.post(
        "/api/import/commit",
        json={"preview_token": data["preview_token"], "validate_after_import": False},
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 2
    assert commit.json()["skipped"] == 2

    keys = client.get("/api/keys").json()
    assert len(keys) == 2
    assert all("gsk_11111111111111111111" not in str(k) for k in keys)

    # Strategy imported into auto pool
    pools = client.get("/api/pools").json()
    auto_pool = next(p for p in pools if p["slug"] == "auto")
    assert auto_pool["strategy"] == "fastest"

    # Re-importing exports clean FreeLLMAPI JSON
    exported = client.get("/api/export/freellmapi").json()
    assert len(exported["keys"]) == 2
    platforms = {k["platform"] for k in exported["keys"]}
    assert platforms == {"groq", "google"}


def test_import_csv_env_and_raw_prefix_detection(client) -> None:
    env_text = "\n".join(
        [
            "GROQ_API_KEY=gsk_env_key_1234567890",
            "OPENROUTER_API_KEY=sk-or-v1-envkey1234567890",
            "MY_CUSTOM_KEY=nvapi-1234567890abcdef",
        ]
    )
    prev_env = client.post("/api/import/preview", json={"content": env_text, "filename": ".env"}).json()
    assert prev_env["summary"]["new"] == 3
    providers = {i["provider_id"] for i in prev_env["items"]}
    assert providers == {"groq", "openrouter", "nvidia_nim"}

    csv_text = "provider,key,label\ncerebras,csk-1234567890abcdef,cb-1\nmistral,mistral_key_1234567890,ms-1\n"
    prev_csv = client.post("/api/import/preview", json={"content": csv_text, "filename": "keys.csv"}).json()
    assert prev_csv["summary"]["new"] == 2
    assert "csv" in prev_csv["formats_detected"]

    raw_text = "gsk_rawlinekey1234567890\nunknownrawtoken9876543210\n"
    prev_raw = client.post("/api/import/preview", json={"content": raw_text, "filename": "bulk.txt"}).json()
    assert prev_raw["summary"]["new"] == 1
    assert prev_raw["summary"]["unknown_provider"] == 1
    unknown_id = next(i["id"] for i in prev_raw["items"] if i["status"] == "unknown_provider")
    commit = client.post(
        "/api/import/commit",
        json={
            "preview_token": prev_raw["preview_token"],
            "provider_overrides": {unknown_id: "mistral"},
            "validate_after_import": False,
        },
    ).json()
    assert commit["imported"] == 2


def test_import_share_folder_scan_and_delete(client, tmp_settings) -> None:
    folder: Path = tmp_settings.share_import_dir
    sub = folder / "batch1"
    sub.mkdir(parents=True, exist_ok=True)
    f1 = sub / "keys.env"
    f1.write_text("GROQ_API_KEY=gsk_folder_key_1111111111\n", encoding="utf-8")
    f2 = folder / "more.txt"
    f2.write_text("csk-folderkey22222222222\n", encoding="utf-8")

    # Path traversal blocked
    bad = client.post("/api/import/scan-folder", json={"subdir": "../../etc"})
    assert bad.status_code == 400

    scan = client.post("/api/import/scan-folder", json={})
    assert scan.status_code == 200
    data = scan.json()
    assert data["files_scanned"] == 2
    assert data["summary"]["new"] == 2

    commit = client.post(
        "/api/import/commit",
        json={
            "preview_token": data["preview_token"],
            "delete_scanned_files": True,
            "validate_after_import": False,
        },
    ).json()
    assert commit["imported"] == 2
    assert commit["deleted_files"] == 2
    assert not f1.exists()
    assert not f2.exists()

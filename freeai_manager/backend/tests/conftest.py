"""Shared pytest fixtures for FreeAI Manager backend tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def tmp_settings(tmp_path: Path) -> Settings:
    repo_root = Path(__file__).resolve().parents[3]
    catalog_path = repo_root / "catalog" / "providers.json"
    share_dir = tmp_path / "share_import"
    share_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=tmp_path / "data",
        share_import_dir=share_dir,
        catalog_path=catalog_path,
        static_dir=tmp_path / "nonexistent_static",
        remote_catalog_url="",
        models_dev_url="",
        encryption_key="test-master-key-for-freeai-manager-unit-tests",
        max_probe_concurrency=2,
        probe_rate_per_provider_sec=0.0,
    )


@pytest.fixture()
def client(tmp_settings: Settings):
    app = create_app(tmp_settings, enable_background_workers=False)
    with TestClient(app) as c:
        yield c

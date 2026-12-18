"""Tests for curated provider catalog, direct api_key_url links, and anti-China filtering."""

from __future__ import annotations


def test_catalog_global_easy_and_no_china(client) -> None:
    resp = client.get("/api/catalog")
    assert resp.status_code == 200
    data = resp.json()
    assert data["hide_china_gated"] is True
    assert data["china_hidden_count"] >= 10

    providers = data["providers"]
    ids = {p["id"] for p in providers}
    assert {"google_ai_studio", "groq", "cerebras", "openrouter", "mistral", "github_models", "nvidia_nim"}.issubset(ids)
    # Zero China-gated providers should be returned
    for p in providers:
        assert p["onboarding"] != "china_gated"
        assert p["api_key_url"].startswith("https://")
        assert p["id"] not in {"modelscope", "siliconflow_cn", "qianfan", "baidu", "hunyuan", "iflytek"}


def test_catalog_category_filter(client) -> None:
    free = client.get("/api/catalog?category=free").json()["providers"]
    assert all(p["onboarding"] == "global_easy" for p in free)

    paid = client.get("/api/catalog?category=paid").json()["providers"]
    assert all(p["onboarding"] == "global_card_or_paid" for p in paid)

    local = client.get("/api/catalog?category=local").json()["providers"]
    assert all(p["onboarding"] == "local" for p in local)


def test_catalog_blocks_china_key_creation(client) -> None:
    resp = client.post(
        "/api/keys",
        json={"provider_id": "custom", "base_url": "https://api.siliconflow.cn/v1", "key": "sk-test1234567890"},
    )
    assert resp.status_code == 400
    assert "anti-China" in resp.json()["detail"]

"""Tests for v0.2.0 smart model sets, feasibility scoring, 410 quarantine, and batch verify."""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_410_gone_auto_quarantines_model_without_banning_key(client, monkeypatch) -> None:
    client.post("/api/keys", json={"provider_id": "nvidia_nim", "key": "nvapi-testkey11111111", "label": "nv"})
    client.post("/api/keys", json={"provider_id": "google_ai_studio", "key": "AIzaSyTest22222222222222", "label": "gg"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    # Force NVIDIA first via preferred model
    auto_pool = db.fetch_one("SELECT id FROM pools WHERE slug = 'auto'")
    client.patch(
        f"/api/pools/{auto_pool['id']}",
        json={"preferred_models": ["nvidia_nim/meta/llama-3.3-70b-instruct"]},
    )

    async def fake_post(self, url, headers=None, json=None):
        if "nvidia.com" in str(url):
            return httpx.Response(410, text="Model has reached end of life", request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-ok",
                "object": "chat.completion",
                "model": json["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK from Gemini!"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    resp = client.post("/v1/chat/completions", json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    assert resp.headers.get("X-FreeAI-Provider") == "google_ai_studio"

    nv_key = db.fetch_one("SELECT status FROM api_keys WHERE provider_id = 'nvidia_nim'")
    assert nv_key["status"] == "healthy"

    nv_model = db.fetch_one(
        "SELECT id, health_status, quarantined_until, err_count FROM models WHERE provider_id = 'nvidia_nim' AND model_id = 'meta/llama-3.3-70b-instruct'"
    )
    assert nv_model["health_status"] == "quarantined"
    assert nv_model["quarantined_until"] > 0
    assert nv_model["err_count"] == 1

    # Reset health unquarantines the model
    reset = client.patch(f"/api/models/{nv_model['id']}", json={"reset_health": True})
    assert reset.status_code == 200
    assert reset.json()["health_status"] == "unknown"
    assert reset.json()["quarantined_until"] == 0.0


def test_pool_filters_tokens_latency_verified_and_strict(client) -> None:
    client.post("/api/keys", json={"provider_id": "google_ai_studio", "key": "AIzaSyFilterTest111111", "label": "gg"})
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_filtertest22222222", "label": "gr"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    # Mark Gemini 2.5 Flash as verified fast with 1M context, Groq Llama 3.3 as slower with 128K context
    db.execute(
        "UPDATE models SET health_status = 'verified', ok_count = 5, avg_latency_ms = 650 WHERE provider_id = 'google_ai_studio' AND model_id = 'gemini-2.5-flash'"
    )
    db.execute(
        "UPDATE models SET health_status = 'verified', ok_count = 2, avg_latency_ms = 4200 WHERE provider_id = 'groq' AND model_id = 'llama-3.3-70b-versatile'"
    )

    pool = client.post(
        "/api/pools",
        json={
            "slug": "ultra_fast_verified",
            "name": "Ultra Fast Verified",
            "min_context_tokens": 500000,
            "max_latency_ms": 1500,
            "only_verified": True,
            "excluded_providers": ["groq"],
        },
    ).json()
    pid = pool["id"]

    cands_res = client.get(f"/api/pools/{pid}/candidates")
    assert cands_res.status_code == 200
    cands = cands_res.json()["candidates"]
    assert len(cands) == 1
    assert cands[0]["full_id"] == "google_ai_studio/gemini-2.5-flash"

    # Auto-select and lock strict
    auto_res = client.post(f"/api/pools/{pid}/auto-select", json={"max_models": 4, "max_per_provider": 1, "lock_strict": True})
    assert auto_res.status_code == 200
    assert auto_res.json()["pool"]["strict_models"] is True
    assert "google_ai_studio/gemini-2.5-flash" in auto_res.json()["preferred_models"]


@pytest.mark.asyncio
async def test_verify_models_batch(client, monkeypatch) -> None:
    client.post("/api/keys", json={"provider_id": "google_ai_studio", "key": "AIzaSyVerify11111111", "label": "gg"})
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_verify222222222222", "label": "gr"})
    client.post("/api/keys", json={"provider_id": "huggingface", "key": "hf_verify333333333333", "label": "hf"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    async def fake_post(self, url, headers=None, json=None):
        u = str(url)
        if "huggingface.co" in u:
            return httpx.Response(402, text="No credits", request=httpx.Request("POST", url))
        if "groq.com" in u:
            return httpx.Response(410, text="Model retired", request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = client.post("/api/models/verify-batch", json={"limit": 3})
    assert res.status_code == 200
    data = res.json()
    assert data["tested"] == 3
    assert data["verified"] >= 1
    assert data["quarantined"] >= 1
    assert data["key_errors"] >= 1

    # Models API returns feasibility scores and health status
    models = client.get("/api/models?health_status=verified").json()
    assert len(models) >= 1
    assert models[0]["feasibility_score"] > 50

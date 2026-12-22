"""Tests for management CRUD endpoints, /v1/models, gateway auth, and /api/ha/bootstrap."""

from __future__ import annotations


def test_health_models_and_bootstrap(client) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    models = client.get("/v1/models")
    assert models.status_code == 200
    ids = {m["id"] for m in models.json()["data"]}
    assert "auto" in ids
    assert "auto:assist_fast" in ids
    assert "auto:vision" in ids
    assert "assistant:home_assistant" in ids

    boot = client.get("/api/ha/bootstrap")
    assert boot.status_code == 200
    assert boot.json()["status"] == "ok"
    assert len(boot.json()["assistants"]) >= 1
    assert len(boot.json()["pools"]) >= 5


def test_assistants_and_pools_crud(client) -> None:
    asst = client.post(
        "/api/assistants",
        json={
            "slug": "security_cam",
            "name": "Security Camera Analyst",
            "model_target": "auto:vision",
            "system_prompt": "Describe people and vehicles concisely.",
            "temperature": 0.2,
        },
    )
    assert asst.status_code == 201
    aid = asst.json()["id"]

    upd = client.patch(f"/api/assistants/{aid}", json={"temperature": 0.1})
    assert upd.status_code == 200
    assert upd.json()["temperature"] == 0.1

    pool = client.post(
        "/api/pools",
        json={
            "slug": "cameras_free",
            "name": "Cameras Free Only",
            "strategy": "balanced",
            "require_vision": True,
            "free_only": True,
        },
    )
    assert pool.status_code == 201
    assert pool.json()["slug"] == "auto:cameras_free"
    pid = pool.json()["id"]

    assert client.delete(f"/api/pools/{pid}").status_code == 200
    assert client.delete(f"/api/assistants/{aid}").status_code == 200


def test_gateway_auth_enforcement(client) -> None:
    gen = client.post("/api/settings/generate-gateway-key")
    assert gen.status_code == 200
    gw_key = gen.json()["gateway_api_key"]
    assert gw_key.startswith("fam_")

    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/models", headers={"Authorization": f"Bearer {gw_key}"}).status_code == 200


def test_index_html_served_with_no_cache_headers(tmp_settings) -> None:
    from fastapi.testclient import TestClient
    from app.main import create_app

    tmp_settings.static_dir.mkdir(parents=True, exist_ok=True)
    (tmp_settings.static_dir / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")

    app = create_app(tmp_settings, enable_background_workers=False)
    with TestClient(app) as c:
        res = c.get("/")
        assert res.status_code == 200
        cc = res.headers.get("cache-control", "").lower()
        assert "no-store" in cc
        assert "no-cache" in cc
        assert res.headers.get("pragma", "").lower() == "no-cache"
        spa_res = c.get("/some/ingress/route")
        assert spa_res.status_code == 200
        assert "no-store" in spa_res.headers.get("cache-control", "").lower()

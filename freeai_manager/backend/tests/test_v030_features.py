"""Tests for v0.3.0: FreeLLMAPI direct migrator, prompt classifier, contextual bandit, and web search grounding."""

from __future__ import annotations

import json

import httpx
import pytest

from app.prompt_classifier import classify_prompt, ucb_score
from app.web_search import parse_ddg_html, parse_searxng_json, should_trigger_web_search


def test_prompt_classifier_all_categories() -> None:
    assert classify_prompt([{"role": "user", "content": [{"type": "text", "text": "Who is there?"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc"}}]}]).category == "vision"
    assert classify_prompt([{"role": "user", "content": "Return JSON only with temperature"}], wants_json=False).category == "json_task"
    assert classify_prompt([{"role": "user", "content": "Turn on kitchen light"}], has_tools=True).category == "voice_fast"
    assert classify_prompt([{"role": "user", "content": "Explain this Python traceback and refactor the SQL query:\n```python\ndef foo(): pass\n```"}]).category == "coding_reasoning"
    assert classify_prompt([{"role": "user", "content": "I would like a nice friendly poem about autumn mornings in the countryside near a quiet river with birds singing softly in the tall oak trees and gentle warm sunlight filtering through golden leaves everywhere."}]).category == "general"


def test_contextual_bandit_ucb_prefers_strong_performer(client) -> None:
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_bandit_11111111111", "label": "gr"})
    client.post("/api/keys", json={"provider_id": "cerebras", "key": "csk-bandit_22222222222", "label": "cb"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    engine = client.app.state.router_engine
    # Simulate Groq succeeding fast and Cerebras failing repeatedly for voice_fast
    for _ in range(5):
        engine.record_bandit_outcome("groq", "llama-3.1-8b-instant", "voice_fast", True, 350.0, 131072)
        engine.record_bandit_outcome("cerebras", "llama3.1-8b", "voice_fast", False, 2500.0, 131072)

    assert ucb_score(5, 4.7, 10) > ucb_score(5, 0.0, 10)
    stats = client.get("/api/bandit/stats").json()
    assert len(stats) >= 2
    groq_stat = next(s for s in stats if s["provider_id"] == "groq" and s["category"] == "voice_fast")
    assert groq_stat["mean_reward"] > 0.85


def test_web_search_triggers_and_parsers() -> None:
    assert should_trigger_web_search("prendé la luz del living", "auto") is False
    assert should_trigger_web_search("turn on bedroom lights", "auto") is False
    assert should_trigger_web_search("qué noticias hay hoy del dólar?", "auto") is True
    assert should_trigger_web_search("latest Home Assistant release 2026", "auto") is True
    assert should_trigger_web_search("anything", "always") is True
    assert should_trigger_web_search("latest news today", "off") is False

    ddg_html = """
    <div class="result">
      <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.home-assistant.io%2Fblog%2F">Home Assistant Blog</a>
      <a class="result__snippet">Latest smart home release notes and features.</a>
    </div>
    """
    parsed = parse_ddg_html(ddg_html, max_results=3)
    assert len(parsed) == 1
    assert parsed[0]["url"] == "https://www.home-assistant.io/blog/"
    assert "release notes" in parsed[0]["snippet"]

    sx = parse_searxng_json({"results": [{"title": "HA", "url": "https://example.com", "content": "Test"}]})
    assert sx[0]["title"] == "HA"


@pytest.mark.asyncio
async def test_playground_web_grounding_and_category_meta(client, monkeypatch) -> None:
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_ws_test_1111111111", "label": "gr"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    async def fake_search(query, engine_override="", max_results_override=None):
        return [{"title": "Dolar Hoy", "url": "https://example.com/dolar", "snippet": "Cotizacion actualizada."}]

    monkeypatch.setattr(client.app.state.web_search, "search", fake_search)

    captured_messages = []
    captured_payloads = []

    async def fake_post(self, url, headers=None, json=None):
        captured_payloads.append(dict(json or {}))
        captured_messages.extend((json or {}).get("messages", []))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "According to [1]..."}}], "usage": {"prompt_tokens": 20, "completion_tokens": 8}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = client.post(
        "/api/playground/chat",
        json={
            "model": "auto",
            "web_search": "auto",
            "messages": [{"role": "user", "content": "cotización del dólar hoy"}],
        },
    )
    assert res.status_code == 200
    meta = res.json()["meta"]
    assert meta["web_search_used"] is True
    assert meta["category"] == "voice_fast"
    assert len(meta["web_sources"]) == 1
    assert any("Live web search results" in str(m.get("content", "")) for m in captured_messages)
    # Non-standard internal 'web_search' field must never leak into upstream OpenAI payloads
    assert captured_payloads and all("web_search" not in p for p in captured_payloads)

    # Encrypted web search API key stored cleanly without leaking plaintext
    upd = client.patch("/api/settings", json={"web_search_engine": "brave", "web_search_api_key": "BSA_secret_key"})
    assert upd.status_code == 200
    assert upd.json()["web_search_api_key_set"] is True
    assert "BSA_secret_key" not in json.dumps(upd.json())


@pytest.mark.asyncio
async def test_playground_image_chat_normalizes_large_image_and_strips_web_search(client, monkeypatch) -> None:
    import base64
    from io import BytesIO
    from PIL import Image

    client.post("/api/keys", json={"provider_id": "google_ai_studio", "key": "AIzaSyTestVisionKey1234567890", "label": "g"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    # Generate a noisy high-res PNG (>500 KB base64) to exercise server-side normalization
    img = Image.effect_noise((1600, 1000), 60).convert("RGB")
    buf = BytesIO()
    img.save(buf, format="PNG")
    big_data_url = f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    assert len(big_data_url) > 480_000

    captured = {}

    async def fake_post(self, url, headers=None, json=None):
        captured.update(json or {})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "I see textured noise."}}], "usage": {"prompt_tokens": 30, "completion_tokens": 6}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    res = client.post(
        "/api/playground/chat",
        json={
            "model": "auto:vision",
            "web_search": "auto",
            "image_data_url": big_data_url,
            "messages": [{"role": "user", "content": "What is in this image?"}],
        },
    )
    assert res.status_code == 200
    assert "web_search" not in captured
    user_parts = captured["messages"][-1]["content"]
    assert isinstance(user_parts, list)
    img_part = next(p for p in user_parts if p.get("type") == "image_url")
    sent_url = img_part["image_url"]["url"]
    assert sent_url.startswith("data:image/jpeg;base64,")
    assert len(sent_url) < len(big_data_url)


@pytest.mark.asyncio
async def test_direct_freellmapi_migrator_resolves_urls_and_profiles(client, monkeypatch) -> None:
    async def fake_get(self, url, headers=None):
        u = str(url)
        if u.endswith("/api/keys/providers"):
            return httpx.Response(
                200,
                json={"providers": [{"id": "agnes", "baseUrl": "https://api.agnes.example/v1"}, {"id": "groq", "baseUrl": "https://api.groq.com/openai/v1"}]},
                request=httpx.Request("GET", url),
            )
        if u.endswith("/api/keys/export"):
            return httpx.Response(404, request=httpx.Request("GET", url))
        if u.endswith("/api/export"):
            return httpx.Response(404, request=httpx.Request("GET", url))
        if u.endswith("/api/keys?includeRaw=true") or u.endswith("/api/keys"):
            return httpx.Response(
                200,
                json={
                    "keys": [
                        {"platform": "agnes", "key": "ag_***masked", "label": "a0", "status": "healthy"},
                        {"platform": "groq", "key": "gsk_***masked", "label": "g0", "status": "error"},
                        {"platform": "siliconflow_cn", "key": "sk-cn-***", "label": "cn0", "status": "healthy"},
                    ]
                },
                request=httpx.Request("GET", url),
            )
        if u.endswith("/v1/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "auto:ha_vision", "name": "HA Vision"}]},
                request=httpx.Request("GET", url),
            )
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    paired = json.dumps(
        {
            "keys": [
                {"platform": "agnes", "key": "ag_real_key_11111111", "label": "a0"},
                {"platform": "groq", "key": "gsk_dead_key_22222222", "label": "g0"},
                {"platform": "siliconflow_cn", "key": "sk-cn-blocked-333333", "label": "cn0"},
            ]
        }
    )

    prev = client.post(
        "/api/migrate/freellmapi/preview",
        json={
            "base_url": "http://192.168.1.100:3001",
            "exported_json": paired,
            "only_healthy": True,
            "import_profiles": True,
        },
    )
    assert prev.status_code == 200
    data = prev.json()
    assert data["provider_urls_resolved"] == 2
    assert data["skipped_unhealthy"] == 1
    assert data["summary"]["new"] == 1
    assert data["summary"]["china_gated"] == 1
    assert any(p["slug"] == "auto:ha_vision" for p in data["detected_profiles"])
    # Native first-class 'agnes' provider keeps its resolved baseUrl and provider_id
    new_item = next(i for i in data["items"] if i["status"] == "new")
    assert new_item["provider_id"] == "agnes"
    assert new_item["base_url"] == "https://api.agnes.example/v1"

    commit = client.post(
        "/api/migrate/freellmapi/commit",
        json={
            "preview_token": data["preview_token"],
            "validate_after_import": False,
            "create_profiles": data["detected_profiles"],
        },
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 1
    assert commit.json()["created_pools"] == 1
    pools = {p["slug"] for p in client.get("/api/pools").json()}
    assert "auto:ha_vision" in pools


@pytest.mark.asyncio
async def test_sync_freellmapi_models_one_click(client, monkeypatch) -> None:
    async def fake_get(self, url, headers=None):
        u = str(url)
        if u.endswith("/api/keys/providers"):
            return httpx.Response(
                200,
                json={
                    "providers": [
                        {"id": "agnes", "baseUrl": "https://api.agnes.example/v1"},
                        {"id": "groq", "baseUrl": "https://api.groq.com/openai/v1"},
                        {"id": "openrouter", "baseUrl": "https://openrouter.ai/api/v1"},
                    ]
                },
                request=httpx.Request("GET", url),
            )
        if u.endswith("/api/models"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "platform": "groq",
                            "id": "llama-3.3-70b-versatile-sync",
                            "context_window": 131072,
                            "tools": True,
                        },
                        {
                            "platform": "openrouter",
                            "id": "google/gemma-3-27b-it:free",
                            "vision": True,
                            "pricing": {"prompt": "0", "completion": "0"},
                        },
                        {
                            "platform": "openrouter",
                            "id": "openai/gpt-4o-paid-test",
                            "pricing": {"prompt": "0.005", "completion": "0.015"},
                        },
                        {
                            "platform": "agnes",
                            "id": "agnes-2.5-flash",
                            "vision": True,
                        },
                        {
                            "platform": "siliconflow_cn",
                            "id": "qwen-cn-blocked",
                        },
                        {
                            "platform": "groq",
                            "id": "whisper-large-v3",
                        },
                    ]
                },
                request=httpx.Request("GET", url),
            )
        if u.endswith("/v1/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "auto:ha_vision", "name": "HA Vision"}]},
                request=httpx.Request("GET", url),
            )
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = client.post(
        "/api/migrate/freellmapi/sync-models",
        json={"base_url": "http://local-freellmapi-gateway:3001", "include_profiles": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["total_models"] >= 3
    assert body["created_pools"] == 1
    assert body["skipped_china_gated"] == 1
    assert "agnes" in body["providers_matched"]

    models = client.get("/api/models").json()
    by_key = {(m["provider_id"], m["model_id"]): m for m in models}
    assert ("agnes", "agnes-2.5-flash") in by_key
    assert by_key[("agnes", "agnes-2.5-flash")]["supports_vision"] is True
    assert ("openrouter", "openai/gpt-4o-paid-test") in by_key
    assert by_key[("openrouter", "openai/gpt-4o-paid-test")]["enabled"] is False
    assert ("openrouter", "google/gemma-3-27b-it:free") in by_key
    assert by_key[("openrouter", "google/gemma-3-27b-it:free")]["enabled"] is True
    assert ("groq", "whisper-large-v3") not in by_key
    assert all(m["model_id"] != "auto:ha_vision" for m in models)

    pools = {p["slug"] for p in client.get("/api/pools").json()}
    assert "auto:ha_vision" in pools


@pytest.mark.asyncio
async def test_freellmapi_preview_warns_on_401_even_with_bearer_token(client, monkeypatch) -> None:
    async def fake_get(self, url, headers=None):
        u = str(url)
        if u.endswith("/v1/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "auto:ha_vision", "name": "HA Vision"}]},
                request=httpx.Request("GET", url),
            )
        if "/api/keys" in u:
            return httpx.Response(401, json={"error": "Unauthorized"}, request=httpx.Request("GET", url))
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = client.post(
        "/api/migrate/freellmapi/preview",
        json={
            "base_url": "http://192.168.1.100:3001",
            "bearer_token": "sk-proxy-only",
            "import_profiles": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert any("401" in w and "Admin Email" in w for w in body["warnings"])
    assert any(p["slug"] == "auto:ha_vision" for p in body["detected_profiles"])


@pytest.mark.asyncio
async def test_freellmapi_preview_uses_reauth_password_header_for_export(client, monkeypatch) -> None:
    seen_reauth = []

    async def fake_post(self, url, json=None, headers=None):
        if str(url).endswith("/api/auth/login"):
            return httpx.Response(200, json={"token": "adm_jwt_123"}, request=httpx.Request("POST", url))
        return httpx.Response(404, request=httpx.Request("POST", url))

    async def fake_get(self, url, headers=None):
        u = str(url)
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        if "/api/keys/export" in u:
            seen_reauth.append((u, hdrs.get("x-reauth-password")))
            if hdrs.get("x-reauth-password") == "SuperSecret!":
                return httpx.Response(
                    200,
                    json={
                        "keys": [
                            {"platform": "agnes", "key": "sk-agnes-real-12345678", "label": "a0"},
                            {"platform": "airforce", "key": "sk-air-real-87654321"},
                            {"platform": "tavily", "key": "tvly-skip-11111111"},
                        ]
                    },
                    request=httpx.Request("GET", url),
                )
            return httpx.Response(403, request=httpx.Request("GET", url))
        if u.endswith("/api/keys/providers"):
            return httpx.Response(200, json={"providers": []}, request=httpx.Request("GET", url))
        if u.endswith("/v1/models"):
            return httpx.Response(200, json={"data": []}, request=httpx.Request("GET", url))
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    res = client.post(
        "/api/migrate/freellmapi/preview",
        json={
            "base_url": "http://192.168.1.100:3001",
            "email": "admin@example.com",
            "password": "SuperSecret!",
            "only_healthy": True,
        },
    )
    assert res.status_code == 200
    assert seen_reauth
    assert any("format=json&healthy=true" in u and pw == "SuperSecret!" for u, pw in seen_reauth)
    data = res.json()
    assert data["summary"]["new"] == 2
    assert data["summary"]["unknown_provider"] == 0
    providers = {i["provider_id"] for i in data["items"]}
    assert providers == {"agnes", "custom"}


@pytest.mark.asyncio
async def test_freellmapi_saved_credentials_reused_by_one_click_sync(client, monkeypatch) -> None:
    upd = client.patch(
        "/api/settings",
        json={
            "freellmapi_url": "http://192.168.1.100:3001",
            "freellmapi_email": "saved-admin@example.com",
            "freellmapi_password": "SavedPassword#1",
            "freellmapi_api_key": "fl_proxy_saved_token_999",
        },
    )
    assert upd.status_code == 200
    s = upd.json()
    assert s["freellmapi_password_set"] is True
    assert s["freellmapi_api_key_set"] is True
    assert "SavedPassword#1" not in json.dumps(s)
    assert "fl_proxy_saved_token_999" not in json.dumps(s)

    seen_login = {}
    seen_bearer = []

    async def fake_post(self, url, json=None, headers=None):
        if str(url).endswith("/api/auth/login"):
            seen_login.update(json or {})
            return httpx.Response(200, json={"token": "adm_tok_xyz"}, request=httpx.Request("POST", url))
        return httpx.Response(404, request=httpx.Request("POST", url))

    async def fake_get(self, url, headers=None):
        u = str(url)
        auth = (headers or {}).get("Authorization", "")
        if u.endswith("/v1/models"):
            seen_bearer.append(auth)
            return httpx.Response(
                200,
                json={"data": [{"id": "groq/llama-3.3-70b-saved-cred", "owned_by": "groq"}]},
                request=httpx.Request("GET", url),
            )
        if u.endswith("/api/keys/providers"):
            return httpx.Response(200, json={"providers": []}, request=httpx.Request("GET", url))
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    # Empty body — identical to clicking '1-Click FreeLLMAPI Models' in Pools & Models
    res = client.post("/api/migrate/freellmapi/sync-models", json={})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["source_url"] == "http://192.168.1.100:3001"
    assert seen_login == {"email": "saved-admin@example.com", "password": "SavedPassword#1"}
    assert "Bearer fl_proxy_saved_token_999" in seen_bearer
    assert any(m["model_id"] == "llama-3.3-70b-saved-cred" for m in client.get("/api/models").json())

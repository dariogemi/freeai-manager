"""Tests for routing engine failover, passive health updates, and Anthropic translation."""

from __future__ import annotations

import httpx
import pytest

from app.router_engine import (
    anthropic_request_to_openai,
    anthropic_to_openai_response,
    openai_response_to_anthropic,
    openai_to_anthropic_request,
)


def test_anthropic_translations() -> None:
    oai = {
        "model": "auto",
        "messages": [
            {"role": "system", "content": "Be brief"},
            {"role": "user", "content": "Turn on kitchen light"},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "turn_on",
                    "description": "Turn on a light",
                    "parameters": {"type": "object", "properties": {"entity": {"type": "string"}}},
                },
            }
        ],
    }
    anth_req = openai_to_anthropic_request(oai, "claude-3-5-haiku-latest")
    assert anth_req["system"] == "Be brief"
    assert anth_req["tools"][0]["name"] == "turn_on"

    anth_resp = {
        "id": "msg_1",
        "content": [{"type": "text", "text": "Done!"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    oai_resp = anthropic_to_openai_response(anth_resp, "claude-3-5-haiku-latest")
    assert oai_resp["choices"][0]["message"]["content"] == "Done!"
    assert oai_resp["usage"]["total_tokens"] == 15

    round_anth_req = anthropic_request_to_openai({"model": "auto", "system": "Hi", "messages": [{"role": "user", "content": "Ping"}]})
    assert round_anth_req["messages"][0]["role"] == "system"
    round_anth_resp = openai_response_to_anthropic(oai_resp)
    assert round_anth_resp["content"][0]["text"] == "Done!"


@pytest.mark.asyncio
async def test_failover_on_429_and_passive_health(client, monkeypatch) -> None:
    # Add two keys on different providers
    r1 = client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_fail_key_1111111111", "label": "k1"})
    r2 = client.post("/api/keys", json={"provider_id": "cerebras", "key": "csk-good_key_2222222222", "label": "k2"})
    assert r1.status_code == 201 and r2.status_code == 201

    calls: list[str] = []

    async def fake_post(self, url, headers=None, json=None):
        calls.append(str(url))
        if "groq.com" in str(url):
            return httpx.Response(429, text="rate limit exceeded", request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "model": json["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello from failover!"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "auto:assist_fast", "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert resp.status_code == 200
    assert resp.json()["choices"][0]["message"]["content"] == "Hello from failover!"
    assert resp.headers.get("X-FreeAI-Provider") == "cerebras"
    assert int(resp.headers.get("X-FreeAI-Attempts", "0")) >= 2

    keys = {k["label"]: k for k in client.get("/api/keys").json()}
    assert keys["k1"]["status"] == "cooldown"
    assert keys["k2"]["status"] == "healthy"
    assert keys["k2"]["requests_ok"] == 1

    # Anthropic compatibility endpoint works too
    anth = client.post(
        "/v1/messages",
        json={"model": "auto", "max_tokens": 64, "messages": [{"role": "user", "content": "Ping"}]},
    )
    assert anth.status_code == 200
    assert anth.json()["type"] == "message"
    assert anth.json()["content"][0]["text"] == "Hello from failover!"


@pytest.mark.asyncio
async def test_failover_on_402_and_no_probe_resurrection(client, monkeypatch) -> None:
    r_hf = client.post("/api/keys", json={"provider_id": "huggingface", "key": "hf_exhausted_11111111", "label": "hf-key"})
    r_gr = client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_working_22222222", "label": "groq-key"})
    assert r_hf.status_code == 201 and r_gr.status_code == 201

    hf_id = r_hf.json()["id"]
    # Simulate HuggingFace appearing healthy with artificially low probe latency
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy', latency_ema_ms = 50.0 WHERE id = ?", (hf_id,))

    async def fake_post(self, url, headers=None, json=None):
        if "huggingface.co" in str(url):
            return httpx.Response(402, text="You have exceeded your monthly included credits", request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-ok",
                "object": "chat.completion",
                "model": json["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Recovered via Groq!"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "auto", "messages": [{"role": "user", "content": "Test"}]},
    )
    assert resp.status_code == 200
    assert resp.json()["choices"][0]["message"]["content"] == "Recovered via Groq!"
    assert resp.headers.get("X-FreeAI-Provider") == "groq"

    hf_row = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (hf_id,))
    assert hf_row["status"] == "cooldown"
    assert "402" in hf_row["last_error"]
    assert hf_row["cooldown_until"] > hf_row["last_checked_at"] + 3600

    # Even if /models probe returns 200, it must NOT resurrect a 402 key
    health = client.app.state.health
    assert hf_id not in health.get_due_recovery_ids(now=hf_row["cooldown_until"] + 10)
    health.record_success(hf_id, 90.0, update_latency=False)
    hf_after = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (hf_id,))
    assert hf_after["status"] == "cooldown"
    assert hf_after["latency_ema_ms"] == 50.0


@pytest.mark.asyncio
async def test_provider_diversification_and_404_skip(client, monkeypatch) -> None:
    client.post("/api/keys", json={"provider_id": "huggingface", "key": "hf_key_aaaaaa111111", "label": "hf"})
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_key_bbbbbb222222", "label": "gr"})
    db = client.app.state.db
    # Add 8 extra models to huggingface so without diversification it would exhaust attempts
    for i in range(8):
        db.execute(
            """
            INSERT INTO models (provider_id, model_id, display_name, supports_vision, supports_tools, supports_json, context_window, is_free, enabled, source, updated_at)
            VALUES ('huggingface', ?, ?, 0, 1, 1, 32768, 1, 1, 'live', 0)
            """,
            (f"org/extra-model-{i}", f"Extra {i}"),
        )
    # Force huggingface to appear first via lowest latency (well ahead of groq's latency bucket)
    db.execute("UPDATE api_keys SET status = 'healthy', latency_ema_ms = 10.0 WHERE provider_id = 'huggingface'")
    db.execute("UPDATE api_keys SET status = 'healthy', latency_ema_ms = 2500.0 WHERE provider_id = 'groq'")

    visited: list[str] = []

    async def fake_post(self, url, headers=None, json=None):
        visited.append(str(url))
        if "huggingface.co" in str(url):
            return httpx.Response(404, text="model not found", request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-div",
                "object": "chat.completion",
                "model": json["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Diversified!"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 3, "total_tokens": 6},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "auto:assist_fast", "messages": [{"role": "user", "content": "Hello"}]},
    )
    assert resp.status_code == 200
    assert resp.headers.get("X-FreeAI-Provider") == "groq"
    # Second attempt MUST have switched to Groq immediately instead of burning through all HF models
    assert len(visited) == 2
    assert "huggingface.co" in visited[0]
    assert "groq.com" in visited[1]
    # 404 is model-specific so HF key must remain healthy
    hf_row = db.fetch_one("SELECT status FROM api_keys WHERE provider_id = 'huggingface'")
    assert hf_row["status"] == "healthy"


@pytest.mark.asyncio
async def test_free_priority_and_openrouter_free_only_discovery(client, monkeypatch) -> None:
    # Seed a paid OpenAI key with ultra-low latency and a free Groq key with slower latency
    client.post("/api/keys", json={"provider_id": "openai", "key": "sk-proj-paidkey11111111", "label": "paid"})
    client.post("/api/keys", json={"provider_id": "groq", "key": "gsk_freekey2222222222", "label": "free"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy', latency_ema_ms = 20.0 WHERE provider_id = 'openai'")
    db.execute("UPDATE api_keys SET status = 'healthy', latency_ema_ms = 400.0 WHERE provider_id = 'groq'")

    engine = client.app.state.router_engine
    for target in ("auto", "auto:assist_fast", "auto:agent_smart"):
        cands = engine.get_candidates(target)
        assert cands, f"No candidates for {target}"
        assert cands[0].is_free is True
        assert cands[0].provider_id == "groq"

    # OpenRouter discovery must auto-enable ONLY zero-cost models
    r_or = client.post("/api/keys", json={"provider_id": "openrouter", "key": "sk-or-testkey33333333", "label": "or"})
    or_key = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (r_or.json()["id"],))

    async def fake_get(self, url, headers=None):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "vendor/free-model:free", "name": "Free One", "pricing": {"prompt": "0", "completion": "0"}},
                    {"id": "vendor/paid-model", "name": "Paid One", "pricing": {"prompt": "0.00001", "completion": "0.00002"}},
                ]
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    res = await client.app.state.catalog.discover_models_for_key(or_key)
    assert res["ok"] is True

    free_row = db.fetch_one("SELECT enabled, is_free FROM models WHERE provider_id = 'openrouter' AND model_id = 'vendor/free-model:free'")
    paid_row = db.fetch_one("SELECT enabled, is_free FROM models WHERE provider_id = 'openrouter' AND model_id = 'vendor/paid-model'")
    assert free_row["is_free"] == 1 and free_row["enabled"] == 1
    assert paid_row["is_free"] == 0 and paid_row["enabled"] == 0


@pytest.mark.asyncio
async def test_abliteration_uncensored_pool_and_reasoning_retry(client, monkeypatch) -> None:
    # Prefix detection must map ak_ keys to native 'abliteration'
    assert client.app.state.catalog.detect_provider_from_key_prefix("ak_testkey1234567890") == "abliteration"

    client.post("/api/keys", json={"provider_id": "agnes", "key": "sk-agnes-free1111111111", "label": "ag"})
    client.post("/api/keys", json={"provider_id": "abliteration", "key": "ak_paid2222222222222222", "label": "ab"})
    db = client.app.state.db
    db.execute("UPDATE api_keys SET status = 'healthy'")

    engine = client.app.state.router_engine
    # Free 'auto' pool must still prefer free Agnes over paid Abliteration
    auto_cands = engine.get_candidates("auto")
    assert auto_cands[0].provider_id == "agnes"
    # Dedicated 'auto:uncensored' pool must prioritize Abliteration
    unc_cands = engine.get_candidates("auto:uncensored")
    assert unc_cands[0].provider_id == "abliteration"
    assert unc_cands[0].model_id == "abliterated-model-large-flash-v2"

    # Reasoning-model guard: if max_tokens is small and content is null while reasoning is set, retry with larger max_tokens
    seen_max: list[int] = []

    async def fake_post(self, url, headers=None, json=None):
        seen_max.append(int((json or {}).get("max_tokens") or 0))
        if len(seen_max) == 1:
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-r1",
                    "object": "chat.completion",
                    "model": json["model"],
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": None, "reasoning": "thinking..."}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 16, "total_tokens": 26},
                },
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-r2",
                "object": "chat.completion",
                "model": json["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK final"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 40, "total_tokens": 50},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    res = client.post(
        "/v1/chat/completions",
        json={"model": "auto:uncensored", "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 16},
    )
    assert res.status_code == 200
    assert res.headers.get("X-FreeAI-Provider") == "abliteration"
    assert res.json()["choices"][0]["message"]["content"] == "OK final"
    assert len(seen_max) == 2 and seen_max[0] == 16 and seen_max[1] >= 1536

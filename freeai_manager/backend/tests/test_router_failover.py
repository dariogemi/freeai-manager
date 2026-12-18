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

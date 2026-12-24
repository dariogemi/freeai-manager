"""Tests for v0.4.0 (Phase 2): camera vision, timeline, alerts, Frigate polling, and WhatsApp Bridge Studio."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.router_engine import RouteResult
from app.vision_service import is_within_schedule, resize_snapshot_jpeg


def _make_test_image_bytes(width: int = 1600, height: int = 900, fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", (width, height), color=(30, 120, 200))
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_fake_route_result(content: str, provider_id: str = "google", model_id: str = "gemini-2.5-flash") -> RouteResult:
    return RouteResult(
        payload={
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 30},
        },
        provider_id=provider_id,
        model_id=model_id,
        key_id=1,
        key_label="vision-key",
        latency_ms=215.4,
        attempts=1,
        category="vision",
    )


def test_resize_snapshot_jpeg_downscales_large_image() -> None:
    raw = _make_test_image_bytes(width=1920, height=1080, fmt="PNG")
    out = resize_snapshot_jpeg(raw, max_width=1024, quality=80)
    with Image.open(BytesIO(out)) as img:
        assert img.format == "JPEG"
        assert img.width == 1024
        assert img.height == 576


def test_is_within_schedule_daytime_and_overnight() -> None:
    assert is_within_schedule("", "", datetime(2026, 12, 22, 14, 0)) is True
    assert is_within_schedule("08:00", "18:00", datetime(2026, 12, 22, 12, 30)) is True
    assert is_within_schedule("08:00", "18:00", datetime(2026, 12, 22, 20, 0)) is False
    # Overnight wrap-around window
    assert is_within_schedule("22:00", "07:00", datetime(2026, 12, 22, 23, 15)) is True
    assert is_within_schedule("22:00", "07:00", datetime(2026, 12, 22, 5, 45)) is True
    assert is_within_schedule("22:00", "07:00", datetime(2026, 12, 22, 13, 0)) is False


def test_camera_rule_crud_analyze_snapshot_and_whatsapp_alert(client, monkeypatch) -> None:
    # Configure encrypted WhatsApp key without leaking plaintext
    upd = client.patch(
        "/api/settings",
        json={
            "whatsapp_bridge_url": "http://bridge.local:8765",
            "whatsapp_api_key": "wa_secret_token_123",
            "whatsapp_account_id": "home",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["whatsapp_api_key_set"] is True
    assert "wa_secret_token_123" not in json.dumps(upd.json())

    # Create WhatsApp alert channel targeting a group JID
    ch_res = client.post(
        "/api/alerts/channels",
        json={
            "name": "Familia WA",
            "channel_type": "whatsapp",
            "config": {"target_type": "group_id", "destination": "120363000111@g.us"},
            "enabled": True,
        },
    )
    assert ch_res.status_code == 201
    ch_id = ch_res.json()["id"]

    # Create camera rule
    rule_res = client.post(
        "/api/vision/rules",
        json={
            "name": "Entrada Nocturna",
            "source_type": "frigate",
            "frigate_camera": "entrada",
            "frigate_label": "person",
            "prompt": "Report any person near the front door",
            "min_severity": "medium",
            "cooldown_sec": 120,
            "alert_channel_ids": [ch_id],
        },
    )
    assert rule_res.status_code == 201
    rule_id = rule_res.json()["id"]
    assert len(client.get("/api/vision/rules").json()) == 1

    # Mock vision LLM returning high severity alert
    async def fake_chat(req):
        return _make_fake_route_result(
            json.dumps(
                {
                    "title": "Person at front door",
                    "summary": "A person holding a package is standing at the entrance.",
                    "severity": "high",
                    "should_alert": True,
                    "objects": ["person", "package"],
                }
            )
        )

    sent_wa_calls: list[dict] = []

    async def fake_post(self, url, headers=None, json=None):
        sent_wa_calls.append({"url": str(url), "headers": dict(headers or {}), "json": json})
        return httpx.Response(200, json={"ok": True, "id": "msg_1"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(client.app.state.router_engine, "chat_completion", fake_chat)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    raw_b64 = base64.b64encode(_make_test_image_bytes(1400, 800, "PNG")).decode("ascii")
    ana = client.post(
        "/api/vision/analyze",
        json={
            "source_type": "upload",
            "camera_ref": "entrada",
            "image_data_url": f"data:image/png;base64,{raw_b64}",
            "min_severity": "medium",
            "alert_channel_ids": [ch_id],
        },
    )
    assert ana.status_code == 200
    body = ana.json()
    assert body["severity"] == "high"
    assert body["should_alert"] is True
    assert body["alert_sent"] is True
    assert body["objects"] == ["person", "package"]
    snap_name = body["snapshot_filename"]

    # Snapshot endpoint serves valid JPEG
    snap_res = client.get(f"/api/vision/snapshots/{snap_name}")
    assert snap_res.status_code == 200
    assert snap_res.headers["content-type"].startswith("image/jpeg")

    # Path traversal blocked (both via service and HTTP encoded traversal)
    with pytest.raises(ValueError):
        client.app.state.vision.resolve_snapshot_path("../../etc/passwd")
    bad_snap = client.get("/api/vision/snapshots/..%2F..%2Fconfig.yaml")
    assert bad_snap.status_code in (400, 404)

    # Verify WhatsApp Bridge Studio /api/send payload + auth headers
    assert len(sent_wa_calls) == 1
    wa_call = sent_wa_calls[0]
    assert wa_call["url"] == "http://bridge.local:8765/api/send"
    assert wa_call["json"]["group_id"] == "120363000111@g.us"
    assert wa_call["json"]["mime_type"] == "image/jpeg"
    assert wa_call["json"]["media_base64"]
    assert wa_call["headers"]["X-API-Key"] == "wa_secret_token_123"
    assert wa_call["headers"]["X-Account-ID"] == "home"

    # Timeline contains event and supports delete
    timeline = client.get("/api/vision/timeline?alerts_only=true").json()
    assert len(timeline) == 1
    assert timeline[0]["id"] == body["id"]
    assert client.delete(f"/api/vision/timeline/{body['id']}").status_code == 200
    assert client.get("/api/vision/timeline").json() == []

    # Rule delete cleanup
    assert client.delete(f"/api/vision/rules/{rule_id}").status_code == 200


def test_vision_suppresses_alert_when_should_alert_false(client, monkeypatch) -> None:
    ch_id = client.post(
        "/api/alerts/channels",
        json={"name": "WA", "channel_type": "whatsapp", "config": {"target_type": "number", "destination": "59899111222"}},
    ).json()["id"]

    async def fake_chat(req):
        return _make_fake_route_result(
            json.dumps(
                {
                    "title": "Routine shadows",
                    "summary": "Tree branches moving in the wind.",
                    "severity": "low",
                    "should_alert": False,
                    "objects": [],
                }
            )
        )

    wa_called = False

    async def fake_post(self, url, headers=None, json=None):
        nonlocal wa_called
        wa_called = True
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    monkeypatch.setattr(client.app.state.router_engine, "chat_completion", fake_chat)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    raw_b64 = base64.b64encode(_make_test_image_bytes(640, 480, "JPEG")).decode("ascii")
    ana = client.post(
        "/api/vision/analyze",
        json={
            "source_type": "upload",
            "camera_ref": "jardin",
            "image_data_url": f"data:image/jpeg;base64,{raw_b64}",
            "min_severity": "medium",
            "alert_channel_ids": [ch_id],
        },
    )
    assert ana.status_code == 200
    assert ana.json()["should_alert"] is False
    assert ana.json()["alert_sent"] is False
    assert wa_called is False


def test_whatsapp_inbound_bot_allowlist_and_prefix(client, monkeypatch) -> None:
    # Safe-by-default: empty allowlist rejects everyone even when enabled
    client.patch(
        "/api/settings",
        json={
            "whatsapp_bridge_url": "http://bridge.local:8765",
            "whatsapp_bot_enabled": True,
            "whatsapp_bot_allowed_senders": [],
            "whatsapp_bot_prefix": "!ai",
        },
    )
    res_empty = client.post(
        "/api/whatsapp/inbound",
        json={"sender": "59899123456@s.whatsapp.net", "chat_jid": "59899123456@s.whatsapp.net", "message": "!ai hola"},
    )
    assert res_empty.status_code == 200
    assert res_empty.json()["handled"] is False
    assert res_empty.json()["reason"] == "sender_not_allowed"

    # Configure allowlist
    client.patch("/api/settings", json={"whatsapp_bot_allowed_senders": ["59899123456"]})

    # Unlisted sender rejected
    res_blocked = client.post(
        "/api/whatsapp/inbound",
        json={"sender": "59899000000@s.whatsapp.net", "chat_jid": "59899000000@s.whatsapp.net", "message": "!ai hola"},
    )
    assert res_blocked.json()["handled"] is False
    assert res_blocked.json()["reason"] == "sender_not_allowed"

    # Missing prefix skipped
    res_noprefix = client.post(
        "/api/whatsapp/inbound",
        json={"sender": "59899123456@s.whatsapp.net", "chat_jid": "59899123456@s.whatsapp.net", "message": "hola sin prefijo"},
    )
    assert res_noprefix.json()["handled"] is False
    assert res_noprefix.json()["reason"] == "missing_prefix"

    captured_router_req = {}
    sent_replies = []

    async def fake_chat(req):
        captured_router_req.update(req)
        return _make_fake_route_result("La temperatura del living es 22°C.")

    async def fake_post(self, url, headers=None, json=None):
        sent_replies.append({"url": str(url), "json": json})
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    monkeypatch.setattr(client.app.state.router_engine, "chat_completion", fake_chat)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    # Allowed sender with !ai prefix routes to assistant and replies via /api/ha-send
    res_ok = client.post(
        "/api/whatsapp/inbound",
        json={"sender": "59899123456@s.whatsapp.net", "chat_jid": "59899123456@s.whatsapp.net", "message": "!ai como esta el living?"},
    )
    assert res_ok.status_code == 200
    body = res_ok.json()
    assert body["handled"] is True
    assert body["sent"] is True
    assert body["model_target"] == "assistant:home_assistant"
    assert captured_router_req["model"] == "assistant:home_assistant"
    assert len(sent_replies) == 1
    assert sent_replies[0]["url"] == "http://bridge.local:8765/api/ha-send"
    assert sent_replies[0]["json"]["recipient"] == "59899123456"
    assert "22°C" in sent_replies[0]["json"]["message"]


@pytest.mark.asyncio
async def test_poll_frigate_once_matches_and_deduplicates(client, monkeypatch) -> None:
    client.patch("/api/settings", json={"frigate_url": "http://frigate.local:5000"})
    client.post(
        "/api/vision/rules",
        json={
            "name": "Patio Person",
            "source_type": "frigate",
            "frigate_camera": "patio",
            "frigate_label": "person",
            "frigate_zone": "deck",
            "cooldown_sec": 60,
        },
    )

    jpeg_bytes = _make_test_image_bytes(640, 360, "JPEG")
    events_payload = [
        {
            "id": "evt-001",
            "camera": "patio",
            "label": "person",
            "zones": ["deck"],
            "start_time": 1700000100.0,
        },
        {
            "id": "evt-002",
            "camera": "patio",
            "label": "cat",
            "zones": ["deck"],
            "start_time": 1700000101.0,
        },
    ]

    async def fake_get(self, url, params=None, headers=None):
        u = str(url)
        if u.endswith("/api/events"):
            return httpx.Response(200, json=events_payload, request=httpx.Request("GET", url))
        if u.endswith("/api/events/evt-001/snapshot.jpg"):
            return httpx.Response(200, content=jpeg_bytes, request=httpx.Request("GET", url))
        return httpx.Response(404, request=httpx.Request("GET", url))

    async def fake_chat(req):
        return _make_fake_route_result(
            json.dumps(
                {
                    "title": "Person on deck",
                    "summary": "Someone walked across the deck.",
                    "severity": "medium",
                    "should_alert": True,
                    "objects": ["person"],
                }
            )
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(client.app.state.router_engine, "chat_completion", fake_chat)

    vision = client.app.state.vision
    vision._last_poll_after = 0.0

    first_count = await vision.poll_frigate_once()
    second_count = await vision.poll_frigate_once()
    assert first_count == 1
    assert second_count == 0
    timeline = client.get("/api/vision/timeline").json()
    assert len(timeline) == 1
    assert timeline[0]["frigate_event_id"] == "evt-001"


def test_whatsapp_list_targets_parses_chat_jid_and_webhook_envelope(client, monkeypatch) -> None:
    client.patch(
        "/api/settings",
        json={
            "whatsapp_bridge_url": "http://bridge.local:8765",
            "whatsapp_bot_enabled": True,
            "whatsapp_bot_allowed_senders": ["59899123456"],
            "whatsapp_bot_prefix": "!ai",
        },
    )

    jpeg_bytes = _make_test_image_bytes(640, 360, "JPEG")
    get_calls: list[str] = []
    post_calls: list[dict] = []
    captured_router_req: dict = {}

    async def fake_get(self, url, params=None, headers=None):
        u = str(url)
        get_calls.append(u)
        if u.endswith("/api/groups"):
            return httpx.Response(
                200,
                json={"groups": [{"jid": "1203630001@g.us", "name": "Hogar"}]},
                request=httpx.Request("GET", url),
            )
        if u.endswith("/api/chats"):
            return httpx.Response(
                200,
                json={"chats": [{"chat_jid": "59899123456@s.whatsapp.net", "name": "Alice", "archived": False}]},
                request=httpx.Request("GET", url),
            )
        if u.endswith("/api/media/MSG_IMG_1"):
            return httpx.Response(
                200,
                content=jpeg_bytes,
                headers={"Content-Type": "image/jpeg"},
                request=httpx.Request("GET", url),
            )
        return httpx.Response(404, request=httpx.Request("GET", url))

    async def fake_post(self, url, headers=None, json=None):
        post_calls.append({"url": str(url), "json": json})
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    async def fake_chat(req):
        captured_router_req.update(req)
        return _make_fake_route_result("Veo un patio tranquilo.")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(client.app.state.router_engine, "chat_completion", fake_chat)

    # 1. GET /api/whatsapp/targets parses StoredChat.chat_jid properly
    t_res = client.get("/api/whatsapp/targets")
    assert t_res.status_code == 200
    t_body = t_res.json()
    assert any(g["id"] == "1203630001@g.us" and g["name"] == "Hogar" for g in t_body["groups"])
    assert any(c["id"] == "59899123456" and c["name"] == "Alice" and c["archived"] is False for c in t_body["chats"])

    # 2. Native ha-whatsapp-bridge-app webhook envelope with image attachment
    in_res = client.post(
        "/api/whatsapp/inbound",
        json={
            "v": 1,
            "type": "message_received",
            "account_id": "default",
            "data": {
                "message_id": "MSG_IMG_1",
                "chat_jid": "59899123456@s.whatsapp.net",
                "sender": "59899123456",
                "body": "!ai que ves?",
                "from_me": False,
                "has_media": True,
                "media_mimetype": "image/jpeg",
            },
        },
    )
    assert in_res.status_code == 200
    in_body = in_res.json()
    assert in_body["handled"] is True
    assert in_body["model_target"] == "auto:vision"
    assert any(u.endswith("/api/media/MSG_IMG_1") for u in get_calls)
    assert captured_router_req["model"] == "auto:vision"
    assert len(post_calls) == 1
    assert post_calls[0]["url"] == "http://bridge.local:8765/api/ha-send"

    # 3. Non-message envelope events are ignored cleanly
    ign_res = client.post(
        "/api/whatsapp/inbound",
        json={"v": 1, "type": "reaction", "data": {"sender": "59899123456", "emoji": "👍"}},
    )
    assert ign_res.status_code == 200
    assert ign_res.json()["handled"] is False
    assert ign_res.json()["reason"].startswith("ignored_event:")


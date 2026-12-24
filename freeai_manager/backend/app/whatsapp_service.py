"""Native connector for WhatsApp Bridge Studio (dariogemi/ha-whatsapp-bridge-app)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from io import BytesIO
from typing import Any

import httpx

from .crypto import KeyVault
from .db import Database
from .router_engine import RouterEngine, RoutingError

logger = logging.getLogger(__name__)

_BRIDGE_CANDIDATE_URLS = (
    "http://53921abc-whatsapp-bridge:8765",
    "http://local-whatsapp-bridge:8765",
    "http://127.0.0.1:8765",
)


def _resize_inbound_image(raw_bytes: bytes, max_width: int = 1024) -> str:
    try:
        from PIL import Image

        with Image.open(BytesIO(raw_bytes)) as img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            if img.width > max_width:
                ratio = max_width / float(img.width)
                img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=82, optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
    except Exception:
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def _normalize_digits(raw: str) -> str:
    return "".join(ch for ch in (raw or "") if ch.isdigit())


class WhatsAppBridgeService:
    """Outbound camera alerts + allowlisted inbound multimodal AI bot via WhatsApp Bridge Studio."""

    def __init__(self, db: Database, vault: KeyVault, router_engine: RouterEngine) -> None:
        self.db = db
        self.vault = vault
        self.router_engine = router_engine
        self._ws_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def _get_config(
        self,
        url_override: str = "",
        api_key_override: str = "",
        account_override: str = "",
    ) -> tuple[str, str, str]:
        base = (url_override or str(self.db.get_setting("whatsapp_bridge_url", _BRIDGE_CANDIDATE_URLS[0]))).strip().rstrip("/")
        account = (account_override or str(self.db.get_setting("whatsapp_account_id", "default"))).strip() or "default"
        if api_key_override:
            api_key = api_key_override.strip()
        else:
            enc = str(self.db.get_setting("whatsapp_api_key_enc", "") or "").strip()
            try:
                api_key = self.vault.decrypt(enc) if enc else ""
            except Exception:
                api_key = ""
        return base, api_key, account

    def _headers(self, api_key: str, account_id: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Account-ID": account_id,
        }
        if api_key:
            headers["X-API-Key"] = api_key
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    async def test_connection(
        self,
        *,
        url_override: str = "",
        api_key_override: str = "",
        account_override: str = "",
    ) -> dict[str, Any]:
        base, api_key, account = self._get_config(url_override, api_key_override, account_override)
        headers = self._headers(api_key, account)
        candidates = [base] if base else list(_BRIDGE_CANDIDATE_URLS)
        last_err = ""
        async with httpx.AsyncClient(timeout=8.0) as client:
            for candidate in candidates:
                try:
                    h_resp = await client.get(f"{candidate}/health", headers=headers)
                    if h_resp.status_code >= 400:
                        last_err = f"HTTP {h_resp.status_code} at {candidate}/health"
                        continue
                    s_resp = await client.get(f"{candidate}/api/status", headers=headers)
                    status_data = s_resp.json() if s_resp.status_code == 200 else {}
                    return {
                        "ok": s_resp.status_code < 400,
                        "bridge_url": candidate,
                        "account_id": account,
                        "status_code": s_resp.status_code,
                        "connected": bool(status_data.get("connected", status_data.get("ok", True))),
                        "status": status_data,
                    }
                except Exception as exc:
                    last_err = str(exc)
        return {"ok": False, "bridge_url": base, "account_id": account, "error": last_err or "Bridge unreachable"}

    async def list_targets(self) -> dict[str, Any]:
        base, api_key, account = self._get_config()
        headers = self._headers(api_key, account)
        groups: list[dict[str, str]] = []
        chats: list[dict[str, str]] = []
        warnings: list[str] = []

        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                g_resp = await client.get(f"{base}/api/groups", headers=headers)
                if g_resp.status_code == 200:
                    data = g_resp.json()
                    raw_groups = data.get("groups", data) if isinstance(data, dict) else data
                    if isinstance(raw_groups, list):
                        for g in raw_groups:
                            if not isinstance(g, dict):
                                continue
                            jid = str(g.get("jid") or g.get("id") or "").strip()
                            name = str(g.get("name") or g.get("subject") or jid).strip()
                            if jid:
                                groups.append({"id": jid, "name": name, "type": "group_id"})
                else:
                    warnings.append(f"/api/groups HTTP {g_resp.status_code}")
            except Exception as exc:
                warnings.append(f"Groups fetch failed: {exc}")

            try:
                c_resp = await client.get(f"{base}/api/chats", params={"limit": "100"}, headers=headers)
                if c_resp.status_code == 200:
                    data = c_resp.json()
                    raw_chats = data.get("chats", data) if isinstance(data, dict) else data
                    if isinstance(raw_chats, list):
                        for c in raw_chats:
                            if not isinstance(c, dict):
                                continue
                            jid = str(c.get("chat_jid") or c.get("jid") or c.get("id") or "").strip()
                            name = str(c.get("name") or c.get("push_name") or jid).strip()
                            if jid:
                                target_type = "group_id" if jid.endswith("@g.us") else "number"
                                dest = jid if jid.endswith("@g.us") else jid.split("@")[0].split(":")[0]
                                chats.append({"id": dest, "name": name, "type": target_type, "archived": bool(c.get("archived", False))})
                else:
                    warnings.append(f"/api/chats HTTP {c_resp.status_code}")
            except Exception as exc:
                warnings.append(f"Chats fetch failed: {exc}")

        return {"groups": groups, "chats": chats, "warnings": warnings}

    async def send_alert(
        self,
        *,
        target_type: str,
        destination: str,
        title: str,
        message: str,
        image_bytes: bytes | None = None,
        filename: str = "snapshot.jpg",
    ) -> dict[str, Any]:
        base, api_key, account = self._get_config()
        headers = self._headers(api_key, account)
        caption = f"*{title.strip()}*\n{message}" if title and title.strip() else message
        dest = (destination or "").strip()
        if not dest:
            return {"ok": False, "error": "Missing WhatsApp destination"}

        payload: dict[str, Any] = {"message": caption}
        if target_type == "group_id" or dest.endswith("@g.us"):
            payload["group_id"] = dest
        elif target_type == "group":
            payload["group"] = dest
        else:
            payload["recipient"] = dest

        endpoint = "/api/ha-send"
        if image_bytes:
            endpoint = "/api/send"
            payload["media_base64"] = base64.b64encode(image_bytes).decode("ascii")
            payload["mime_type"] = "image/jpeg"
            payload["filename"] = filename

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{base}{endpoint}", headers=headers, json=payload)
        if resp.status_code >= 400:
            return {"ok": False, "status_code": resp.status_code, "error": resp.text[:250]}
        try:
            body = resp.json()
        except Exception:
            body = {}
        return {"ok": True, "endpoint": endpoint, "response": body}

    def is_sender_allowed(self, sender: str, chat_jid: str) -> bool:
        allowed = self.db.get_setting("whatsapp_bot_allowed_senders", []) or []
        if not isinstance(allowed, list) or not allowed:
            # Safe-by-default: reject all inbound messages until user adds at least one allowed sender/group
            return False
        sender_norm = _normalize_digits(sender.split("@")[0].split(":")[0])
        chat_low = (chat_jid or "").strip().lower()
        for entry in allowed:
            e = str(entry).strip()
            if not e:
                continue
            if e.lower() == chat_low:
                return True
            e_digits = _normalize_digits(e)
            if e_digits and sender_norm and (sender_norm == e_digits or sender_norm.endswith(e_digits) or e_digits.endswith(sender_norm)):
                return True
        return False

    async def handle_inbound_event(
        self,
        event: dict[str, Any],
        *,
        dry_run: bool = False,
        force_enable: bool = False,
    ) -> dict[str, Any]:
        """Process an inbound WhatsApp message with strict allowlist, prefix check, and vision support."""
        enabled = bool(self.db.get_setting("whatsapp_bot_enabled", False)) or force_enable
        if not enabled:
            return {"handled": False, "reason": "bot_disabled"}
        outer_type = str(event.get("type") or event.get("event") or "").strip().lower()
        if isinstance(event.get("data"), dict):
            if outer_type and outer_type not in ("message", "message_received", "inbound"):
                return {"handled": False, "reason": f"ignored_event:{outer_type}"}
            payload = event["data"]
        else:
            payload = event

        if payload.get("from_me") or payload.get("fromMe"):
            return {"handled": False, "reason": "self_message"}

        sender = str(payload.get("sender") or payload.get("from") or "").strip()
        chat_jid = str(payload.get("chat_jid") or payload.get("chat") or payload.get("from") or sender).strip()
        text = str(payload.get("message") or payload.get("text") or payload.get("body") or "").strip()
        media_mime = str(payload.get("media_mimetype") or payload.get("mime_type") or "").strip().lower()
        media_id = str(payload.get("media_id") or "").strip()
        if (
            not media_id
            and payload.get("has_media")
            and payload.get("message_id")
            and (not media_mime or media_mime.startswith("image/"))
        ):
            media_id = str(payload.get("message_id")).strip()
        media_b64 = str(payload.get("media_base64") or "").strip()

        if not self.is_sender_allowed(sender, chat_jid):
            return {"handled": False, "reason": "sender_not_allowed", "sender": sender, "chat_jid": chat_jid}

        prefix = str(self.db.get_setting("whatsapp_bot_prefix", "!ai") or "").strip()
        if prefix:
            if not text.lower().startswith(prefix.lower()):
                return {"handled": False, "reason": "missing_prefix"}
            text = text[len(prefix) :].strip()

        if not text and not media_id and not media_b64:
            return {"handled": False, "reason": "empty_message"}

        image_data_url = ""
        if media_b64:
            if media_b64.startswith("data:"):
                image_data_url = media_b64
            else:
                image_data_url = _resize_inbound_image(base64.b64decode(media_b64))
        elif media_id and not dry_run:
            base, api_key, account = self._get_config()
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(f"{base}/api/media/{media_id}", headers=self._headers(api_key, account))
                    if resp.status_code == 200 and len(resp.content) <= 5 * 1024 * 1024:
                        image_data_url = _resize_inbound_image(resp.content)
            except Exception as exc:
                logger.warning("Failed downloading WhatsApp media %s: %s", media_id, exc)

        asst_slug = str(self.db.get_setting("whatsapp_bot_assistant_slug", "home_assistant") or "home_assistant")
        prompt_text = text or "Describe this image concisely."
        user_content: str | list[dict[str, Any]]
        if image_data_url:
            user_content = [
                {"type": "text", "text": prompt_text},
                {"type": "image_url", "image_url": {"url": image_data_url}},
            ]
            model_target = "auto:vision"
        else:
            user_content = prompt_text
            model_target = f"assistant:{asst_slug}"

        try:
            res = await self.router_engine.chat_completion(
                {
                    "model": model_target,
                    "messages": [{"role": "user", "content": user_content}],
                    "max_tokens": 512,
                }
            )
            choice = (res.payload.get("choices") or [{}])[0]
            reply = str((choice.get("message") or {}).get("content") or "").strip() or "No response."
        except RoutingError as exc:
            reply = f"FreeAI Manager error: {exc}"

        sent = False
        if not dry_run:
            is_group = chat_jid.endswith("@g.us")
            dest = chat_jid if is_group else sender.split("@")[0].split(":")[0]
            send_res = await self.send_alert(
                target_type="group_id" if is_group else "number",
                destination=dest,
                title="",
                message=reply,
            )
            sent = bool(send_res.get("ok"))

        return {
            "handled": True,
            "reply": reply,
            "sent": sent,
            "target": chat_jid,
            "model_target": model_target,
        }

    async def start(self) -> None:
        self._stop_event.clear()
        self._ws_task = asyncio.create_task(self._ws_listener_loop(), name="whatsapp-ws-bot")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._ws_task:
            self._ws_task.cancel()
            await asyncio.gather(self._ws_task, return_exceptions=True)
            self._ws_task = None

    async def _ws_listener_loop(self) -> None:
        """Optional WebSocket listener connecting to WhatsApp Bridge Studio /api/ws when bot is enabled."""
        try:
            import websockets
        except ImportError:
            logger.info("websockets package not available; use POST /api/whatsapp/inbound webhook instead")
            return

        while not self._stop_event.is_set():
            try:
                if not bool(self.db.get_setting("whatsapp_bot_enabled", False)):
                    await asyncio.sleep(10.0)
                    continue
                base, api_key, account = self._get_config()
                ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
                ws_url = f"{ws_base}/api/ws?account_id={account}"
                headers = {"X-Account-ID": account}
                if api_key:
                    headers["X-API-Key"] = api_key
                    headers["Authorization"] = f"Bearer {api_key}"
                async with websockets.connect(ws_url, additional_headers=headers, ping_interval=30) as ws:
                    logger.info("Connected to WhatsApp Bridge Studio WebSocket (%s)", ws_url)
                    async for raw in ws:
                        if self._stop_event.is_set():
                            return
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(data, dict):
                            continue
                        evt_type = str(data.get("type") or data.get("event") or "").lower()
                        payload = data.get("data") if isinstance(data.get("data"), dict) else data
                        if evt_type in ("message", "message_received", "inbound", ""):
                            if payload.get("message") or payload.get("text") or payload.get("body") or payload.get("has_media"):
                                await self.handle_inbound_event(payload)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug("WhatsApp WS listener reconnecting after error: %s", exc)
                await asyncio.sleep(15.0)

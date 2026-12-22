"""Camera vision engine (Frigate + HA cameras), visual timeline, and smart alert dispatcher."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from .db import Database
from .router_engine import RouterEngine, RoutingError
from .whatsapp_service import WhatsAppBridgeService

logger = logging.getLogger(__name__)

_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}


def resize_snapshot_jpeg(raw_bytes: bytes, max_width: int = 1024, quality: int = 82) -> bytes:
    """Resize oversized camera frames down to max_width JPEG (Pi 5 friendly)."""
    with Image.open(BytesIO(raw_bytes)) as img:
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if max_width > 0 and img.width > max_width:
            ratio = max_width / float(img.width)
            new_h = max(1, int(img.height * ratio))
            img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()


def is_within_schedule(start_hhmm: str, end_hhmm: str, now_dt: datetime | None = None) -> bool:
    """Return True if now_dt falls inside [start_hhmm, end_hhmm], supporting overnight windows."""
    start_s = (start_hhmm or "").strip()
    end_s = (end_hhmm or "").strip()
    if not start_s or not end_s:
        return True
    try:
        sh, sm = [int(x) for x in start_s.split(":", 1)]
        eh, em = [int(x) for x in end_s.split(":", 1)]
    except (ValueError, TypeError):
        return True
    dt = now_dt or datetime.now()
    cur = dt.hour * 60 + dt.minute
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if start_m <= end_m:
        return start_m <= cur <= end_m
    # Overnight window (e.g. 22:00 - 07:00)
    return cur >= start_m or cur <= end_m


def _parse_vision_json(raw_text: str) -> dict[str, Any]:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            sev = str(data.get("severity") or "low").strip().lower()
            if sev not in _SEVERITY_RANK:
                sev = "medium" if data.get("should_alert") else "low"
            objs = data.get("objects")
            if not isinstance(objs, list):
                objs = []
            return {
                "title": str(data.get("title") or "Camera Event").strip()[:120],
                "summary": str(data.get("summary") or "").strip()[:600],
                "severity": sev,
                "should_alert": bool(data.get("should_alert", False)),
                "objects": [str(x)[:40] for x in objs[:12]],
            }
    except json.JSONDecodeError:
        pass
    return {
        "title": "Camera Analysis",
        "summary": (raw_text or "No description returned.").strip()[:600],
        "severity": "low",
        "should_alert": False,
        "objects": [],
    }


class VisionAlertsService:
    """Handles Frigate/HA camera discovery, snapshot resizing, AI vision timeline, and smart alerts."""

    def __init__(
        self,
        db: Database,
        router_engine: RouterEngine,
        whatsapp: WhatsAppBridgeService,
        snapshots_dir: Path,
        *,
        max_concurrent_vision: int = 2,
    ) -> None:
        self.db = db
        self.router_engine = router_engine
        self.whatsapp = whatsapp
        self.snapshots_dir = snapshots_dir.resolve()
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent_vision))
        self._poll_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._seen_event_ids: set[str] = set()
        self._last_poll_after: float = time.time()

    def _ha_headers(self) -> tuple[str, dict[str, str]]:
        ha_base = str(self.db.get_setting("ha_base_url", "http://supervisor/core") or "http://supervisor/core").strip().rstrip("/")
        token = os.getenv("SUPERVISOR_TOKEN", "").strip()
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"} if token else {}
        return ha_base, headers

    def prune_snapshots(self) -> int:
        max_files = int(self.db.get_setting("snapshot_max_files", 300) or 300)
        retention_days = int(self.db.get_setting("retention_days", 14) or 14)
        cutoff = time.time() - max(1, retention_days) * 86400
        files = sorted(
            (p for p in self.snapshots_dir.glob("*.jpg") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        deleted = 0
        for idx, p in enumerate(files):
            if idx >= max_files or p.stat().st_mtime < cutoff:
                try:
                    p.unlink()
                    deleted += 1
                except OSError:
                    pass
        return deleted

    def save_snapshot(self, jpeg_bytes: bytes) -> str:
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{int(time.time())}_{secrets.token_hex(4)}.jpg"
        (self.snapshots_dir / fname).write_bytes(jpeg_bytes)
        self.prune_snapshots()
        return fname

    def resolve_snapshot_path(self, filename: str) -> Path:
        candidate = (self.snapshots_dir / filename).resolve()
        candidate.relative_to(self.snapshots_dir)
        return candidate

    async def list_ha_cameras(self) -> list[dict[str, str]]:
        ha_base, headers = self._ha_headers()
        if not headers.get("Authorization"):
            return []
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{ha_base}/api/states", headers=headers)
                if resp.status_code != 200:
                    return []
                out: list[dict[str, str]] = []
                for s in resp.json():
                    eid = str(s.get("entity_id") or "")
                    if not eid.startswith("camera."):
                        continue
                    attrs = s.get("attributes") or {}
                    out.append(
                        {
                            "entity_id": eid,
                            "name": str(attrs.get("friendly_name") or eid),
                            "state": str(s.get("state") or "unknown"),
                        }
                    )
                return sorted(out, key=lambda x: x["name"].lower())
        except Exception as exc:
            logger.debug("Could not list HA cameras: %s", exc)
            return []

    async def test_frigate(self, url_override: str = "") -> dict[str, Any]:
        frigate_url = (url_override or str(self.db.get_setting("frigate_url", "http://ccab4aaf-frigate:5000"))).strip().rstrip("/")
        if not frigate_url:
            return {"ok": False, "error": "Missing Frigate URL"}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                v_resp = await client.get(f"{frigate_url}/api/version")
                if v_resp.status_code >= 400:
                    return {"ok": False, "frigate_url": frigate_url, "error": f"HTTP {v_resp.status_code}"}
                version = v_resp.text.strip().strip('"')
                cameras: list[str] = []
                c_resp = await client.get(f"{frigate_url}/api/config")
                if c_resp.status_code == 200:
                    cams = (c_resp.json().get("cameras") or {})
                    if isinstance(cams, dict):
                        cameras = sorted(cams.keys())
                return {"ok": True, "frigate_url": frigate_url, "version": version, "cameras": cameras}
        except Exception as exc:
            return {"ok": False, "frigate_url": frigate_url, "error": str(exc)}

    async def fetch_camera_snapshot(
        self,
        source_type: str,
        camera_ref: str,
        frigate_event_id: str = "",
    ) -> bytes:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            if source_type == "frigate":
                frigate_url = str(self.db.get_setting("frigate_url", "http://ccab4aaf-frigate:5000")).strip().rstrip("/")
                if frigate_event_id:
                    for suffix in ("snapshot.jpg", "thumbnail.jpg"):
                        resp = await client.get(f"{frigate_url}/api/events/{frigate_event_id}/{suffix}")
                        if resp.status_code == 200 and resp.content:
                            return resp.content
                resp = await client.get(f"{frigate_url}/api/{camera_ref}/latest.jpg")
                resp.raise_for_status()
                return resp.content

            ha_base, headers = self._ha_headers()
            if not headers.get("Authorization"):
                raise RuntimeError("Home Assistant Supervisor token unavailable for camera_proxy")
            resp = await client.get(f"{ha_base}/api/camera_proxy/{camera_ref}", headers=headers)
            resp.raise_for_status()
            return resp.content

    async def analyze_snapshot(
        self,
        raw_bytes: bytes,
        *,
        camera_name: str,
        source_type: str = "manual",
        prompt: str = "",
        pool_slug: str = "auto:vision",
        label: str = "",
        frigate_event_id: str = "",
        rule_id: int | None = None,
        min_severity: str = "medium",
        alert_channel_ids: list[int] | None = None,
        schedule_start: str = "",
        schedule_end: str = "",
        cooldown_sec: int = 0,
        last_triggered_at: float = 0.0,
        force_alert: bool = False,
    ) -> dict[str, Any]:
        max_w = int(self.db.get_setting("snapshot_max_width", 1024) or 1024)
        jpeg_bytes = resize_snapshot_jpeg(raw_bytes, max_width=max_w)
        snapshot_filename = self.save_snapshot(jpeg_bytes)
        data_url = f"data:image/jpeg;base64,{base64.b64encode(jpeg_bytes).decode('ascii')}"

        user_prompt = (prompt or "").strip() or (
            "Analyze this home security camera snapshot concisely. "
            "Describe people, vehicles, packages, or unusual activity. "
            "Ignore routine background motion or passing cars far away."
        )
        system_prompt = (
            "You are a home security vision analyst. Respond STRICTLY with valid JSON (no markdown fences) matching:\n"
            '{"title": "short 3-7 word title", "summary": "concise 1-2 sentence description in the prompt language", '
            '"severity": "low|medium|high", "should_alert": true or false, "objects": ["person","car",...]}'
        )

        async with self._semaphore:
            res = await self.router_engine.chat_completion(
                {
                    "model": pool_slug or "auto:vision",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": user_prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        },
                    ],
                    "max_tokens": 350,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                }
            )

        choice = (res.payload.get("choices") or [{}])[0]
        raw_reply = str((choice.get("message") or {}).get("content") or "")
        parsed = _parse_vision_json(raw_reply)

        now = time.time()
        event_id = self.db.execute(
            """
            INSERT INTO vision_events (
                rule_id, source_type, camera_name, frigate_event_id, label,
                title, summary, severity, should_alert, alert_sent,
                objects_json, snapshot_filename, provider_id, model_id, latency_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                rule_id,
                source_type,
                camera_name,
                frigate_event_id,
                label,
                parsed["title"],
                parsed["summary"],
                parsed["severity"],
                1 if parsed["should_alert"] else 0,
                json.dumps(parsed["objects"]),
                snapshot_filename,
                res.provider_id,
                res.model_id,
                round(res.latency_ms, 1),
                now,
            ),
        )

        dispatch_results: list[dict[str, Any]] = []
        alert_sent = False
        channels_to_use = alert_channel_ids or []
        if channels_to_use:
            in_schedule = force_alert or is_within_schedule(schedule_start, schedule_end)
            cooldown_ok = force_alert or (cooldown_sec <= 0) or ((now - last_triggered_at) >= cooldown_sec)
            sev_ok = force_alert or (_SEVERITY_RANK.get(parsed["severity"], 0) >= _SEVERITY_RANK.get(min_severity, 1))
            wants_alert = force_alert or (parsed["should_alert"] and sev_ok)

            if wants_alert and in_schedule and cooldown_ok:
                dispatch_results = await self.dispatch_alerts(
                    channel_ids=channels_to_use,
                    title=f"[{camera_name}] {parsed['title']}",
                    message=parsed["summary"],
                    severity=parsed["severity"],
                    image_bytes=jpeg_bytes,
                    snapshot_filename=snapshot_filename,
                )
                alert_sent = any(r.get("ok") for r in dispatch_results)
                if alert_sent:
                    self.db.execute("UPDATE vision_events SET alert_sent = 1 WHERE id = ?", (event_id,))
                    if rule_id:
                        self.db.execute("UPDATE camera_rules SET last_triggered_at = ? WHERE id = ?", (now, rule_id))

        return {
            "id": event_id,
            "camera_name": camera_name,
            "source_type": source_type,
            "title": parsed["title"],
            "summary": parsed["summary"],
            "severity": parsed["severity"],
            "should_alert": parsed["should_alert"],
            "alert_sent": alert_sent,
            "objects": parsed["objects"],
            "snapshot_filename": snapshot_filename,
            "provider_id": res.provider_id,
            "model_id": res.model_id,
            "latency_ms": round(res.latency_ms, 1),
            "dispatch_results": dispatch_results,
            "created_at": now,
        }

    async def dispatch_alerts(
        self,
        *,
        channel_ids: list[int],
        title: str,
        message: str,
        severity: str = "medium",
        image_bytes: bytes | None = None,
        snapshot_filename: str = "snapshot.jpg",
    ) -> list[dict[str, Any]]:
        if not channel_ids:
            return []
        placeholders = ",".join("?" for _ in channel_ids)
        rows = self.db.fetch_all(
            f"SELECT * FROM alert_channels WHERE enabled = 1 AND id IN ({placeholders})",
            tuple(channel_ids),
        )
        results: list[dict[str, Any]] = []
        for ch in rows:
            cfg = json.loads(ch.get("config_json") or "{}")
            ctype = str(ch["channel_type"]).lower()
            try:
                if ctype == "whatsapp":
                    res = await self.whatsapp.send_alert(
                        target_type=str(cfg.get("target_type") or "number"),
                        destination=str(cfg.get("destination") or ""),
                        title=title,
                        message=message,
                        image_bytes=image_bytes,
                        filename=snapshot_filename,
                    )
                elif ctype == "ha_notify":
                    service = str(cfg.get("service") or "persistent_notification").strip()
                    ha_base, headers = self._ha_headers()
                    if not headers.get("Authorization"):
                        res = {"ok": False, "error": "SUPERVISOR_TOKEN unavailable"}
                    else:
                        domain, svc = ("persistent_notification", "create") if service == "persistent_notification" else ("notify", service.removeprefix("notify."))
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            r = await client.post(
                                f"{ha_base}/api/services/{domain}/{svc}",
                                headers=headers,
                                json={"title": title, "message": message},
                            )
                        res = {"ok": r.status_code < 400, "status_code": r.status_code}
                elif ctype == "webhook":
                    url = str(cfg.get("url") or "").strip()
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        r = await client.post(
                            url,
                            json={"title": title, "message": message, "severity": severity, "snapshot": snapshot_filename},
                        )
                    res = {"ok": r.status_code < 400, "status_code": r.status_code}
                else:
                    res = {"ok": False, "error": f"Unknown channel_type: {ctype}"}
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            results.append({"channel_id": ch["id"], "name": ch["name"], "type": ctype, **res})
        return results

    async def poll_frigate_once(self) -> int:
        """Poll Frigate for new events matching enabled camera rules; returns count analyzed."""
        rules = self.db.fetch_all(
            "SELECT * FROM camera_rules WHERE enabled = 1 AND source_type = 'frigate'"
        )
        if not rules:
            return 0
        frigate_url = str(self.db.get_setting("frigate_url", "http://ccab4aaf-frigate:5000")).strip().rstrip("/")
        if not frigate_url:
            return 0

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{frigate_url}/api/events",
                    params={"after": str(int(self._last_poll_after)), "limit": "20"},
                )
            if resp.status_code != 200:
                return 0
            events = resp.json()
        except Exception as exc:
            logger.debug("Frigate poll error: %s", exc)
            return 0

        if not isinstance(events, list):
            return 0

        analyzed = 0
        max_ts = self._last_poll_after
        for evt in events:
            if not isinstance(evt, dict):
                continue
            eid = str(evt.get("id") or "").strip()
            if not eid or eid in self._seen_event_ids:
                continue
            start_ts = float(evt.get("start_time") or 0.0)
            if start_ts > max_ts:
                max_ts = start_ts
            cam = str(evt.get("camera") or "").strip()
            label = str(evt.get("label") or "").strip().lower()
            zones = [str(z).strip().lower() for z in (evt.get("zones") or [])]

            matching_rules = [
                r
                for r in rules
                if (not r.get("frigate_camera") or r["frigate_camera"] == cam)
                and (not r.get("frigate_label") or r["frigate_label"].lower() == label)
                and (not r.get("frigate_zone") or r["frigate_zone"].lower() in zones)
            ]
            if not matching_rules:
                self._seen_event_ids.add(eid)
                continue

            self._seen_event_ids.add(eid)
            if len(self._seen_event_ids) > 2000:
                self._seen_event_ids = set(list(self._seen_event_ids)[-1000:])

            try:
                snap = await self.fetch_camera_snapshot("frigate", cam, frigate_event_id=eid)
            except Exception as exc:
                logger.debug("Could not fetch snapshot for Frigate event %s: %s", eid, exc)
                continue

            for rule in matching_rules:
                try:
                    await self.analyze_snapshot(
                        snap,
                        camera_name=cam or rule["camera_entity"],
                        source_type="frigate",
                        prompt=str(rule.get("prompt") or ""),
                        pool_slug=str(rule.get("pool_slug") or "auto:vision"),
                        label=label,
                        frigate_event_id=eid,
                        rule_id=int(rule["id"]),
                        min_severity=str(rule.get("min_severity") or "medium"),
                        alert_channel_ids=json.loads(rule.get("alert_channel_ids_json") or "[]"),
                        schedule_start=str(rule.get("schedule_start") or ""),
                        schedule_end=str(rule.get("schedule_end") or ""),
                        cooldown_sec=int(rule.get("cooldown_sec") or 60),
                        last_triggered_at=float(rule.get("last_triggered_at") or 0.0),
                    )
                    analyzed += 1
                except RoutingError as exc:
                    logger.warning("Vision analysis skipped (no vision model available): %s", exc)
        self._last_poll_after = max_ts
        return analyzed

    async def start(self) -> None:
        self._stop_event.clear()
        self._last_poll_after = time.time() - 5.0
        self._poll_task = asyncio.create_task(self._poll_loop(), name="frigate-event-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._poll_task:
            self._poll_task.cancel()
            await asyncio.gather(self._poll_task, return_exceptions=True)
            self._poll_task = None

    async def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                interval = max(5, int(self.db.get_setting("frigate_poll_interval_sec", 15) or 15))
                if bool(self.db.get_setting("frigate_poll_enabled", False)):
                    await self.poll_frigate_once()
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Frigate poll loop error: %s", exc)
                await asyncio.sleep(15.0)

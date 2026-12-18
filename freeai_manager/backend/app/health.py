"""Pi-5 friendly hybrid health checker (passive traffic updates + throttled async probe queue)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .catalog_service import CatalogService
from .db import Database

logger = logging.getLogger(__name__)

_QUOTA_ERROR_TERMS = (
    "402",
    "payment required",
    "insufficient",
    "credit",
    "balance",
    "exceeded your monthly included credits",
    "billing",
)


def is_quota_or_payment_error(status_code: int, error_message: str) -> bool:
    if status_code == 402:
        return True
    low = (error_message or "").lower()
    return any(term in low for term in _QUOTA_ERROR_TERMS)


class HealthChecker:
    """Tracks key health passively and validates pending/recovering keys with rate limiting."""

    def __init__(self, db: Database, catalog: CatalogService, max_concurrency: int = 3) -> None:
        self.db = db
        self.catalog = catalog
        self._queue: asyncio.Queue[int] = asyncio.Queue()
        self._queued_ids: set[int] = set()
        self._last_probe_by_provider: dict[str, float] = {}
        self._provider_locks: dict[str, asyncio.Lock] = {}
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._worker_tasks: list[asyncio.Task[None]] = []
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        self._stop_event.clear()
        self._worker_tasks = [
            asyncio.create_task(self._worker_loop(), name=f"health-worker-{i}")
            for i in range(2)
        ]
        self._worker_tasks.append(
            asyncio.create_task(self._recovery_loop(), name="health-recovery")
        )

    async def stop(self) -> None:
        self._stop_event.set()
        for task in self._worker_tasks:
            task.cancel()
        if self._worker_tasks:
            await asyncio.gather(*self._worker_tasks, return_exceptions=True)
        self._worker_tasks.clear()

    def enqueue(self, key_id: int) -> None:
        if key_id in self._queued_ids:
            return
        self._queued_ids.add(key_id)
        self._queue.put_nowait(key_id)

    def enqueue_many(self, key_ids: list[int]) -> None:
        for kid in key_ids:
            self.enqueue(kid)

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    def record_success(
        self,
        key_id: int,
        latency_ms: float,
        tokens_in: int = 0,
        tokens_out: int = 0,
        *,
        update_latency: bool = True,
    ) -> None:
        now = time.time()
        row = self.db.fetch_one(
            "SELECT latency_ema_ms, status, last_error, cooldown_until FROM api_keys WHERE id = ?",
            (key_id,),
        )
        if not row:
            return

        if not update_latency:
            # A GET /models probe cannot verify restored chat credits after a 402/payment cooldown.
            last_err = str(row.get("last_error") or "")
            cooldown_until = float(row.get("cooldown_until") or 0.0)
            if cooldown_until > now and is_quota_or_payment_error(0, last_err):
                self.db.execute(
                    "UPDATE api_keys SET last_checked_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, key_id),
                )
                return
            self.db.execute(
                """
                UPDATE api_keys
                SET status = CASE WHEN enabled = 1 THEN 'healthy' ELSE 'disabled' END,
                    cooldown_until = 0,
                    error_count = 0,
                    last_error = '',
                    last_checked_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, now, key_id),
            )
            return

        prev_ema = float(row.get("latency_ema_ms") or 0.0)
        new_ema = latency_ms if prev_ema <= 0 else (0.3 * latency_ms + 0.7 * prev_ema)
        self.db.execute(
            """
            UPDATE api_keys
            SET status = CASE WHEN enabled = 1 THEN 'healthy' ELSE 'disabled' END,
                cooldown_until = 0,
                error_count = 0,
                last_error = '',
                last_ok_at = ?,
                last_checked_at = ?,
                latency_ema_ms = ?,
                requests_ok = requests_ok + 1,
                tokens_in = tokens_in + ?,
                tokens_out = tokens_out + ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now, now, round(new_ema, 2), max(0, tokens_in), max(0, tokens_out), now, key_id),
        )

    def record_failure(
        self,
        key_id: int,
        status_code: int,
        error_message: str,
        *,
        from_probe: bool = False,
    ) -> None:
        now = time.time()
        row = self.db.fetch_one("SELECT error_count, enabled FROM api_keys WHERE id = ?", (key_id,))
        if not row:
            return
        err_count = int(row.get("error_count") or 0) + 1
        enabled = bool(row.get("enabled", 1))
        short_err = (error_message or "")[:280]
        formatted_err = f"HTTP {status_code}: {short_err}" if status_code else short_err

        if not enabled:
            new_status = "disabled"
            cooldown_until = 0.0
        elif is_quota_or_payment_error(status_code, error_message):
            # 6h cooldown; /models probe will NOT auto-resurrect this key.
            new_status = "cooldown"
            cooldown_until = now + 21600.0
        elif status_code in (401, 403):
            new_status = "error"
            cooldown_until = now + 3600.0
        elif status_code == 404 and from_probe:
            # Non-standard endpoint without /models: stop spamming every 30s.
            new_status = "error" if err_count >= 2 else "cooldown"
            cooldown_until = now + 3600.0
        elif status_code == 429:
            # 60s -> 180s -> 600s cap
            delay = (60.0, 180.0, 600.0)[min(err_count - 1, 2)]
            new_status = "cooldown"
            cooldown_until = now + delay
        else:
            # 5xx / timeout: 30s -> 120s -> 300s cap
            delay = (30.0, 120.0, 300.0)[min(err_count - 1, 2)]
            new_status = "cooldown"
            cooldown_until = now + delay

        self.db.execute(
            """
            UPDATE api_keys
            SET status = ?,
                cooldown_until = ?,
                error_count = ?,
                last_error = ?,
                last_checked_at = ?,
                requests_err = requests_err + 1,
                updated_at = ?
            WHERE id = ?
            """,
            (new_status, cooldown_until, err_count, formatted_err[:300], now, now, key_id),
        )

    async def probe_key(self, key_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (key_id,))
        if not row:
            return {"ok": False, "error": "Key not found"}
        if not row.get("enabled", 1):
            return {"ok": False, "error": "Key is disabled"}

        provider_id = row["provider_id"]
        rate_sec = float(self.db.get_setting("probe_rate_per_provider_sec", 1.0))
        lock = self._provider_locks.setdefault(provider_id, asyncio.Lock())

        async with self._semaphore:
            async with lock:
                last_ts = self._last_probe_by_provider.get(provider_id, 0.0)
                wait = rate_sec - (time.monotonic() - last_ts)
                if wait > 0:
                    await asyncio.sleep(wait)
                started = time.perf_counter()
                try:
                    result = await self.catalog.discover_models_for_key(row)
                except Exception as exc:
                    result = {"ok": False, "status_code": 0, "error": str(exc)}
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                self._last_probe_by_provider[provider_id] = time.monotonic()

        if result.get("ok"):
            self.record_success(key_id, elapsed_ms, update_latency=False)
            return {
                "ok": True,
                "key_id": key_id,
                "provider_id": provider_id,
                "latency_ms": round(elapsed_ms, 1),
                "models_discovered": int(result.get("count", 0)),
            }

        status_code = int(result.get("status_code") or 0)
        self.record_failure(key_id, status_code, str(result.get("error", "Probe failed")), from_probe=True)
        return {
            "ok": False,
            "key_id": key_id,
            "provider_id": provider_id,
            "status_code": status_code,
            "error": str(result.get("error", "Probe failed")),
        }

    def get_due_recovery_ids(self, now: float | None = None, limit: int = 20) -> list[int]:
        ts = time.time() if now is None else now
        rows = self.db.fetch_all(
            """
            SELECT id FROM api_keys
            WHERE enabled = 1
              AND (
                status = 'pending'
                OR (
                  status = 'cooldown'
                  AND cooldown_until > 0
                  AND cooldown_until <= ?
                  AND lower(last_error) NOT LIKE '%402%'
                  AND lower(last_error) NOT LIKE '%payment%'
                  AND lower(last_error) NOT LIKE '%credit%'
                  AND lower(last_error) NOT LIKE '%insufficient%'
                  AND lower(last_error) NOT LIKE '%balance%'
                  AND lower(last_error) NOT LIKE '%billing%'
                )
              )
            LIMIT ?
            """,
            (ts, limit),
        )
        return [int(r["id"]) for r in rows]

    async def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                key_id = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                return
            try:
                await self.probe_key(key_id)
            except Exception as exc:
                logger.warning("Probe failed for key %s: %s", key_id, exc)
            finally:
                self._queued_ids.discard(key_id)
                self._queue.task_done()

    async def _recovery_loop(self) -> None:
        """Only probe pending or transient cooldown-expired keys; skip 402/credit keys and healthy keys."""
        while not self._stop_event.is_set():
            try:
                await asyncio.sleep(30.0)
                for key_id in self.get_due_recovery_ids():
                    self.enqueue(key_id)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Recovery loop error: %s", exc)

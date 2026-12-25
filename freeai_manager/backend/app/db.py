"""Lightweight SQLite WAL database layer optimized for Raspberry Pi 5."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    encrypted_key TEXT NOT NULL DEFAULT '',
    key_masked TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL UNIQUE,
    base_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    cooldown_until REAL NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    last_ok_at REAL NOT NULL DEFAULT 0,
    last_checked_at REAL NOT NULL DEFAULT 0,
    latency_ema_ms REAL NOT NULL DEFAULT 0,
    requests_ok INTEGER NOT NULL DEFAULT 0,
    requests_err INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_api_keys_provider_status ON api_keys(provider_id, enabled, status);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    supports_vision INTEGER NOT NULL DEFAULT 0,
    supports_tools INTEGER NOT NULL DEFAULT 0,
    supports_json INTEGER NOT NULL DEFAULT 0,
    context_window INTEGER NOT NULL DEFAULT 0,
    is_free INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'seed',
    health_status TEXT NOT NULL DEFAULT 'unknown',
    ok_count INTEGER NOT NULL DEFAULT 0,
    err_count INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms REAL NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    quarantined_until REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    UNIQUE(provider_id, model_id)
);

CREATE INDEX IF NOT EXISTS idx_models_provider_enabled ON models(provider_id, enabled);

CREATE TABLE IF NOT EXISTS pools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    strategy TEXT NOT NULL DEFAULT 'balanced',
    require_vision INTEGER NOT NULL DEFAULT 0,
    require_tools INTEGER NOT NULL DEFAULT 0,
    require_json INTEGER NOT NULL DEFAULT 0,
    free_only INTEGER NOT NULL DEFAULT 0,
    min_context_tokens INTEGER NOT NULL DEFAULT 0,
    max_latency_ms INTEGER NOT NULL DEFAULT 0,
    only_verified INTEGER NOT NULL DEFAULT 0,
    min_success_rate REAL NOT NULL DEFAULT 0,
    allowed_providers_json TEXT NOT NULL DEFAULT '[]',
    excluded_providers_json TEXT NOT NULL DEFAULT '[]',
    preferred_models_json TEXT NOT NULL DEFAULT '[]',
    strict_models INTEGER NOT NULL DEFAULT 0,
    smart_prompt_routing INTEGER NOT NULL DEFAULT 0,
    web_search_mode TEXT NOT NULL DEFAULT 'off',
    enabled INTEGER NOT NULL DEFAULT 1,
    is_system INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS assistants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    model_target TEXT NOT NULL DEFAULT 'auto:assist_fast',
    system_prompt TEXT NOT NULL DEFAULT '',
    temperature REAL NOT NULL DEFAULT 0.4,
    max_tokens INTEGER NOT NULL DEFAULT 1024,
    expose_ha_tools INTEGER NOT NULL DEFAULT 1,
    allowed_areas_json TEXT NOT NULL DEFAULT '[]',
    memory_enabled INTEGER NOT NULL DEFAULT 0,
    web_search_mode TEXT NOT NULL DEFAULT 'auto',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS request_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    requested_model TEXT NOT NULL,
    resolved_provider TEXT NOT NULL DEFAULT '',
    resolved_model TEXT NOT NULL DEFAULT '',
    key_id INTEGER,
    status_code INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    failover_attempts INTEGER NOT NULL DEFAULT 1,
    prompt_category TEXT NOT NULL DEFAULT '',
    web_search_used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS model_bandit_stats (
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    category TEXT NOT NULL,
    pulls INTEGER NOT NULL DEFAULT 0,
    reward_sum REAL NOT NULL DEFAULT 0,
    ok_count INTEGER NOT NULL DEFAULT 0,
    err_count INTEGER NOT NULL DEFAULT 0,
    latency_ema_ms REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (provider_id, model_id, category)
);

CREATE INDEX IF NOT EXISTS idx_request_logs_created_at ON request_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Phase 2 tables (camera vision rules, visual timeline & smart alert channels)
CREATE TABLE IF NOT EXISTS camera_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    camera_entity TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'frigate',
    frigate_camera TEXT NOT NULL DEFAULT '',
    frigate_label TEXT NOT NULL DEFAULT '',
    frigate_zone TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    pool_slug TEXT NOT NULL DEFAULT 'auto:vision',
    min_severity TEXT NOT NULL DEFAULT 'medium',
    cooldown_sec INTEGER NOT NULL DEFAULT 60,
    schedule_start TEXT NOT NULL DEFAULT '',
    schedule_end TEXT NOT NULL DEFAULT '',
    alert_channel_ids_json TEXT NOT NULL DEFAULT '[]',
    last_triggered_at REAL NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vision_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER,
    source_type TEXT NOT NULL DEFAULT 'manual',
    camera_name TEXT NOT NULL,
    frigate_event_id TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'low',
    should_alert INTEGER NOT NULL DEFAULT 0,
    alert_sent INTEGER NOT NULL DEFAULT 0,
    objects_json TEXT NOT NULL DEFAULT '[]',
    snapshot_filename TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT '',
    model_id TEXT NOT NULL DEFAULT '',
    latency_ms REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vision_events_created_at ON vision_events(created_at DESC);

CREATE TABLE IF NOT EXISTS alert_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    channel_type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""

DEFAULT_POOLS: list[dict[str, Any]] = [
    {
        "slug": "auto",
        "name": "Auto (Balanced)",
        "description": "Balanced default routing across all healthy free and configured providers.",
        "strategy": "balanced",
        "require_vision": 0,
        "require_tools": 0,
        "require_json": 0,
        "free_only": 0,
        "is_system": 1,
    },
    {
        "slug": "auto:assist_fast",
        "name": "Assist Fast (Voice)",
        "description": "Low-latency models with tool calling for Home Assistant Assist and voice satellites.",
        "strategy": "fastest",
        "require_vision": 0,
        "require_tools": 1,
        "require_json": 0,
        "free_only": 0,
        "is_system": 1,
    },
    {
        "slug": "auto:vision",
        "name": "Vision & Cameras",
        "description": "Multimodal vision models for snapshots, Frigate events, and image attachments.",
        "strategy": "balanced",
        "require_vision": 1,
        "require_tools": 0,
        "require_json": 0,
        "free_only": 0,
        "is_system": 1,
    },
    {
        "slug": "auto:agent_smart",
        "name": "Smart Agent",
        "description": "Largest context and strongest reasoning models with tool calling.",
        "strategy": "smartest",
        "require_vision": 0,
        "require_tools": 1,
        "require_json": 0,
        "free_only": 0,
        "is_system": 1,
    },
    {
        "slug": "auto:ai_task",
        "name": "AI Task (JSON)",
        "description": "Fast structured JSON output models for Home Assistant automations and evaluations.",
        "strategy": "fastest",
        "require_vision": 0,
        "require_tools": 0,
        "require_json": 1,
        "free_only": 0,
        "is_system": 1,
    },
    {
        "slug": "auto:uncensored",
        "name": "Uncensored / Creative",
        "description": "Prioritizes Abliteration AI unfiltered models (vision & text) with automatic fallback to free providers if unavailable.",
        "strategy": "balanced",
        "require_vision": 0,
        "require_tools": 0,
        "require_json": 0,
        "free_only": 0,
        "preferred_models": [
            "abliteration/abliterated-model-large-flash-v2",
            "abliteration/abliterated-model-large-v2",
            "abliteration/abliterated-model",
            "abliteration/abliterated-model-large-flash",
            "abliteration/arlen-1",
        ],
        "is_system": 1,
    },
]

DEFAULT_ASSISTANT = {
    "slug": "home_assistant",
    "name": "Home Assistant",
    "description": "Default smart-home voice and chat assistant synced to Home Assistant Assist.",
    "model_target": "auto",
    "system_prompt": (
        "You are a concise, helpful smart-home assistant running inside Home Assistant. "
        "Answer in the user's language, keep spoken responses brief and natural, "
        "and use the provided Home Assistant tools when asked to check or control devices."
    ),
    "temperature": 0.3,
    "max_tokens": 1536,
    "expose_ha_tools": 1,
}


class Database:
    """Thread-safe SQLite WAL wrapper."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(SCHEMA_SQL)
            self._migrate()
            self._conn.commit()

    def _migrate(self) -> None:
        """Idempotent schema migrations for existing SQLite databases."""
        migrations = {
            "models": [
                ("health_status", "TEXT NOT NULL DEFAULT 'unknown'"),
                ("ok_count", "INTEGER NOT NULL DEFAULT 0"),
                ("err_count", "INTEGER NOT NULL DEFAULT 0"),
                ("avg_latency_ms", "REAL NOT NULL DEFAULT 0"),
                ("last_error", "TEXT NOT NULL DEFAULT ''"),
                ("quarantined_until", "REAL NOT NULL DEFAULT 0"),
            ],
            "pools": [
                ("min_context_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("max_latency_ms", "INTEGER NOT NULL DEFAULT 0"),
                ("only_verified", "INTEGER NOT NULL DEFAULT 0"),
                ("min_success_rate", "REAL NOT NULL DEFAULT 0"),
                ("excluded_providers_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("strict_models", "INTEGER NOT NULL DEFAULT 0"),
                ("smart_prompt_routing", "INTEGER NOT NULL DEFAULT 0"),
                ("web_search_mode", "TEXT NOT NULL DEFAULT 'off'"),
            ],
            "assistants": [
                ("web_search_mode", "TEXT NOT NULL DEFAULT 'auto'"),
            ],
            "request_logs": [
                ("prompt_category", "TEXT NOT NULL DEFAULT ''"),
                ("web_search_used", "INTEGER NOT NULL DEFAULT 0"),
            ],
            "camera_rules": [
                ("source_type", "TEXT NOT NULL DEFAULT 'frigate'"),
                ("frigate_camera", "TEXT NOT NULL DEFAULT ''"),
                ("frigate_zone", "TEXT NOT NULL DEFAULT ''"),
                ("min_severity", "TEXT NOT NULL DEFAULT 'medium'"),
                ("schedule_start", "TEXT NOT NULL DEFAULT ''"),
                ("schedule_end", "TEXT NOT NULL DEFAULT ''"),
                ("alert_channel_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("last_triggered_at", "REAL NOT NULL DEFAULT 0"),
            ],
        }
        for table, columns in migrations.items():
            existing = {
                str(row[1])
                for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for col_name, col_def in columns:
                if col_name not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self.transaction() as conn:
            cur = conn.execute(sql, params)
            return int(cur.lastrowid or 0)

    def seed_defaults(
        self,
        *,
        hide_china_gated: bool = True,
        retention_days: int = 14,
        gateway_api_key: str = "",
    ) -> None:
        now = time.time()
        default_settings = {
            "hide_china_gated": hide_china_gated,
            "retention_days": retention_days,
            "max_log_rows": 50000,
            "gateway_api_key": gateway_api_key,
            "probe_rate_per_provider_sec": 1.0,
            "max_concurrent_vision": 2,
            "routing_strategy": "balanced",
            "web_search_engine": "duckduckgo",
            "web_search_searxng_url": "",
            "web_search_api_key_enc": "",
            "web_search_max_results": 5,
            "frigate_url": "http://ccab4aaf-frigate:5000",
            "frigate_poll_enabled": False,
            "frigate_poll_interval_sec": 15,
            "ha_base_url": "http://supervisor/core",
            "freellmapi_url": "http://local-freellmapi-gateway:3001",
            "freellmapi_email": "",
            "freellmapi_password_enc": "",
            "freellmapi_api_key_enc": "",
            "whatsapp_bridge_url": "http://53921abc-whatsapp-bridge:8765",
            "whatsapp_api_key_enc": "",
            "whatsapp_account_id": "default",
            "whatsapp_bot_enabled": False,
            "whatsapp_bot_assistant_slug": "home_assistant",
            "whatsapp_bot_allowed_senders": [],
            "whatsapp_bot_prefix": "!ai",
            "snapshot_max_width": 1024,
            "snapshot_max_files": 300,
        }
        with self.transaction() as conn:
            for k, v in default_settings.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (k, json.dumps(v)),
                )
            for pool in DEFAULT_POOLS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO pools (
                        slug, name, description, strategy,
                        require_vision, require_tools, require_json, free_only,
                        allowed_providers_json, preferred_models_json, enabled, is_system
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        pool["slug"],
                        pool["name"],
                        pool["description"],
                        pool["strategy"],
                        pool["require_vision"],
                        pool["require_tools"],
                        pool["require_json"],
                        pool["free_only"],
                        json.dumps(pool.get("allowed_providers", [])),
                        json.dumps(pool.get("preferred_models", [])),
                        pool["is_system"],
                    ),
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO assistants (
                    slug, name, description, model_target, system_prompt,
                    temperature, max_tokens, expose_ha_tools, allowed_areas_json,
                    memory_enabled, enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', 0, 1, ?, ?)
                """,
                (
                    DEFAULT_ASSISTANT["slug"],
                    DEFAULT_ASSISTANT["name"],
                    DEFAULT_ASSISTANT["description"],
                    DEFAULT_ASSISTANT["model_target"],
                    DEFAULT_ASSISTANT["system_prompt"],
                    DEFAULT_ASSISTANT["temperature"],
                    DEFAULT_ASSISTANT["max_tokens"],
                    DEFAULT_ASSISTANT["expose_ha_tools"],
                    now,
                    now,
                ),
            )
            # One-time safe cleanup: disable paid live-discovered OpenRouter models so free pools stay free
            conn.execute(
                "UPDATE models SET enabled = 0 WHERE provider_id = 'openrouter' AND is_free = 0 AND source = 'live'"
            )
            # Enable smart prompt routing by default on the primary 'auto' pool
            conn.execute(
                "UPDATE pools SET smart_prompt_routing = 1 WHERE slug = 'auto' AND smart_prompt_routing = 0"
            )
            # Upgrade legacy default home_assistant max_tokens (512 -> 1536) and pool (auto:assist_fast -> auto)
            conn.execute(
                "UPDATE assistants SET max_tokens = 1536, updated_at = ? WHERE slug = 'home_assistant' AND max_tokens = 512",
                (now,),
            )
            conn.execute(
                "UPDATE assistants SET model_target = 'auto', updated_at = ? WHERE slug = 'home_assistant' AND model_target = 'auto:assist_fast'",
                (now,),
            )
            # Promote legacy custom Agnes AI keys to the native 'agnes' provider
            conn.execute(
                "UPDATE api_keys SET provider_id = 'agnes', updated_at = ? WHERE provider_id = 'custom' AND lower(base_url) LIKE '%agnes-ai.com%'",
                (now,),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.fetch_one("SELECT value FROM settings WHERE key = ?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def get_all_settings(self) -> dict[str, Any]:
        rows = self.fetch_all("SELECT key, value FROM settings")
        result: dict[str, Any] = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                result[row["key"]] = row["value"]
        return result

    def prune_old_logs(self, retention_days: int | None = None, max_rows: int | None = None) -> int:
        days = retention_days if retention_days is not None else int(self.get_setting("retention_days", 14))
        limit = max_rows if max_rows is not None else int(self.get_setting("max_log_rows", 50000))
        cutoff = time.time() - (max(1, days) * 86400)
        deleted = 0
        with self.transaction() as conn:
            cur = conn.execute("DELETE FROM request_logs WHERE created_at < ?", (cutoff,))
            deleted += max(0, cur.rowcount or 0)
            cur = conn.execute(
                """
                DELETE FROM request_logs
                WHERE id NOT IN (
                    SELECT id FROM request_logs ORDER BY created_at DESC LIMIT ?
                )
                """,
                (max(100, limit),),
            )
            deleted += max(0, cur.rowcount or 0)
        return deleted

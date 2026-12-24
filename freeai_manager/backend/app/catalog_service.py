"""Curated provider catalog service with remote sync, models.dev enrichment, and anti-China filter."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import Settings
from .crypto import KeyVault
from .db import Database

logger = logging.getLogger(__name__)


def _extract_host(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        return (parsed.hostname or "").lower()
    except Exception:
        return ""


class CatalogService:
    """Manages embedded + cached provider catalog and live model discovery."""

    def __init__(self, settings: Settings, db: Database, vault: KeyVault) -> None:
        self.settings = settings
        self.db = db
        self.vault = vault
        self._catalog: dict[str, Any] = {"providers": [], "china_blocklist_ids": [], "china_blocklist_domains": []}
        self._providers_by_id: dict[str, dict[str, Any]] = {}
        self._alias_map: dict[str, str] = {}
        self._env_map: dict[str, str] = {}
        self._prefix_rules: list[tuple[str, str]] = []
        self._models_dev_index: dict[str, dict[str, Any]] = {}
        self._catalog_etag: str = ""
        self.load_local_catalog()
        self._load_models_dev_cache()

    @staticmethod
    def _version_tuple(raw: Any) -> tuple[int, ...]:
        parts: list[int] = []
        for tok in str(raw or "0").strip().lstrip("v").split("."):
            try:
                parts.append(int(tok))
            except ValueError:
                parts.append(0)
        return tuple(parts) if parts else (0,)

    def load_local_catalog(self) -> None:
        cached_data: dict[str, Any] | None = None
        embedded_data: dict[str, Any] | None = None
        if self.settings.catalog_cache_path.exists():
            try:
                cached = json.loads(self.settings.catalog_cache_path.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached.get("providers"):
                    cached_data = cached.get("catalog", cached)
                    self._catalog_etag = str(cached.get("etag", ""))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to read catalog cache: %s", exc)
        if self.settings.catalog_path.exists():
            try:
                embedded_data = json.loads(self.settings.catalog_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to read embedded catalog: %s", exc)

        data: dict[str, Any] | None = cached_data
        if embedded_data is not None:
            if cached_data is None or self._version_tuple(embedded_data.get("version")) > self._version_tuple(cached_data.get("version")):
                data = embedded_data
                self._catalog_etag = ""
        if data is None:
            logger.error("No catalog file found at %s", self.settings.catalog_path)
            return
        self._apply_catalog(data)
        self.seed_models_to_db()

    def _apply_catalog(self, data: dict[str, Any]) -> None:
        self._catalog = data
        self._providers_by_id = {}
        self._alias_map = {}
        self._env_map = {}
        prefixes: list[tuple[str, str]] = []

        for provider in data.get("providers", []):
            pid = str(provider["id"]).strip().lower()
            self._providers_by_id[pid] = provider
            self._alias_map[pid] = pid
            for alias in provider.get("aliases", []):
                self._alias_map[str(alias).strip().lower()] = pid
            for env_name in provider.get("env_vars", []):
                self._env_map[str(env_name).strip().upper()] = pid
            for prefix in provider.get("key_prefixes", []):
                if prefix:
                    prefixes.append((str(prefix), pid))

        # Match longest prefixes first to avoid ambiguous short prefixes
        self._prefix_rules = sorted(prefixes, key=lambda pair: len(pair[0]), reverse=True)

    def seed_models_to_db(self) -> None:
        now = time.time()
        with self.db.transaction() as conn:
            for provider in self._catalog.get("providers", []):
                pid = provider["id"]
                for m in provider.get("seed_models", []):
                    conn.execute(
                        """
                        INSERT INTO models (
                            provider_id, model_id, display_name,
                            supports_vision, supports_tools, supports_json,
                            context_window, is_free, enabled, source, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'seed', ?)
                        ON CONFLICT(provider_id, model_id) DO UPDATE SET
                            supports_vision = MAX(models.supports_vision, excluded.supports_vision),
                            supports_tools = MAX(models.supports_tools, excluded.supports_tools),
                            supports_json = MAX(models.supports_json, excluded.supports_json),
                            context_window = MAX(models.context_window, excluded.context_window),
                            is_free = MAX(models.is_free, excluded.is_free),
                            updated_at = excluded.updated_at
                        """,
                        (
                            pid,
                            m["id"],
                            m.get("display_name", m["id"]),
                            1 if m.get("vision") else 0,
                            1 if m.get("tools") else 0,
                            1 if m.get("json_mode") else 0,
                            int(m.get("context_window", 0) or 0),
                            1 if m.get("is_free", True) else 0,
                            now,
                        ),
                    )

    @property
    def version(self) -> str:
        return str(self._catalog.get("version", "0.0.0"))

    @property
    def updated_at(self) -> str:
        return str(self._catalog.get("updated_at", ""))

    def is_china_gated(self, provider_id_or_alias: str = "", base_url: str = "") -> bool:
        block_ids = {str(x).lower() for x in self._catalog.get("china_blocklist_ids", [])}
        block_domains = [str(x).lower() for x in self._catalog.get("china_blocklist_domains", [])]
        block_terms = [str(x).lower() for x in self._catalog.get("china_restriction_terms", [])]

        raw = (provider_id_or_alias or "").strip().lower()
        if raw:
            if raw in block_ids:
                return True
            if raw in self._providers_by_id:
                p = self._providers_by_id[raw]
                if p.get("onboarding") == "china_gated":
                    return True
                restrictions = [str(r).lower() for r in p.get("region_restrictions", [])]
                if any(term in r for r in restrictions for term in block_terms):
                    return True

        host = _extract_host(base_url)
        if host:
            for d in block_domains:
                if host == d or host.endswith(f".{d}"):
                    return True
        return False

    def resolve_provider_id(self, raw_provider: str) -> str | None:
        if not raw_provider:
            return None
        key = raw_provider.strip().lower().replace(" ", "_")
        if key in self._alias_map:
            return self._alias_map[key]
        hyphen_key = key.replace("-", "_")
        if hyphen_key in self._alias_map:
            return self._alias_map[hyphen_key]
        return None

    def resolve_compat_base_url(self, raw_provider: str) -> str:
        """Resolve an OpenAI-compatible base URL for known global FreeLLMAPI platforms."""
        if not raw_provider:
            return ""
        compat = self._catalog.get("freellmapi_compat_urls") or {}
        if not isinstance(compat, dict):
            return ""
        low = raw_provider.strip().lower()
        for cand in (low, low.replace("-", "_"), low.replace("_", "-"), low.replace(" ", "")):
            url = compat.get(cand)
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url.rstrip("/")
        return ""

    def is_non_chat_platform(self, raw_provider: str) -> bool:
        """Return True for search/TTS/STT/non-OpenAI-chat platforms that shouldn't enter LLM routing."""
        if not raw_provider:
            return False
        non_chat = {str(x).strip().lower() for x in (self._catalog.get("non_chat_platforms") or [])}
        low = raw_provider.strip().lower()
        return low in non_chat or low.replace("-", "_") in non_chat

    def detect_provider_from_env_name(self, env_name: str) -> str | None:
        upper = env_name.strip().upper()
        if upper in self._env_map:
            return self._env_map[upper]
        # Strip trailing numeric suffixes such as GROQ_API_KEY_2
        parts = upper.rsplit("_", 1)
        if len(parts) == 2 and parts[1].isdigit() and parts[0] in self._env_map:
            return self._env_map[parts[0]]
        for env_key, pid in self._env_map.items():
            if upper.startswith(f"{env_key}_"):
                return pid
        return None

    def detect_provider_from_key_prefix(self, raw_key: str) -> str | None:
        key = (raw_key or "").strip()
        if not key:
            return None
        for prefix, pid in self._prefix_rules:
            if key.startswith(prefix):
                return pid
        return None

    def get_provider(self, provider_id: str) -> dict[str, Any] | None:
        resolved = self.resolve_provider_id(provider_id) or provider_id
        return self._providers_by_id.get(resolved)

    def list_providers(
        self,
        *,
        hide_china_gated: bool | None = None,
        category: str = "",
    ) -> dict[str, Any]:
        if hide_china_gated is None:
            hide_china_gated = bool(self.db.get_setting("hide_china_gated", True))

        all_providers = self._catalog.get("providers", [])
        key_counts_rows = self.db.fetch_all(
            """
            SELECT provider_id,
                   COUNT(*) AS total,
                   SUM(CASE WHEN enabled = 1 AND status = 'healthy' THEN 1 ELSE 0 END) AS healthy,
                   SUM(CASE WHEN enabled = 1 AND status = 'cooldown' THEN 1 ELSE 0 END) AS cooldown,
                   SUM(CASE WHEN enabled = 1 AND status = 'error' THEN 1 ELSE 0 END) AS errors
            FROM api_keys
            GROUP BY provider_id
            """
        )
        key_counts = {r["provider_id"]: r for r in key_counts_rows}

        china_hidden_count = len(self._catalog.get("china_blocklist_ids", []))
        items: list[dict[str, Any]] = []
        for p in all_providers:
            onboarding = p.get("onboarding", "global_easy")
            if onboarding == "china_gated":
                if hide_china_gated:
                    china_hidden_count += 1
                    continue
            if category:
                cat = category.lower()
                if cat == "free" and onboarding != "global_easy":
                    continue
                if cat == "paid" and onboarding != "global_card_or_paid":
                    continue
                if cat == "local" and onboarding != "local":
                    continue
            counts = key_counts.get(p["id"], {})
            items.append(
                {
                    **p,
                    "key_counts": {
                        "total": int(counts.get("total") or 0),
                        "healthy": int(counts.get("healthy") or 0),
                        "cooldown": int(counts.get("cooldown") or 0),
                        "errors": int(counts.get("errors") or 0),
                    },
                }
            )

        return {
            "version": self.version,
            "updated_at": self.updated_at,
            "hide_china_gated": hide_china_gated,
            "china_hidden_count": china_hidden_count,
            "providers": items,
        }

    def get_effective_base_url(self, provider_id: str, override_base_url: str = "") -> str:
        url = (override_base_url or "").strip().rstrip("/")
        if url:
            return url
        provider = self.get_provider(provider_id)
        if provider:
            return str(provider.get("base_url", "")).strip().rstrip("/")
        return ""

    def _load_models_dev_cache(self) -> None:
        if not self.settings.models_dev_cache_path.exists():
            return
        try:
            raw = json.loads(self.settings.models_dev_cache_path.read_text(encoding="utf-8"))
            self._models_dev_index = self._index_models_dev(raw)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read models.dev cache: %s", exc)

    def _index_models_dev(self, raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        if not isinstance(raw, dict):
            return index
        for provider_key, provider_val in raw.items():
            if not isinstance(provider_val, dict):
                continue
            models = provider_val.get("models", {})
            if not isinstance(models, dict):
                continue
            for model_id, meta in models.items():
                if not isinstance(meta, dict):
                    continue
                modalities = meta.get("modalities", {}) if isinstance(meta.get("modalities"), dict) else {}
                inputs = modalities.get("input", []) if isinstance(modalities.get("input"), list) else []
                limit = meta.get("limit", {}) if isinstance(meta.get("limit"), dict) else {}
                cost = meta.get("cost", {}) if isinstance(meta.get("cost"), dict) else {}
                entry = {
                    "display_name": meta.get("name") or model_id,
                    "supports_vision": "image" in inputs or bool(meta.get("attachment")),
                    "supports_tools": bool(meta.get("tool_call", False)),
                    "context_window": int(limit.get("context", 0) or 0),
                    "is_free": float(cost.get("input", 0) or 0) == 0.0 and float(cost.get("output", 0) or 0) == 0.0,
                }
                index[model_id.lower()] = entry
                index[f"{provider_key.lower()}/{model_id.lower()}"] = entry
        return index

    def lookup_model_meta(self, provider_id: str, model_id: str) -> dict[str, Any]:
        mid = model_id.lower()
        for key in (f"{provider_id.lower()}/{mid}", mid, mid.split(":")[-2] if mid.endswith(":free") else mid):
            if key in self._models_dev_index:
                return self._models_dev_index[key]
        # Heuristic fallback for common naming conventions
        return {
            "display_name": model_id,
            "supports_vision": any(t in mid for t in ("vision", "vl-", "-vl", "gemini-2", "gemini-1.5", "gpt-4o", "pixtral", "claude-3", "claude-sonnet-4", "llama-4-scout", "llama-4-maverick", "gemma-3")),
            "supports_tools": not any(t in mid for t in ("embed", "whisper", "tts", "reasoner", "guard", "rerank")),
            "supports_json": not any(t in mid for t in ("embed", "whisper", "tts", "guard", "rerank")),
            "context_window": 0,
            "is_free": mid.endswith(":free"),
        }

    async def sync_remote_catalog(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "catalog_updated": False,
            "models_dev_updated": False,
            "catalog_version": self.version,
            "models_dev_entries": len(self._models_dev_index),
            "warnings": [],
        }
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            if self.settings.remote_catalog_url:
                headers: dict[str, str] = {}
                if self._catalog_etag:
                    headers["If-None-Match"] = self._catalog_etag
                try:
                    resp = await client.get(self.settings.remote_catalog_url, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        if isinstance(data, dict) and isinstance(data.get("providers"), list):
                            self._catalog_etag = resp.headers.get("etag", "")
                            self.settings.data_dir.mkdir(parents=True, exist_ok=True)
                            self.settings.catalog_cache_path.write_text(
                                json.dumps({"etag": self._catalog_etag, "catalog": data}, ensure_ascii=False),
                                encoding="utf-8",
                            )
                            self._apply_catalog(data)
                            self.seed_models_to_db()
                            result["catalog_updated"] = True
                            result["catalog_version"] = self.version
                    elif resp.status_code != 304:
                        result["warnings"].append(f"Remote catalog returned HTTP {resp.status_code}")
                except Exception as exc:
                    result["warnings"].append(f"Remote catalog sync failed: {exc}")

            if self.settings.models_dev_url:
                try:
                    resp = await client.get(self.settings.models_dev_url)
                    if resp.status_code == 200:
                        raw = resp.json()
                        if isinstance(raw, dict):
                            self.settings.data_dir.mkdir(parents=True, exist_ok=True)
                            self.settings.models_dev_cache_path.write_text(
                                json.dumps(raw, ensure_ascii=False),
                                encoding="utf-8",
                            )
                            self._models_dev_index = self._index_models_dev(raw)
                            result["models_dev_updated"] = True
                            result["models_dev_entries"] = len(self._models_dev_index)
                    else:
                        result["warnings"].append(f"models.dev returned HTTP {resp.status_code}")
                except Exception as exc:
                    result["warnings"].append(f"models.dev sync failed: {exc}")
        return result

    async def discover_models_for_key(self, key_row: dict[str, Any]) -> dict[str, Any]:
        provider_id = key_row["provider_id"]
        provider = self.get_provider(provider_id)
        base_url = self.get_effective_base_url(provider_id, key_row.get("base_url", ""))
        if not base_url or "{account_id}" in base_url:
            return {"ok": False, "provider_id": provider_id, "count": 0, "error": "Missing or placeholder base_url"}

        protocol = (provider or {}).get("protocol", "openai")
        endpoint = (provider or {}).get("models_endpoint", "/models")
        url = f"{base_url}{endpoint}"
        raw_key = self.vault.decrypt(key_row.get("encrypted_key", ""))

        headers: dict[str, str] = {"Accept": "application/json"}
        if protocol == "anthropic":
            headers["x-api-key"] = raw_key
            headers["anthropic-version"] = "2023-06-01"
        elif raw_key:
            headers["Authorization"] = f"Bearer {raw_key}"

        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "provider_id": provider_id,
                "count": 0,
                "status_code": resp.status_code,
                "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
            }

        payload = resp.json()
        raw_models = payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else []
        if not isinstance(raw_models, list):
            raw_models = []

        provider_is_free = (provider or {}).get("tier") in ("free_permanent", "free_trial", "local")
        now = time.time()
        discovered = 0
        skip_tokens = (
            "whisper", "tts", "text-embedding", "embedding", "moderation",
            "dall-e", "flux", "imagen", "veo", "aqa", "lyria", "audio",
            "guard", "rerank", "sora", "realtime",
        )
        with self.db.transaction() as conn:
            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or item.get("name") or "").strip()
                if not mid:
                    continue
                if provider_id == "google_ai_studio" and mid.startswith("models/"):
                    mid = mid.removeprefix("models/")
                # Skip obvious non-chat embedding/moderation/tts/whisper/image-gen models
                mid_low = mid.lower()
                if any(skip in mid_low for skip in skip_tokens):
                    continue

                meta = self.lookup_model_meta(provider_id, mid)
                # OpenRouter returns live pricing directly — only auto-enable truly free models
                pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else None
                has_explicit_pricing = pricing is not None
                if pricing is not None:
                    try:
                        is_free = float(pricing.get("prompt", 1)) == 0.0 and float(pricing.get("completion", 1)) == 0.0
                    except (TypeError, ValueError):
                        is_free = mid_low.endswith(":free")
                else:
                    is_free = bool(meta.get("is_free") or provider_is_free)

                auto_enabled = 1 if (is_free or not has_explicit_pricing) else 0

                arch = item.get("architecture") if isinstance(item.get("architecture"), dict) else {}
                supports_vision = bool(meta.get("supports_vision")) or (
                    "image" in str(arch.get("input_modalities", "")).lower()
                    or "image" in str(arch.get("modality", "")).lower()
                )
                supports_tools = bool(meta.get("supports_tools", True))
                supports_json = bool(meta.get("supports_json", True))
                ctx = int(item.get("context_length") or meta.get("context_window") or 0)
                display_name = str(item.get("display_name") or item.get("name") or meta.get("display_name") or mid)

                conn.execute(
                    """
                    INSERT INTO models (
                        provider_id, model_id, display_name,
                        supports_vision, supports_tools, supports_json,
                        context_window, is_free, enabled, source, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)
                    ON CONFLICT(provider_id, model_id) DO UPDATE SET
                        display_name=excluded.display_name,
                        supports_vision=excluded.supports_vision,
                        supports_tools=excluded.supports_tools,
                        supports_json=excluded.supports_json,
                        context_window=CASE WHEN excluded.context_window > 0 THEN excluded.context_window ELSE models.context_window END,
                        is_free=excluded.is_free,
                        enabled=CASE WHEN excluded.provider_id = 'openrouter' AND excluded.is_free = 0 AND models.source = 'live' THEN 0 ELSE models.enabled END,
                        source='live',
                        updated_at=excluded.updated_at
                    """,
                    (
                        provider_id,
                        mid,
                        display_name,
                        1 if supports_vision else 0,
                        1 if supports_tools else 0,
                        1 if supports_json else 0,
                        ctx,
                        1 if is_free else 0,
                        auto_enabled,
                        now,
                    ),
                )
                discovered += 1

        return {"ok": True, "provider_id": provider_id, "count": discovered}

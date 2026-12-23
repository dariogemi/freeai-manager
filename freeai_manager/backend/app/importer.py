"""Bulk key importer & exporter (FreeLLMAPI JSON, generic JSON, CSV, .env, raw txt, folder scan)."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any

from .catalog_service import CatalogService
from .crypto import KeyVault, decrypt_backup_blob, encrypt_backup_blob, key_fingerprint, mask_key
from .db import Database
from .health import HealthChecker

logger = logging.getLogger(__name__)

_SUPPORTED_EXTENSIONS = {".json", ".env", ".csv", ".txt", ".cfg", ".ini"}
_ENV_LINE_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")
_PREFIX_TOKEN_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9_\-]{1,32})\s*[:|,]\s*(\S+)$")
_PREVIEW_TTL_SEC = 1800.0


def _strip_quotes(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        return val[1:-1].strip()
    return val


def _looks_like_api_key(val: str) -> bool:
    v = val.strip()
    if not v or len(v) < 8 or " " in v:
        return False
    low = v.lower()
    if low in ("true", "false", "null", "none", "your_api_key", "changeme", "xxx"):
        return False
    if low.startswith(("http://", "https://")):
        return False
    return True


def _extract_raw_entries(content: str, default_provider: str = "", source_name: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse raw text content into normalized candidate key entries + optional config metadata."""
    entries: list[dict[str, Any]] = []
    extra: dict[str, Any] = {"format": "text", "routing": None, "models": []}
    text = content.strip()
    if not text:
        return entries, extra

    # 1. Try JSON (FreeLLMAPI config format or generic JSON)
    if text[0] in ("{", "["):
        try:
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("keys"), list):
                extra["format"] = "freellmapi_json"
                if isinstance(data.get("routing"), dict):
                    extra["routing"] = data["routing"]
                if isinstance(data.get("models"), list):
                    extra["models"] = data["models"]
                for item in data["keys"]:
                    if not isinstance(item, dict):
                        continue
                    entries.append(
                        {
                            "raw_provider": str(item.get("platform") or item.get("provider") or item.get("provider_id") or default_provider).strip(),
                            "key": str(item.get("key") if item.get("key") is not None else item.get("api_key") or item.get("apiKey") or "").strip(),
                            "label": str(item.get("label") or item.get("name") or "").strip(),
                            "base_url": str(item.get("baseUrl") or item.get("base_url") or item.get("endpoint") or "").strip(),
                            "source": source_name,
                        }
                    )
                return entries, extra

            if isinstance(data, list):
                extra["format"] = "json_array"
                for item in data:
                    if isinstance(item, dict):
                        entries.append(
                            {
                                "raw_provider": str(item.get("platform") or item.get("provider") or item.get("provider_id") or default_provider).strip(),
                                "key": str(item.get("key") or item.get("api_key") or item.get("apiKey") or "").strip(),
                                "label": str(item.get("label") or item.get("name") or "").strip(),
                                "base_url": str(item.get("baseUrl") or item.get("base_url") or item.get("endpoint") or "").strip(),
                                "source": source_name,
                            }
                        )
                    elif isinstance(item, str) and _looks_like_api_key(item):
                        entries.append({"raw_provider": default_provider, "key": item.strip(), "label": "", "base_url": "", "source": source_name})
                return entries, extra

            if isinstance(data, dict):
                extra["format"] = "json_map"
                for k, v in data.items():
                    if isinstance(v, str) and _looks_like_api_key(v):
                        entries.append({"raw_provider": k, "key": v.strip(), "label": "", "base_url": "", "source": source_name})
                    elif isinstance(v, list):
                        for idx, elem in enumerate(v):
                            if isinstance(elem, str) and _looks_like_api_key(elem):
                                entries.append({"raw_provider": k, "key": elem.strip(), "label": f"key-{idx+1}", "base_url": "", "source": source_name})
                            elif isinstance(elem, dict):
                                entries.append(
                                    {
                                        "raw_provider": str(elem.get("platform") or elem.get("provider") or k).strip(),
                                        "key": str(elem.get("key") or elem.get("api_key") or elem.get("apiKey") or "").strip(),
                                        "label": str(elem.get("label") or "").strip(),
                                        "base_url": str(elem.get("baseUrl") or elem.get("base_url") or "").strip(),
                                        "source": source_name,
                                    }
                                )
                return entries, extra
        except json.JSONDecodeError:
            pass

    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return entries, extra

    # 2. Try CSV with header or explicit .csv filename
    first_low = lines[0].lower()
    is_csv_header = "," in lines[0] and any(h in first_low for h in ("provider", "platform", "api_key", "key"))
    if is_csv_header or source_name.lower().endswith(".csv"):
        extra["format"] = "csv"
        reader = csv.reader(io.StringIO("\n".join(lines)))
        rows = [r for r in reader if any(c.strip() for c in r)]
        if rows and is_csv_header:
            headers = [h.strip().lower() for h in rows[0]]
            for row in rows[1:]:
                row_map = {headers[i]: (row[i].strip() if i < len(row) else "") for i in range(len(headers))}
                raw_key = row_map.get("key") or row_map.get("api_key") or row_map.get("apikey") or row_map.get("token") or ""
                raw_prov = row_map.get("provider") or row_map.get("platform") or row_map.get("provider_id") or default_provider
                raw_label = row_map.get("label") or row_map.get("name") or ""
                raw_url = row_map.get("base_url") or row_map.get("baseurl") or row_map.get("endpoint") or ""
                entries.append({"raw_provider": raw_prov, "key": raw_key, "label": raw_label, "base_url": raw_url, "source": source_name})
        else:
            for row in rows:
                if len(row) >= 2:
                    entries.append(
                        {
                            "raw_provider": row[0].strip() or default_provider,
                            "key": row[1].strip(),
                            "label": row[2].strip() if len(row) >= 3 else "",
                            "base_url": row[3].strip() if len(row) >= 4 else "",
                            "source": source_name,
                        }
                    )
        return entries, extra

    # 3. Line-by-line (.env or raw text)
    env_hits = 0
    for line in lines:
        # Remove inline comments for .env values outside quotes
        m_env = _ENV_LINE_RE.match(line)
        if m_env and ("KEY" in m_env.group(1).upper() or "TOKEN" in m_env.group(1).upper() or source_name.lower().endswith(".env")):
            env_name = m_env.group(1)
            raw_val = _strip_quotes(m_env.group(2).split(" #")[0])
            if _looks_like_api_key(raw_val):
                env_hits += 1
                entries.append(
                    {
                        "raw_provider": default_provider,
                        "env_name": env_name,
                        "key": raw_val,
                        "label": env_name.lower(),
                        "base_url": "",
                        "source": source_name,
                    }
                )
            continue

        # provider:key or provider,key or provider|key
        m_pref = _PREFIX_TOKEN_RE.match(line)
        if m_pref and _looks_like_api_key(m_pref.group(2)) and not line.startswith(("http://", "https://")):
            entries.append(
                {
                    "raw_provider": m_pref.group(1),
                    "key": _strip_quotes(m_pref.group(2)),
                    "label": "",
                    "base_url": "",
                    "source": source_name,
                }
            )
            continue

        # Bare key per line (auto-detected by prefix later)
        cleaned = _strip_quotes(line)
        if _looks_like_api_key(cleaned):
            entries.append({"raw_provider": default_provider, "key": cleaned, "label": "", "base_url": "", "source": source_name})

    extra["format"] = "env" if env_hits > 0 else "raw_lines"
    return entries, extra


class ImporterService:
    """Handles dry-run preview, bulk commit, HA folder scanning, and backup export."""

    def __init__(
        self,
        db: Database,
        vault: KeyVault,
        catalog: CatalogService,
        health: HealthChecker,
        share_import_dir: Path,
    ) -> None:
        self.db = db
        self.vault = vault
        self.catalog = catalog
        self.health = health
        self.share_import_dir = share_import_dir.resolve()
        self._previews: dict[str, dict[str, Any]] = {}

    def _cleanup_expired_previews(self) -> None:
        now = time.time()
        expired = [tok for tok, val in self._previews.items() if now - val["created_at"] > _PREVIEW_TTL_SEC]
        for tok in expired:
            self._previews.pop(tok, None)

    def _classify_entry(
        self,
        entry: dict[str, Any],
        existing_fps: set[str],
        seen_fps: set[str],
        hide_china_gated: bool,
    ) -> dict[str, Any]:
        raw_provider = str(entry.get("raw_provider") or "").strip()
        env_name = str(entry.get("env_name") or "").strip()
        raw_key = str(entry.get("key") or "").strip()
        base_url = str(entry.get("base_url") or "").strip().rstrip("/")
        label = str(entry.get("label") or "").strip()
        source = str(entry.get("source") or "").strip()

        resolved_provider: str | None = None
        non_chat = bool(raw_provider and self.catalog.is_non_chat_platform(raw_provider))
        if raw_provider:
            resolved_provider = self.catalog.resolve_provider_id(raw_provider)
        if resolved_provider is None and env_name:
            resolved_provider = self.catalog.detect_provider_from_env_name(env_name)
        if resolved_provider is None and not base_url and raw_provider and not non_chat:
            compat_url = self.catalog.resolve_compat_base_url(raw_provider)
            if compat_url and not self.catalog.is_china_gated(raw_provider, compat_url):
                resolved_provider = "custom"
                base_url = compat_url
                if not label:
                    label = raw_provider
                elif raw_provider.lower() not in label.lower():
                    label = f"{raw_provider}-{label}"
        if resolved_provider is None and raw_key and not non_chat:
            resolved_provider = self.catalog.detect_provider_from_key_prefix(raw_key)
        if resolved_provider is None and base_url and not non_chat and not self.catalog.is_china_gated(raw_provider, base_url):
            resolved_provider = "custom"

        china_flagged = self.catalog.is_china_gated(raw_provider or (resolved_provider or ""), base_url)
        provider_info = self.catalog.get_provider(resolved_provider) if resolved_provider else None
        is_keyless_local = bool(provider_info and provider_info.get("onboarding") == "local" and (base_url or provider_info.get("base_url")))

        status = "new"
        reason = ""
        if not raw_key and not is_keyless_local:
            status = "invalid"
            reason = "Empty API key"
        elif china_flagged and hide_china_gated:
            status = "china_gated"
            reason = "Blocked by anti-China filter (WeChat/+86/CN-gated)"
        elif non_chat:
            status = "invalid"
            reason = f"Non-chat platform '{raw_provider}' (search/TTS/non-OpenAI) — skipped for LLM chat routing"
        elif not resolved_provider:
            status = "unknown_provider"
            reason = "Could not detect provider — choose one before importing"
        elif resolved_provider == "custom" and not base_url:
            status = "invalid"
            reason = "Custom provider requires base_url"
        else:
            effective_url = self.catalog.get_effective_base_url(resolved_provider, base_url)
            fp = key_fingerprint(resolved_provider, raw_key, effective_url)
            if fp in existing_fps or fp in seen_fps:
                status = "duplicate"
                reason = "Already exists or repeated in import batch"
            else:
                seen_fps.add(fp)

        item_id = secrets.token_hex(6)
        return {
            "id": item_id,
            "provider_id": resolved_provider or "",
            "raw_provider": raw_provider or env_name,
            "key_masked": mask_key(raw_key),
            "label": label,
            "base_url": base_url,
            "source": source,
            "status": status,
            "reason": reason,
            "china_gated": china_flagged,
            # Raw key kept server-side in _previews only; never returned in preview response
            "_raw_key": raw_key,
        }

    def preview_sources(
        self,
        sources: list[tuple[str, str]],
        *,
        default_provider: str = "",
        hide_china_gated: bool | None = None,
        scanned_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        self._cleanup_expired_previews()
        if hide_china_gated is None:
            hide_china_gated = bool(self.db.get_setting("hide_china_gated", True))

        existing_rows = self.db.fetch_all("SELECT fingerprint FROM api_keys")
        existing_fps = {str(r["fingerprint"]) for r in existing_rows}
        seen_fps: set[str] = set()

        formats_detected: set[str] = set()
        routing_meta: dict[str, Any] | None = None
        model_overrides: list[dict[str, Any]] = []
        internal_items: list[dict[str, Any]] = []

        for filename, content in sources:
            raw_entries, extra = _extract_raw_entries(content, default_provider=default_provider, source_name=filename)
            if extra.get("format"):
                formats_detected.add(str(extra["format"]))
            if extra.get("routing"):
                routing_meta = extra["routing"]
            if extra.get("models"):
                model_overrides.extend(extra["models"])
            for entry in raw_entries:
                internal_items.append(self._classify_entry(entry, existing_fps, seen_fps, hide_china_gated))

        summary = {
            "total": len(internal_items),
            "new": sum(1 for i in internal_items if i["status"] == "new"),
            "duplicate": sum(1 for i in internal_items if i["status"] == "duplicate"),
            "unknown_provider": sum(1 for i in internal_items if i["status"] == "unknown_provider"),
            "china_gated": sum(1 for i in internal_items if i["status"] == "china_gated"),
            "invalid": sum(1 for i in internal_items if i["status"] == "invalid"),
        }

        token = secrets.token_urlsafe(18)
        self._previews[token] = {
            "created_at": time.time(),
            "items": internal_items,
            "routing": routing_meta,
            "models": model_overrides,
            "scanned_paths": list(scanned_paths or []),
        }

        public_items = [{k: v for k, v in item.items() if k != "_raw_key"} for item in internal_items]
        return {
            "preview_token": token,
            "formats_detected": sorted(formats_detected),
            "has_routing_config": routing_meta is not None,
            "model_overrides_count": len(model_overrides),
            "files_scanned": len(sources),
            "summary": summary,
            "items": public_items,
        }

    def scan_share_folder(
        self,
        *,
        subdir: str = "",
        default_provider: str = "",
        hide_china_gated: bool | None = None,
    ) -> dict[str, Any]:
        base = self.share_import_dir
        target = (base / subdir).resolve() if subdir else base
        # Strict path traversal protection
        try:
            target.relative_to(base)
        except ValueError as exc:
            raise ValueError("Requested directory escapes allowed import folder") from exc

        if not target.exists():
            return {
                "preview_token": "",
                "formats_detected": [],
                "has_routing_config": False,
                "model_overrides_count": 0,
                "files_scanned": 0,
                "folder": str(target),
                "folder_exists": False,
                "summary": {"total": 0, "new": 0, "duplicate": 0, "unknown_provider": 0, "china_gated": 0, "invalid": 0},
                "items": [],
            }

        sources: list[tuple[str, str]] = []
        scanned_paths: list[str] = []
        for path in sorted(target.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() not in _SUPPORTED_EXTENSIONS and path.name.lower() != ".env":
                continue
            try:
                path.resolve().relative_to(base)
            except ValueError:
                continue
            if path.stat().st_size > 5 * 1024 * 1024:
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = str(path.relative_to(base)).replace("\\", "/")
            sources.append((rel, content))
            scanned_paths.append(str(path.resolve()))

        preview = self.preview_sources(
            sources,
            default_provider=default_provider,
            hide_china_gated=hide_china_gated,
            scanned_paths=scanned_paths,
        )
        preview["folder"] = str(target)
        preview["folder_exists"] = True
        return preview

    def commit_import(
        self,
        *,
        preview_token: str = "",
        direct_items: list[dict[str, Any]] | None = None,
        provider_overrides: dict[str, str] | None = None,
        include_china_gated: bool = False,
        delete_scanned_files: bool = False,
        validate_after_import: bool = True,
    ) -> dict[str, Any]:
        self._cleanup_expired_previews()
        overrides = provider_overrides or {}
        candidates: list[dict[str, Any]] = []
        routing_meta: dict[str, Any] | None = None
        model_overrides: list[dict[str, Any]] = []
        scanned_paths: list[str] = []

        if preview_token:
            bundle = self._previews.pop(preview_token, None)
            if not bundle:
                raise ValueError("Preview token not found or expired")
            candidates = bundle["items"]
            routing_meta = bundle.get("routing")
            model_overrides = bundle.get("models") or []
            scanned_paths = bundle.get("scanned_paths") or []
        elif direct_items:
            existing_fps = {str(r["fingerprint"]) for r in self.db.fetch_all("SELECT fingerprint FROM api_keys")}
            seen_fps: set[str] = set()
            hide_china = bool(self.db.get_setting("hide_china_gated", True)) and not include_china_gated
            for raw in direct_items:
                candidates.append(
                    self._classify_entry(
                        {
                            "raw_provider": raw.get("provider_id", ""),
                            "key": raw.get("key", ""),
                            "label": raw.get("label", ""),
                            "base_url": raw.get("base_url", ""),
                            "source": "direct",
                        },
                        existing_fps,
                        seen_fps,
                        hide_china,
                    )
                )

        existing_fps = {str(r["fingerprint"]) for r in self.db.fetch_all("SELECT fingerprint FROM api_keys")}
        inserted_ids: list[int] = []
        skipped = 0
        now = time.time()

        with self.db.transaction() as conn:
            for item in candidates:
                status = item["status"]
                item_id = item["id"]
                raw_key = str(item.get("_raw_key") or "").strip()
                base_url = str(item.get("base_url") or "").strip().rstrip("/")
                label = str(item.get("label") or "").strip()
                provider_id = item["provider_id"]

                if item_id in overrides and overrides[item_id]:
                    resolved = self.catalog.resolve_provider_id(overrides[item_id])
                    if resolved:
                        provider_id = resolved
                        status = "new"

                if status == "china_gated" and include_china_gated and provider_id:
                    status = "new"

                if status != "new" or not provider_id:
                    skipped += 1
                    continue

                effective_url = self.catalog.get_effective_base_url(provider_id, base_url)
                if provider_id == "custom" and not effective_url:
                    skipped += 1
                    continue

                fp = key_fingerprint(provider_id, raw_key, effective_url)
                if fp in existing_fps:
                    skipped += 1
                    continue
                existing_fps.add(fp)

                cur = conn.execute(
                    """
                    INSERT INTO api_keys (
                        provider_id, label, encrypted_key, key_masked, fingerprint,
                        base_url, status, enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', 1, ?, ?)
                    """,
                    (
                        provider_id,
                        label,
                        self.vault.encrypt(raw_key),
                        mask_key(raw_key),
                        fp,
                        effective_url,
                        now,
                        now,
                    ),
                )
                if cur.lastrowid:
                    inserted_ids.append(int(cur.lastrowid))

            # Optional FreeLLMAPI routing strategy import
            if isinstance(routing_meta, dict) and routing_meta.get("strategy"):
                strat = str(routing_meta["strategy"]).lower()
                strat_map = {
                    "balanced": "balanced",
                    "fast": "fastest",
                    "fastest": "fastest",
                    "smart": "smartest",
                    "smartest": "smartest",
                    "reliable": "most_reliable",
                    "most_reliable": "most_reliable",
                    "round_robin": "round_robin",
                }
                if strat in strat_map:
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES ('routing_strategy', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (json.dumps(strat_map[strat]),),
                    )
                    conn.execute(
                        "UPDATE pools SET strategy = ? WHERE slug = 'auto'",
                        (strat_map[strat],),
                    )

            # Optional FreeLLMAPI model enable/disable overrides
            for ov in model_overrides:
                if not isinstance(ov, dict):
                    continue
                pid = self.catalog.resolve_provider_id(str(ov.get("platform") or ov.get("provider") or ""))
                mid = str(ov.get("modelId") or ov.get("model_id") or "").strip()
                if pid and mid and "enabled" in ov:
                    conn.execute(
                        "UPDATE models SET enabled = ?, updated_at = ? WHERE provider_id = ? AND model_id = ?",
                        (1 if ov["enabled"] else 0, now, pid, mid),
                    )

        deleted_files = 0
        if delete_scanned_files and scanned_paths:
            base = self.share_import_dir
            for p_str in scanned_paths:
                try:
                    p = Path(p_str).resolve()
                    p.relative_to(base)
                    if p.is_file():
                        p.unlink()
                        deleted_files += 1
                except Exception as exc:
                    logger.warning("Could not delete imported file %s: %s", p_str, exc)

        if validate_after_import and inserted_ids:
            self.health.enqueue_many(inserted_ids)

        return {
            "imported": len(inserted_ids),
            "skipped": skipped,
            "deleted_files": deleted_files,
            "queued_for_validation": len(inserted_ids) if validate_after_import else 0,
        }

    def apply_declarative_config(self, *, config_path: str = "", config_json: str = "") -> dict[str, Any]:
        """Idempotent boot-time config import matching FreeLLMAPI FREEAPI_CONFIG_PATH / JSON."""
        raw = ""
        source_name = "startup_config.json"
        if config_json:
            raw = config_json
        elif config_path:
            p = Path(config_path)
            if p.exists() and p.is_file():
                raw = p.read_text(encoding="utf-8")
                source_name = p.name
            else:
                logger.warning("Configured FREEAI_CONFIG_PATH does not exist: %s", config_path)
                return {"imported": 0, "skipped": 0}
        if not raw:
            return {"imported": 0, "skipped": 0}

        preview = self.preview_sources([(source_name, raw)], hide_china_gated=bool(self.db.get_setting("hide_china_gated", True)))
        return self.commit_import(
            preview_token=preview["preview_token"],
            validate_after_import=True,
        )

    def export_freellmapi_json(self) -> dict[str, Any]:
        """Export all stored keys in FreeLLMAPI-compatible JSON schema."""
        rows = self.db.fetch_all("SELECT provider_id, label, encrypted_key, base_url, enabled FROM api_keys ORDER BY provider_id, id")
        keys_out: list[dict[str, Any]] = []
        for r in rows:
            pid = r["provider_id"]
            provider = self.catalog.get_provider(pid)
            default_url = str((provider or {}).get("base_url", "")).rstrip("/")
            entry: dict[str, Any] = {
                "platform": "google" if pid == "google_ai_studio" else pid,
                "key": self.vault.decrypt(r.get("encrypted_key", "")),
                "label": r.get("label", ""),
            }
            if r.get("base_url") and r["base_url"].rstrip("/") != default_url:
                entry["baseUrl"] = r["base_url"]
            keys_out.append(entry)

        models_rows = self.db.fetch_all("SELECT provider_id, model_id, enabled FROM models WHERE enabled = 0")
        models_out = [
            {"platform": "google" if m["provider_id"] == "google_ai_studio" else m["provider_id"], "modelId": m["model_id"], "enabled": False}
            for m in models_rows
        ]
        return {
            "keys": keys_out,
            "routing": {"strategy": self.db.get_setting("routing_strategy", "balanced")},
            "models": models_out,
        }

    def export_encrypted_backup(self, passphrase: str) -> dict[str, Any]:
        payload = self.export_freellmapi_json()
        payload["assistants"] = self.db.fetch_all("SELECT slug, name, description, model_target, system_prompt, temperature, max_tokens, expose_ha_tools, allowed_areas_json, memory_enabled, enabled FROM assistants")
        payload["pools"] = self.db.fetch_all("SELECT slug, name, description, strategy, require_vision, require_tools, require_json, free_only, allowed_providers_json, preferred_models_json, enabled FROM pools WHERE is_system = 0")
        return encrypt_backup_blob(payload, passphrase)

    def import_encrypted_backup(self, backup: dict[str, Any], passphrase: str) -> dict[str, Any]:
        payload = decrypt_backup_blob(backup, passphrase)
        preview = self.preview_sources([("encrypted_backup.json", json.dumps(payload))])
        res = self.commit_import(preview_token=preview["preview_token"], validate_after_import=True)

        now = time.time()
        with self.db.transaction() as conn:
            for a in payload.get("assistants", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO assistants (
                        slug, name, description, model_target, system_prompt,
                        temperature, max_tokens, expose_ha_tools, allowed_areas_json,
                        memory_enabled, enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        a["slug"], a["name"], a.get("description", ""), a.get("model_target", "auto:assist_fast"),
                        a.get("system_prompt", ""), float(a.get("temperature", 0.3)), int(a.get("max_tokens", 512)),
                        int(a.get("expose_ha_tools", 1)), a.get("allowed_areas_json", "[]"),
                        int(a.get("memory_enabled", 0)), int(a.get("enabled", 1)), now, now,
                    ),
                )
            for p in payload.get("pools", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO pools (
                        slug, name, description, strategy, require_vision, require_tools,
                        require_json, free_only, allowed_providers_json, preferred_models_json, enabled, is_system
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        p["slug"], p["name"], p.get("description", ""), p.get("strategy", "balanced"),
                        int(p.get("require_vision", 0)), int(p.get("require_tools", 0)), int(p.get("require_json", 0)),
                        int(p.get("free_only", 0)), p.get("allowed_providers_json", "[]"),
                        p.get("preferred_models_json", "[]"), int(p.get("enabled", 1)),
                    ),
                )
        return res

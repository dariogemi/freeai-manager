"""Direct 1-click migrator from a running FreeLLMAPI instance into FreeAI Manager."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .catalog_service import CatalogService
from .db import Database
from .importer import ImporterService

logger = logging.getLogger(__name__)

_BAD_KEY_STATUSES = {"invalid", "dead", "revoked", "expired", "disabled", "error", "unauthorized", "payment_required"}


def _normalize_base_url(raw: str) -> str:
    url = (raw or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("FreeLLMAPI URL must start with http:// or https://")
    return url


def _is_masked_key(val: str) -> bool:
    v = (val or "").strip()
    if not v:
        return True
    if "..." in v or "***" in v or "••" in v:
        return True
    return False


def _extract_provider_urls(payload: Any) -> dict[str, str]:
    mapping: dict[str, str] = {}
    items = payload
    if isinstance(payload, dict):
        items = payload.get("providers") or payload.get("data") or payload.get("platforms") or []
    if isinstance(items, dict):
        for k, v in items.items():
            if isinstance(v, dict):
                bu = str(v.get("baseUrl") or v.get("base_url") or v.get("endpoint") or v.get("url") or "").strip().rstrip("/")
                if bu.startswith(("http://", "https://")):
                    mapping[str(k).strip().lower()] = bu
    elif isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or item.get("platform") or item.get("name") or "").strip().lower()
            bu = str(item.get("baseUrl") or item.get("base_url") or item.get("endpoint") or item.get("apiUrl") or "").strip().rstrip("/")
            if pid and bu.startswith(("http://", "https://")):
                mapping[pid] = bu
    return mapping


def _extract_keys_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for field in ("keys", "data", "items"):
            val = payload.get(field)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def _status_is_healthy(item: dict[str, Any]) -> bool:
    if item.get("enabled") is False:
        return False
    status = str(item.get("status") or item.get("health") or item.get("state") or "").strip().lower()
    if not status:
        return True
    if status in _BAD_KEY_STATUSES or "402" in status or "credit" in status or "invalid" in status:
        return False
    return True


class FreeLLMAPIMigrator:
    """Connects directly to a local FreeLLMAPI instance to migrate keys, base URLs, and auto:* profiles."""

    def __init__(self, db: Database, catalog: CatalogService, importer: ImporterService) -> None:
        self.db = db
        self.catalog = catalog
        self.importer = importer

    async def preview_from_instance(
        self,
        base_url: str,
        *,
        email: str = "",
        password: str = "",
        bearer_token: str = "",
        exported_json: str = "",
        only_healthy: bool = True,
        import_profiles: bool = True,
        hide_china_gated: bool | None = None,
    ) -> dict[str, Any]:
        root = _normalize_base_url(base_url)
        headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token.strip():
            headers["Authorization"] = f"Bearer {bearer_token.strip()}"

        warnings: list[str] = []
        provider_urls: dict[str, str] = {}
        server_keys: list[dict[str, Any]] = []
        detected_profiles: list[dict[str, Any]] = []
        auth_ok = bool(bearer_token.strip())

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            if email.strip() and password:
                try:
                    resp = await client.post(
                        f"{root}/api/auth/login",
                        json={"email": email.strip(), "password": password},
                    )
                    if resp.status_code < 400:
                        data = resp.json() if resp.content else {}
                        tok = str(data.get("token") or data.get("accessToken") or data.get("access_token") or "").strip()
                        if tok:
                            headers["Authorization"] = f"Bearer {tok}"
                        auth_ok = True
                    else:
                        warnings.append(f"Login returned HTTP {resp.status_code}; continuing without session token")
                except Exception as exc:
                    warnings.append(f"Login failed: {exc}")

            # 1. Fetch provider baseUrl map so non-standard platforms (agnes, anyapi, etc.) resolve cleanly
            for ep in ("/api/keys/providers", "/api/providers"):
                try:
                    resp = await client.get(f"{root}{ep}", headers=headers)
                    if resp.status_code == 200:
                        found = _extract_provider_urls(resp.json())
                        provider_urls.update(found)
                        if found:
                            break
                except Exception:
                    continue

            # 2. Fetch keys (try raw export endpoints first, then standard listing)
            for ep in ("/api/keys/export", "/api/export", "/api/keys?includeRaw=true", "/api/keys"):
                try:
                    resp = await client.get(f"{root}{ep}", headers=headers)
                    if resp.status_code == 200:
                        extracted = _extract_keys_list(resp.json())
                        if extracted:
                            server_keys = extracted
                            break
                    elif resp.status_code in (401, 403):
                        if not auth_ok:
                            warnings.append(f"{ep} requires FreeLLMAPI login or Bearer token (HTTP {resp.status_code})")
                except Exception:
                    continue

            # 3. Detect auto:* virtual profiles from /v1/models and /api/client-profiles
            if import_profiles:
                existing_slugs = {r["slug"] for r in self.db.fetch_all("SELECT slug FROM pools")}
                seen_profiles: set[str] = set()
                try:
                    resp = await client.get(f"{root}/v1/models", headers=headers)
                    if resp.status_code == 200:
                        for m in (resp.json().get("data") or []):
                            if not isinstance(m, dict):
                                continue
                            mid = str(m.get("id") or "").strip()
                            if mid.startswith("auto:") and mid not in existing_slugs and mid not in seen_profiles:
                                seen_profiles.add(mid)
                                slug_tail = mid.split(":", 1)[1].lower()
                                detected_profiles.append(
                                    {
                                        "slug": mid,
                                        "name": str(m.get("name") or slug_tail.replace("_", " ").title()),
                                        "require_vision": "vision" in slug_tail,
                                        "require_tools": "assist" in slug_tail or "agent" in slug_tail,
                                        "strategy": "fastest" if ("assist" in slug_tail or "fast" in slug_tail) else "balanced",
                                    }
                                )
                except Exception as exc:
                    warnings.append(f"Could not read /v1/models for profile discovery: {exc}")

        # 4. Merge paired exported_json if provided (handles servers that mask keys in /api/keys)
        merged_keys: list[dict[str, Any]] = []
        skipped_unhealthy = 0

        paired_keys: list[dict[str, Any]] = []
        if exported_json.strip():
            try:
                parsed = json.loads(exported_json)
                paired_keys = _extract_keys_list(parsed)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid exported_json: {exc}") from exc

        server_health_by_key: dict[tuple[str, str], bool] = {}
        server_url_by_platform: dict[str, str] = {}
        for sk in server_keys:
            plat = str(sk.get("platform") or sk.get("provider") or "").strip().lower()
            lbl = str(sk.get("label") or sk.get("name") or "").strip().lower()
            bu = str(sk.get("baseUrl") or sk.get("base_url") or sk.get("endpoint") or "").strip().rstrip("/")
            if plat and bu:
                server_url_by_platform[plat] = bu
            if plat and lbl:
                server_health_by_key[(plat, lbl)] = _status_is_healthy(sk)

        source_list = paired_keys if paired_keys else server_keys
        for item in source_list:
            plat = str(item.get("platform") or item.get("provider") or "").strip()
            plat_low = plat.lower()
            raw_key = str(item.get("key") if item.get("key") is not None else item.get("apiKey") or item.get("api_key") or "").strip()
            label = str(item.get("label") or item.get("name") or "").strip()
            base = str(item.get("baseUrl") or item.get("base_url") or item.get("endpoint") or "").strip().rstrip("/")

            if _is_masked_key(raw_key) and not paired_keys:
                continue

            healthy = _status_is_healthy(item)
            if paired_keys and (plat_low, label.lower()) in server_health_by_key:
                healthy = server_health_by_key[(plat_low, label.lower())]

            if only_healthy and not healthy:
                skipped_unhealthy += 1
                continue

            resolved_base = base or server_url_by_platform.get(plat_low) or provider_urls.get(plat_low) or ""
            # If platform is unknown in our catalog but we resolved its real URL from FreeLLMAPI, migrate it cleanly as custom
            mapped_platform = plat
            if not self.catalog.resolve_provider_id(plat) and resolved_base:
                mapped_platform = "custom"
                if not label:
                    label = plat
                elif plat_low not in label.lower():
                    label = f"{plat}-{label}"

            entry: dict[str, Any] = {"platform": mapped_platform, "key": raw_key, "label": label}
            if resolved_base:
                entry["baseUrl"] = resolved_base
            merged_keys.append(entry)

        if not merged_keys and server_keys and not paired_keys:
            warnings.append(
                "FreeLLMAPI masked raw API keys on its API response. Paste or upload your FreeLLMAPI export JSON below to pair live health status and resolved URLs with your real keys."
            )

        preview = self.importer.preview_sources(
            [("freellmapi_live_migration.json", json.dumps({"keys": merged_keys}))],
            hide_china_gated=hide_china_gated,
        )
        preview["source_url"] = root
        preview["server_keys_found"] = len(server_keys)
        preview["provider_urls_resolved"] = len(provider_urls)
        preview["skipped_unhealthy"] = skipped_unhealthy
        preview["detected_profiles"] = detected_profiles
        preview["warnings"] = warnings
        return preview

    def commit_migration(
        self,
        *,
        preview_token: str,
        provider_overrides: dict[str, str] | None = None,
        include_china_gated: bool = False,
        validate_after_import: bool = True,
        create_profiles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        res = self.importer.commit_import(
            preview_token=preview_token,
            provider_overrides=provider_overrides,
            include_china_gated=include_china_gated,
            validate_after_import=validate_after_import,
        )
        created_pools = 0
        for prof in create_profiles or []:
            slug = str(prof.get("slug") or "").strip().lower()
            if not slug.startswith("auto:"):
                slug = f"auto:{re.sub(r'[^a-z0-9_-]+', '_', slug).strip('_')}"
            if slug == "auto:" or self.db.fetch_one("SELECT id FROM pools WHERE slug = ?", (slug,)):
                continue
            self.db.execute(
                """
                INSERT INTO pools (
                    slug, name, description, strategy, require_vision, require_tools,
                    require_json, free_only, smart_prompt_routing, web_search_mode,
                    allowed_providers_json, excluded_providers_json, preferred_models_json,
                    strict_models, enabled, is_system
                ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 'off', '[]', '[]', '[]', 0, 1, 0)
                """,
                (
                    slug,
                    str(prof.get("name") or slug),
                    "Migrated automatically from FreeLLMAPI",
                    str(prof.get("strategy") or "balanced"),
                    1 if prof.get("require_vision") else 0,
                    1 if prof.get("require_tools") else 0,
                ),
            )
            created_pools += 1
        res["created_pools"] = created_pools
        return res

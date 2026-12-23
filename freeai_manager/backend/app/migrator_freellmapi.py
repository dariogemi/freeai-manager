"""Direct 1-click migrator from a running FreeLLMAPI instance into FreeAI Manager."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from .catalog_service import CatalogService
from .crypto import KeyVault
from .db import Database
from .importer import ImporterService

logger = logging.getLogger(__name__)

_BAD_KEY_STATUSES = {"invalid", "dead", "revoked", "expired", "disabled", "error", "unauthorized", "payment_required"}
_FREELMMAPI_CANDIDATE_URLS = (
    "http://local-freellmapi-gateway:3001",
    "http://127.0.0.1:3001",
)
_SKIP_NON_CHAT_TOKENS = (
    "whisper", "tts", "text-embedding", "embedding", "moderation",
    "dall-e", "flux", "imagen", "veo", "aqa", "lyria", "audio",
    "guard", "rerank", "sora", "realtime",
)


def _extract_models_list(payload: Any) -> list[dict[str, Any]]:
    """Extract normalized model dicts from /api/models, /api/catalog, or /v1/models payloads."""
    out: list[dict[str, Any]] = []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return out
    for field in ("models", "data"):
        val = payload.get(field)
        if isinstance(val, list):
            out.extend(x for x in val if isinstance(x, dict))
        elif isinstance(val, dict) and isinstance(val.get("models"), list):
            out.extend(x for x in val["models"] if isinstance(x, dict))
    providers = payload.get("providers")
    if isinstance(providers, dict):
        for plat_id, pval in providers.items():
            if not isinstance(pval, dict):
                continue
            pmodels = pval.get("models")
            if isinstance(pmodels, list):
                for pm in pmodels:
                    if isinstance(pm, dict):
                        entry = dict(pm)
                        if not entry.get("platform") and not entry.get("provider"):
                            entry["platform"] = str(plat_id)
                        out.append(entry)
    return out


def _resolve_model_entry(
    item: dict[str, Any],
    catalog: CatalogService,
    provider_urls: dict[str, str],
) -> tuple[str, str, str] | None:
    mid = str(item.get("id") or item.get("model") or item.get("modelId") or item.get("name") or "").strip()
    if not mid:
        return None
    mid_low = mid.lower()
    if mid_low == "auto" or mid_low.startswith("auto:"):
        return None

    raw_plat = str(
        item.get("platform")
        or item.get("provider")
        or item.get("provider_id")
        or item.get("owned_by")
        or ""
    ).strip()
    if not raw_plat or raw_plat.lower() in ("freellmapi", "system", "proxy"):
        if ":" in mid:
            left, right = mid.split(":", 1)
            if left.lower() != "free" and right and (
                catalog.resolve_provider_id(left) or left.lower() in provider_urls
            ):
                raw_plat, mid = left, right
        elif "/" in mid:
            left, right = mid.split("/", 1)
            if right and (catalog.resolve_provider_id(left) or left.lower() in provider_urls):
                raw_plat, mid = left, right

    plat_low = raw_plat.strip().lower()
    if plat_low and "/" in mid:
        left, right = mid.split("/", 1)
        if right and left.strip().lower() == plat_low:
            mid = right
    resolved_pid = catalog.resolve_provider_id(plat_low) if plat_low else None
    if resolved_pid == "google_ai_studio" and mid.startswith("models/"):
        mid = mid.removeprefix("models/")

    display_name = str(item.get("display_name") or item.get("displayName") or item.get("name") or mid).strip()
    return (plat_low, mid, display_name)


def _extract_bool_opt(item: dict[str, Any], caps: dict[str, Any], *keys: str) -> bool | None:
    for k in keys:
        if k in item and item[k] is not None:
            return bool(item[k])
        if k in caps and caps[k] is not None:
            return bool(caps[k])
    return None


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

    def __init__(self, db: Database, vault: KeyVault, catalog: CatalogService, importer: ImporterService) -> None:
        self.db = db
        self.vault = vault
        self.catalog = catalog
        self.importer = importer

    def _decrypt_setting(self, key: str) -> str:
        enc = str(self.db.get_setting(key, "") or "").strip()
        if not enc:
            return ""
        try:
            return self.vault.decrypt(enc)
        except Exception:
            return ""

    def _resolve_and_persist_credentials(
        self,
        base_url: str,
        email: str,
        password: str,
        bearer_token: str,
    ) -> tuple[str, str, str, str]:
        raw_url = (base_url or "").strip().rstrip("/")
        if raw_url:
            resolved_url = _normalize_base_url(raw_url)
            self.db.set_setting("freellmapi_url", resolved_url)
        else:
            resolved_url = str(self.db.get_setting("freellmapi_url", "") or "").strip().rstrip("/")

        raw_email = (email or "").strip()
        if raw_email:
            self.db.set_setting("freellmapi_email", raw_email)
            resolved_email = raw_email
        else:
            resolved_email = str(self.db.get_setting("freellmapi_email", "") or "").strip()

        if password:
            self.db.set_setting("freellmapi_password_enc", self.vault.encrypt(password))
            resolved_password = password
        else:
            resolved_password = self._decrypt_setting("freellmapi_password_enc")

        raw_token = (bearer_token or "").strip()
        if raw_token:
            self.db.set_setting("freellmapi_api_key_enc", self.vault.encrypt(raw_token))
            resolved_token = raw_token
        else:
            resolved_token = self._decrypt_setting("freellmapi_api_key_enc").strip()

        return resolved_url, resolved_email, resolved_password, resolved_token

    async def preview_from_instance(
        self,
        base_url: str = "",
        *,
        email: str = "",
        password: str = "",
        bearer_token: str = "",
        exported_json: str = "",
        only_healthy: bool = True,
        import_profiles: bool = True,
        hide_china_gated: bool | None = None,
    ) -> dict[str, Any]:
        resolved_url, email, password, bearer_token = self._resolve_and_persist_credentials(
            base_url, email, password, bearer_token
        )
        root = _normalize_base_url(resolved_url or _FREELMMAPI_CANDIDATE_URLS[0])
        proxy_headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            proxy_headers["Authorization"] = f"Bearer {bearer_token}"
        admin_headers: dict[str, str] = dict(proxy_headers)

        warnings: list[str] = []
        provider_urls: dict[str, str] = {}
        server_keys: list[dict[str, Any]] = []
        detected_profiles: list[dict[str, Any]] = []
        keys_unauthorized = False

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
                            admin_headers["Authorization"] = f"Bearer {tok}"
                        else:
                            # Cookie-based session: drop proxy Bearer header so FreeLLMAPI uses session cookie cleanly
                            admin_headers.pop("Authorization", None)
                    else:
                        warnings.append(f"Login returned HTTP {resp.status_code}; continuing without session token")
                except Exception as exc:
                    warnings.append(f"Login failed: {exc}")

            # 1. Fetch provider baseUrl map so non-standard platforms (agnes, anyapi, etc.) resolve cleanly
            for ep in ("/api/keys/providers", "/api/providers"):
                try:
                    resp = await client.get(f"{root}{ep}", headers=admin_headers)
                    if resp.status_code == 200:
                        found = _extract_provider_urls(resp.json())
                        provider_urls.update(found)
                        if found:
                            break
                except Exception:
                    continue

            # 2. Fetch keys (try raw export endpoints with x-reauth-password first, then standard listing)
            export_headers = dict(admin_headers)
            if password:
                export_headers["x-reauth-password"] = password
            healthy_flag = "true" if only_healthy else "false"
            key_endpoints: list[tuple[str, dict[str, str]]] = [
                (f"/api/keys/export?format=json&healthy={healthy_flag}", export_headers),
                ("/api/keys/export?format=json", export_headers),
                ("/api/keys/export", export_headers),
                ("/api/export", admin_headers),
                ("/api/keys?includeRaw=true", admin_headers),
                ("/api/keys", admin_headers),
            ]
            for ep, ep_headers in key_endpoints:
                try:
                    resp = await client.get(f"{root}{ep}", headers=ep_headers)
                    if resp.status_code == 200:
                        extracted = _extract_keys_list(resp.json())
                        if extracted:
                            server_keys = extracted
                            break
                    elif resp.status_code in (401, 403):
                        keys_unauthorized = True
                except Exception:
                    continue

            if not server_keys and keys_unauthorized:
                if bearer_token.strip() and not (email.strip() and password):
                    warnings.append(
                        "FreeLLMAPI returned HTTP 401 on /api/keys. Your Proxy API Key works for /v1/models "
                        "(use '1-Click FreeLLMAPI Models'), but reading keys requires your FreeLLMAPI Admin Email + Password "
                        "(or pasting the Export JSON below)."
                    )
                else:
                    warnings.append(
                        "FreeLLMAPI returned HTTP 401/403 on /api/keys. Check your Admin Email + Password, "
                        "or paste your FreeLLMAPI Export JSON below."
                    )

            # 3. Detect auto:* virtual profiles from /v1/models and /api/client-profiles
            if import_profiles:
                existing_slugs = {r["slug"] for r in self.db.fetch_all("SELECT slug FROM pools")}
                seen_profiles: set[str] = set()
                try:
                    resp = await client.get(f"{root}/v1/models", headers=proxy_headers)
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

            if self.catalog.is_non_chat_platform(plat_low):
                continue

            resolved_base = (
                base
                or server_url_by_platform.get(plat_low)
                or provider_urls.get(plat_low)
                or self.catalog.resolve_compat_base_url(plat_low)
                or ""
            )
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

    async def sync_models_from_instance(
        self,
        base_url: str = "",
        *,
        email: str = "",
        password: str = "",
        bearer_token: str = "",
        include_profiles: bool = True,
        hide_china_gated: bool | None = None,
    ) -> dict[str, Any]:
        """1-click sync of all chat/vision/tool models and auto:* profiles from a running FreeLLMAPI instance."""
        hide_cn = (
            bool(self.db.get_setting("hide_china_gated", True))
            if hide_china_gated is None
            else hide_china_gated
        )

        saved_url, email, password, bearer_token = self._resolve_and_persist_credentials(
            base_url, email, password, bearer_token
        )
        if base_url.strip():
            candidates = [_normalize_base_url(base_url)]
        else:
            candidates = []
            for cand in (saved_url, *_FREELMMAPI_CANDIDATE_URLS):
                if cand and cand not in candidates:
                    candidates.append(cand)

        proxy_headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            proxy_headers["Authorization"] = f"Bearer {bearer_token}"
        admin_headers: dict[str, str] = dict(proxy_headers)

        warnings: list[str] = []
        auth_warnings: list[str] = []
        root = ""
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            for cand in candidates:
                for probe_ep in ("/v1/models", "/api/models", "/health"):
                    try:
                        resp = await client.get(f"{cand}{probe_ep}", headers=proxy_headers)
                        if resp.status_code < 500:
                            root = cand
                            break
                    except Exception:
                        continue
                if root:
                    break

            if not root:
                raise ValueError(
                    "Could not reach FreeLLMAPI at any candidate URL; enter its URL manually."
                )

            self.db.set_setting("freellmapi_url", root)

            if email.strip() and password:
                try:
                    resp = await client.post(
                        f"{root}/api/auth/login",
                        json={"email": email.strip(), "password": password},
                    )
                    if resp.status_code < 400:
                        data = resp.json() if resp.content else {}
                        tok = str(
                            data.get("token")
                            or data.get("accessToken")
                            or data.get("access_token")
                            or ""
                        ).strip()
                        if tok:
                            admin_headers["Authorization"] = f"Bearer {tok}"
                        else:
                            admin_headers.pop("Authorization", None)
                    else:
                        warnings.append(f"Login returned HTTP {resp.status_code}; continuing without session token")
                except Exception as exc:
                    warnings.append(f"Login failed: {exc}")

            provider_urls: dict[str, str] = {}
            for ep in ("/api/keys/providers", "/api/providers"):
                try:
                    resp = await client.get(f"{root}{ep}", headers=admin_headers)
                    if resp.status_code == 200:
                        found = _extract_provider_urls(resp.json())
                        provider_urls.update(found)
                        if found:
                            break
                except Exception:
                    continue

            raw_items: list[dict[str, Any]] = []
            detected_profiles: list[dict[str, Any]] = []
            seen_profiles: set[str] = set()
            existing_slugs = {r["slug"] for r in self.db.fetch_all("SELECT slug FROM pools")}

            for ep in ("/api/models", "/api/catalog", "/v1/models"):
                try:
                    ep_headers = proxy_headers if ep == "/v1/models" else admin_headers
                    resp = await client.get(f"{root}{ep}", headers=ep_headers)
                    if resp.status_code != 200:
                        if resp.status_code in (401, 403):
                            auth_warnings.append(f"{ep} returned HTTP {resp.status_code} (login or Bearer token may be needed)")
                        continue
                    payload = resp.json()
                    extracted = _extract_models_list(payload)
                    raw_items.extend(extracted)
                    if include_profiles and ep == "/v1/models":
                        for m in extracted:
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
                    warnings.append(f"Failed fetching {ep}: {exc}")

        if not raw_items and auth_warnings:
            warnings.extend(auth_warnings)

        merged: dict[tuple[str, str], dict[str, Any]] = {}
        skipped_china_gated = 0
        providers_matched: set[str] = set()

        for item in raw_items:
            resolved = _resolve_model_entry(item, self.catalog, provider_urls)
            if resolved is None:
                continue
            raw_plat, mid, display_name = resolved
            mid_low = mid.lower()
            if any(tok in mid_low for tok in _SKIP_NON_CHAT_TOKENS):
                continue

            if self.catalog.is_china_gated(raw_plat, provider_urls.get(raw_plat, "")):
                if hide_cn:
                    skipped_china_gated += 1
                    continue

            provider_id = self.catalog.resolve_provider_id(raw_plat) or "custom"
            meta = self.catalog.lookup_model_meta(provider_id, mid)
            caps = item.get("capabilities") if isinstance(item.get("capabilities"), dict) else {}

            ctx_raw = (
                item.get("context_window")
                or item.get("contextWindow")
                or item.get("context_length")
                or item.get("max_tokens")
                or meta.get("context_window")
                or 0
            )
            try:
                ctx = int(ctx_raw or 0)
            except (TypeError, ValueError):
                ctx = 0

            vision_opt = _extract_bool_opt(item, caps, "vision", "supports_vision", "supportsVision")
            tools_opt = _extract_bool_opt(item, caps, "tools", "supports_tools", "supportsTools", "function_calling")
            json_opt = _extract_bool_opt(item, caps, "json", "supports_json", "supportsJson")

            supports_vision = vision_opt if vision_opt is not None else bool(meta.get("supports_vision"))
            supports_tools = tools_opt if tools_opt is not None else bool(meta.get("supports_tools", True))
            supports_json = json_opt if json_opt is not None else bool(meta.get("supports_json", True))

            pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else None
            if provider_id == "openrouter":
                if pricing is not None:
                    try:
                        is_free = float(pricing.get("prompt", 1)) == 0.0 and float(pricing.get("completion", 1)) == 0.0
                    except (TypeError, ValueError):
                        is_free = mid_low.endswith(":free")
                else:
                    is_free = mid_low.endswith(":free")
                enabled = 1 if is_free else 0
            else:
                explicit_free = _extract_bool_opt(item, caps, "is_free", "free")
                if pricing is not None:
                    try:
                        is_free = float(pricing.get("prompt", 1)) == 0.0 and float(pricing.get("completion", 1)) == 0.0
                    except (TypeError, ValueError):
                        is_free = bool(meta.get("is_free") or mid_low.endswith(":free"))
                elif explicit_free is not None:
                    is_free = explicit_free
                else:
                    provider = self.catalog.get_provider(provider_id)
                    prov_free = (provider or {}).get("tier") in ("free_permanent", "free_trial", "local")
                    is_free = bool(meta.get("is_free") or prov_free or mid_low.endswith(":free"))
                enabled = 1

            key = (provider_id, mid)
            existing = merged.get(key)
            if existing is None:
                merged[key] = {
                    "provider_id": provider_id,
                    "model_id": mid,
                    "display_name": display_name,
                    "supports_vision": supports_vision,
                    "supports_tools": supports_tools,
                    "supports_json": supports_json,
                    "context_window": ctx,
                    "is_free": is_free,
                    "enabled": enabled,
                }
            else:
                if len(display_name) > len(existing["display_name"]):
                    existing["display_name"] = display_name
                existing["supports_vision"] = bool(existing["supports_vision"] or supports_vision)
                existing["supports_tools"] = bool(existing["supports_tools"] or supports_tools)
                existing["supports_json"] = bool(existing["supports_json"] or supports_json)
                if ctx > int(existing["context_window"]):
                    existing["context_window"] = ctx
                if provider_id == "openrouter":
                    # Keep stricter paid detection if pricing showed non-zero
                    if pricing is not None and not is_free:
                        existing["is_free"] = False
                        existing["enabled"] = 0
                else:
                    existing["is_free"] = bool(existing["is_free"] or is_free)

            providers_matched.add(provider_id)

        imported = 0
        updated = 0
        now = time.time()
        with self.db.transaction() as conn:
            for entry in merged.values():
                already = conn.execute(
                    "SELECT id FROM models WHERE provider_id = ? AND model_id = ?",
                    (entry["provider_id"], entry["model_id"]),
                ).fetchone()
                conn.execute(
                    """
                    INSERT INTO models (
                        provider_id, model_id, display_name,
                        supports_vision, supports_tools, supports_json,
                        context_window, is_free, enabled, source, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'freellmapi', ?)
                    ON CONFLICT(provider_id, model_id) DO UPDATE SET
                        display_name=excluded.display_name,
                        supports_vision=excluded.supports_vision,
                        supports_tools=excluded.supports_tools,
                        supports_json=excluded.supports_json,
                        context_window=CASE WHEN excluded.context_window > 0 THEN excluded.context_window ELSE models.context_window END,
                        is_free=excluded.is_free,
                        enabled=CASE WHEN excluded.provider_id = 'openrouter' AND excluded.is_free = 0 THEN 0 ELSE models.enabled END,
                        source='freellmapi',
                        updated_at=excluded.updated_at
                    """,
                    (
                        entry["provider_id"],
                        entry["model_id"],
                        entry["display_name"],
                        1 if entry["supports_vision"] else 0,
                        1 if entry["supports_tools"] else 0,
                        1 if entry["supports_json"] else 0,
                        int(entry["context_window"]),
                        1 if entry["is_free"] else 0,
                        int(entry["enabled"]),
                        now,
                    ),
                )
                if already:
                    updated += 1
                else:
                    imported += 1

        created_pools = 0
        if include_profiles:
            for prof in detected_profiles:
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

        return {
            "ok": True,
            "source_url": root,
            "imported": imported,
            "updated": updated,
            "total_models": imported + updated,
            "providers_matched": sorted(providers_matched),
            "created_pools": created_pools,
            "skipped_china_gated": skipped_china_gated,
            "warnings": warnings,
        }

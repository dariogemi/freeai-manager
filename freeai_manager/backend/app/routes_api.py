"""Management REST API endpoints for the Ingress UI and HACS integration."""

from __future__ import annotations

import base64
import json
import re
import secrets
import time
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from . import __version__
from .catalog_service import CatalogService
from .crypto import KeyVault, key_fingerprint, mask_key
from .db import Database
from .health import HealthChecker
from .importer import ImporterService
from .migrator_freellmapi import FreeLLMAPIMigrator
from .router_engine import RouterEngine, RoutingError, compute_feasibility_score
from .vision_service import VisionAlertsService, resize_snapshot_jpeg
from .web_search import WebSearchService
from .whatsapp_service import WhatsAppBridgeService
from .schemas import (
    AlertChannelCreate,
    AlertChannelUpdate,
    AnalyzeCameraRequest,
    AssistantCreate,
    AssistantUpdate,
    AutoSelectPoolRequest,
    CameraRuleCreate,
    CameraRuleUpdate,
    EncryptedExportRequest,
    EncryptedImportRequest,
    ImportCommitRequest,
    ImportRawRequest,
    ImportScanFolderRequest,
    KeyCreate,
    KeyUpdate,
    MigrateFreeLLMAPICommitRequest,
    MigrateFreeLLMAPIPreviewRequest,
    ModelDiscoverRequest,
    ModelUpdate,
    PlaygroundChatRequest,
    PoolCreate,
    PoolUpdate,
    SettingsUpdate,
    SyncFreeLLMAPIModelsRequest,
    VerifyModelsRequest,
    WebSearchTestRequest,
    WhatsAppInboundWebhook,
    WhatsAppTestRequest,
)

router = APIRouter(tags=["api"])
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_\-:]{0,63}$")


def _row_to_pool(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "slug": row["slug"],
        "name": row["name"],
        "description": row["description"],
        "strategy": row["strategy"],
        "require_vision": bool(row["require_vision"]),
        "require_tools": bool(row["require_tools"]),
        "require_json": bool(row["require_json"]),
        "free_only": bool(row["free_only"]),
        "min_context_tokens": int(row.get("min_context_tokens") or 0),
        "max_latency_ms": int(row.get("max_latency_ms") or 0),
        "only_verified": bool(row.get("only_verified") or 0),
        "min_success_rate": float(row.get("min_success_rate") or 0.0),
        "allowed_providers": json.loads(row.get("allowed_providers_json") or "[]"),
        "excluded_providers": json.loads(row.get("excluded_providers_json") or "[]"),
        "preferred_models": json.loads(row.get("preferred_models_json") or "[]"),
        "strict_models": bool(row.get("strict_models") or 0),
        "smart_prompt_routing": bool(row.get("smart_prompt_routing") or 0),
        "web_search_mode": str(row.get("web_search_mode") or "off"),
        "enabled": bool(row["enabled"]),
        "is_system": bool(row["is_system"]),
    }


def _row_to_assistant(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "slug": row["slug"],
        "name": row["name"],
        "description": row["description"],
        "model_target": row["model_target"],
        "system_prompt": row["system_prompt"],
        "temperature": float(row["temperature"]),
        "max_tokens": int(row["max_tokens"]),
        "expose_ha_tools": bool(row["expose_ha_tools"]),
        "allowed_areas": json.loads(row.get("allowed_areas_json") or "[]"),
        "memory_enabled": bool(row["memory_enabled"]),
        "web_search_mode": str(row.get("web_search_mode") or "auto"),
        "enabled": bool(row["enabled"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _public_key_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "provider_id": row["provider_id"],
        "label": row["label"],
        "key_masked": row["key_masked"],
        "base_url": row["base_url"],
        "status": row["status"],
        "cooldown_until": row["cooldown_until"],
        "error_count": row["error_count"],
        "last_error": row["last_error"],
        "last_ok_at": row["last_ok_at"],
        "last_checked_at": row["last_checked_at"],
        "latency_ema_ms": round(float(row.get("latency_ema_ms") or 0.0), 1),
        "requests_ok": row["requests_ok"],
        "requests_err": row["requests_err"],
        "tokens_in": row["tokens_in"],
        "tokens_out": row["tokens_out"],
        "enabled": bool(row["enabled"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/health")
async def health_check(request: Request) -> dict[str, Any]:
    db: Database = request.app.state.db
    health: HealthChecker = request.app.state.health
    counts = db.fetch_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN enabled = 1 AND status = 'healthy' THEN 1 ELSE 0 END) AS healthy,
               SUM(CASE WHEN enabled = 1 AND status = 'cooldown' THEN 1 ELSE 0 END) AS cooldown,
               SUM(CASE WHEN enabled = 1 AND status = 'error' THEN 1 ELSE 0 END) AS errors
        FROM api_keys
        """
    ) or {}
    return {
        "status": "ok",
        "version": __version__,
        "keys": {
            "total": int(counts.get("total") or 0),
            "active": int(counts.get("active") or 0),
            "healthy": int(counts.get("healthy") or 0),
            "cooldown": int(counts.get("cooldown") or 0),
            "errors": int(counts.get("errors") or 0),
        },
        "probe_queue": health.queue_size,
    }


@router.get("/api/dashboard")
async def get_dashboard(request: Request) -> dict[str, Any]:
    db: Database = request.app.state.db
    catalog: CatalogService = request.app.state.catalog
    health: HealthChecker = request.app.state.health
    since_24h = time.time() - 86400

    key_stats = db.fetch_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN enabled = 1 AND status = 'healthy' THEN 1 ELSE 0 END) AS healthy,
               SUM(CASE WHEN enabled = 1 AND status = 'pending' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN enabled = 1 AND status = 'cooldown' THEN 1 ELSE 0 END) AS cooldown,
               SUM(CASE WHEN enabled = 1 AND status = 'error' THEN 1 ELSE 0 END) AS errors,
               SUM(tokens_in) AS total_tokens_in,
               SUM(tokens_out) AS total_tokens_out
        FROM api_keys
        """
    ) or {}
    log_stats = db.fetch_one(
        """
        SELECT COUNT(*) AS requests_24h,
               SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) AS ok_24h,
               SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END) AS err_24h,
               AVG(CASE WHEN status_code = 200 AND latency_ms > 0 THEN latency_ms END) AS avg_latency_ms,
               SUM(tokens_in + tokens_out) AS tokens_24h
        FROM request_logs
        WHERE created_at >= ?
        """,
        (since_24h,),
    ) or {}
    model_count = (db.fetch_one("SELECT COUNT(*) AS c FROM models WHERE enabled = 1") or {}).get("c", 0)
    asst_count = (db.fetch_one("SELECT COUNT(*) AS c FROM assistants WHERE enabled = 1") or {}).get("c", 0)
    recent_logs = db.fetch_all(
        """
        SELECT id, request_id, created_at, requested_model, resolved_provider,
               resolved_model, key_id, status_code, latency_ms, tokens_in, tokens_out,
               error_message, failover_attempts
        FROM request_logs
        ORDER BY created_at DESC
        LIMIT 25
        """
    )
    provider_breakdown = db.fetch_all(
        """
        SELECT provider_id,
               COUNT(*) AS total,
               SUM(CASE WHEN enabled = 1 AND status = 'healthy' THEN 1 ELSE 0 END) AS healthy,
               SUM(CASE WHEN enabled = 1 AND status = 'cooldown' THEN 1 ELSE 0 END) AS cooldown,
               SUM(CASE WHEN enabled = 1 AND status = 'error' THEN 1 ELSE 0 END) AS errors,
               AVG(CASE WHEN latency_ema_ms > 0 THEN latency_ema_ms END) AS avg_latency_ms
        FROM api_keys
        GROUP BY provider_id
        ORDER BY healthy DESC, total DESC
        """
    )
    for row in provider_breakdown:
        p = catalog.get_provider(row["provider_id"])
        row["provider_name"] = p["name"] if p else row["provider_id"]
        row["avg_latency_ms"] = round(float(row.get("avg_latency_ms") or 0.0), 1)

    return {
        "version": __version__,
        "catalog_version": catalog.version,
        "probe_queue": health.queue_size,
        "keys": {
            "total": int(key_stats.get("total") or 0),
            "active": int(key_stats.get("active") or 0),
            "healthy": int(key_stats.get("healthy") or 0),
            "pending": int(key_stats.get("pending") or 0),
            "cooldown": int(key_stats.get("cooldown") or 0),
            "errors": int(key_stats.get("errors") or 0),
            "total_tokens_in": int(key_stats.get("total_tokens_in") or 0),
            "total_tokens_out": int(key_stats.get("total_tokens_out") or 0),
        },
        "traffic_24h": {
            "requests": int(log_stats.get("requests_24h") or 0),
            "ok": int(log_stats.get("ok_24h") or 0),
            "errors": int(log_stats.get("err_24h") or 0),
            "avg_latency_ms": round(float(log_stats.get("avg_latency_ms") or 0.0), 1),
            "tokens": int(log_stats.get("tokens_24h") or 0),
        },
        "models_enabled": int(model_count or 0),
        "assistants_enabled": int(asst_count or 0),
        "provider_breakdown": provider_breakdown,
        "recent_logs": recent_logs,
    }


@router.get("/api/catalog")
async def get_catalog(
    request: Request,
    category: str = Query(default=""),
    hide_china_gated: bool | None = Query(default=None),
) -> dict[str, Any]:
    catalog: CatalogService = request.app.state.catalog
    return catalog.list_providers(hide_china_gated=hide_china_gated, category=category)


@router.post("/api/catalog/sync")
async def sync_catalog(request: Request) -> dict[str, Any]:
    catalog: CatalogService = request.app.state.catalog
    return await catalog.sync_remote_catalog()


@router.get("/api/keys")
async def list_keys(request: Request, provider_id: str = Query(default="")) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    if provider_id:
        rows = db.fetch_all("SELECT * FROM api_keys WHERE provider_id = ? ORDER BY id DESC", (provider_id,))
    else:
        rows = db.fetch_all("SELECT * FROM api_keys ORDER BY provider_id ASC, id DESC")
    return [_public_key_row(r) for r in rows]


@router.post("/api/keys", status_code=201)
async def create_key(request: Request, body: KeyCreate) -> dict[str, Any]:
    db: Database = request.app.state.db
    vault: KeyVault = request.app.state.vault
    catalog: CatalogService = request.app.state.catalog
    health: HealthChecker = request.app.state.health

    resolved = catalog.resolve_provider_id(body.provider_id)
    if not resolved:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {body.provider_id}")
    hide_china = bool(db.get_setting("hide_china_gated", True))
    if hide_china and catalog.is_china_gated(resolved, body.base_url):
        raise HTTPException(status_code=400, detail="Provider is blocked by anti-China filter")

    provider_info = catalog.get_provider(resolved) or {}
    is_local = provider_info.get("onboarding") == "local"
    raw_key = body.key.strip()
    effective_url = catalog.get_effective_base_url(resolved, body.base_url)

    if not raw_key and not is_local:
        raise HTTPException(status_code=400, detail="API key is required for this provider")
    if resolved == "custom" and not effective_url:
        raise HTTPException(status_code=400, detail="Custom provider requires base_url")

    fp = key_fingerprint(resolved, raw_key, effective_url)
    if db.fetch_one("SELECT id FROM api_keys WHERE fingerprint = ?", (fp,)):
        raise HTTPException(status_code=409, detail="This API key is already configured")

    now = time.time()
    key_id = db.execute(
        """
        INSERT INTO api_keys (
            provider_id, label, encrypted_key, key_masked, fingerprint,
            base_url, status, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (
            resolved,
            body.label.strip(),
            vault.encrypt(raw_key),
            mask_key(raw_key),
            fp,
            effective_url,
            1 if body.enabled else 0,
            now,
            now,
        ),
    )
    if body.enabled:
        health.enqueue(key_id)
    row = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (key_id,))
    return _public_key_row(row) if row else {}


@router.patch("/api/keys/{key_id}")
async def update_key(request: Request, key_id: int, body: KeyUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    vault: KeyVault = request.app.state.vault
    catalog: CatalogService = request.app.state.catalog
    row = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (key_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Key not found")

    label = body.label.strip() if body.label is not None else row["label"]
    base_url = catalog.get_effective_base_url(row["provider_id"], body.base_url if body.base_url is not None else row["base_url"])
    enabled = row["enabled"] if body.enabled is None else (1 if body.enabled else 0)
    encrypted_key = row["encrypted_key"]
    key_masked = row["key_masked"]
    fingerprint = row["fingerprint"]
    status = row["status"]

    if body.key is not None:
        raw_key = body.key.strip()
        encrypted_key = vault.encrypt(raw_key)
        key_masked = mask_key(raw_key)
        fingerprint = key_fingerprint(row["provider_id"], raw_key, base_url)
        status = "pending"
    elif base_url != row["base_url"]:
        raw_key = vault.decrypt(row["encrypted_key"])
        fingerprint = key_fingerprint(row["provider_id"], raw_key, base_url)

    if not enabled:
        status = "disabled"
    elif status == "disabled":
        status = "pending"

    try:
        db.execute(
            """
            UPDATE api_keys
            SET label = ?, base_url = ?, enabled = ?, encrypted_key = ?,
                key_masked = ?, fingerprint = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (label, base_url, enabled, encrypted_key, key_masked, fingerprint, status, time.time(), key_id),
        )
    except Exception as exc:
        raise HTTPException(status_code=409, detail=f"Could not update key (possible duplicate): {exc}")
    updated = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (key_id,))
    return _public_key_row(updated) if updated else {}


@router.delete("/api/keys/{key_id}")
async def delete_key(request: Request, key_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    if not db.fetch_one("SELECT id FROM api_keys WHERE id = ?", (key_id,)):
        raise HTTPException(status_code=404, detail="Key not found")
    db.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
    return {"deleted": True, "id": key_id}


@router.post("/api/keys/{key_id}/test")
async def test_key(request: Request, key_id: int) -> dict[str, Any]:
    health: HealthChecker = request.app.state.health
    return await health.probe_key(key_id)


@router.post("/api/import/preview")
async def import_preview_raw(request: Request, body: ImportRawRequest) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    return importer.preview_sources(
        [(body.filename or "paste.txt", body.content)],
        default_provider=body.default_provider,
        hide_china_gated=body.hide_china_gated,
    )


@router.post("/api/import/preview-files")
async def import_preview_files(
    request: Request,
    files: list[UploadFile] = File(...),
    default_provider: str = Form(default=""),
    hide_china_gated: bool | None = Form(default=None),
) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    sources: list[tuple[str, str]] = []
    for f in files:
        content_bytes = await f.read(5 * 1024 * 1024 + 1)
        if len(content_bytes) > 5 * 1024 * 1024:
            continue
        sources.append((f.filename or "upload.txt", content_bytes.decode("utf-8", errors="replace")))
    return importer.preview_sources(
        sources,
        default_provider=default_provider,
        hide_china_gated=hide_china_gated,
    )


@router.post("/api/import/scan-folder")
async def import_scan_folder(request: Request, body: ImportScanFolderRequest) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    try:
        return importer.scan_share_folder(
            subdir=body.subdir,
            default_provider=body.default_provider,
            hide_china_gated=body.hide_china_gated,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/import/commit")
async def import_commit(request: Request, body: ImportCommitRequest) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    try:
        return importer.commit_import(
            preview_token=body.preview_token,
            direct_items=[i.model_dump() for i in body.items],
            provider_overrides=body.provider_overrides,
            include_china_gated=body.include_china_gated,
            delete_scanned_files=body.delete_scanned_files,
            validate_after_import=body.validate_after_import,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/export/freellmapi")
async def export_freellmapi(request: Request) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    return importer.export_freellmapi_json()


@router.post("/api/export/encrypted")
async def export_encrypted(request: Request, body: EncryptedExportRequest) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    try:
        return importer.export_encrypted_backup(body.passphrase)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/import/encrypted")
async def import_encrypted(request: Request, body: EncryptedImportRequest) -> dict[str, Any]:
    importer: ImporterService = request.app.state.importer
    try:
        return importer.import_encrypted_backup(body.backup, body.passphrase)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to decrypt or import backup: {exc}")


@router.get("/api/pools")
async def list_pools(request: Request) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    rows = db.fetch_all("SELECT * FROM pools ORDER BY is_system DESC, slug ASC")
    return [_row_to_pool(r) for r in rows]


@router.post("/api/pools", status_code=201)
async def create_pool(request: Request, body: PoolCreate) -> dict[str, Any]:
    db: Database = request.app.state.db
    slug = body.slug.strip().lower()
    if not slug.startswith("auto:"):
        slug = f"auto:{slug}"
    if not _SLUG_RE.match(slug):
        raise HTTPException(status_code=400, detail="Invalid pool slug")
    if db.fetch_one("SELECT id FROM pools WHERE slug = ?", (slug,)):
        raise HTTPException(status_code=409, detail="Pool slug already exists")
    pid = db.execute(
        """
        INSERT INTO pools (
            slug, name, description, strategy, require_vision, require_tools,
            require_json, free_only, min_context_tokens, max_latency_ms,
            only_verified, min_success_rate, allowed_providers_json,
            excluded_providers_json, preferred_models_json, strict_models,
            smart_prompt_routing, web_search_mode, enabled, is_system
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            slug,
            body.name.strip(),
            body.description.strip(),
            body.strategy,
            1 if body.require_vision else 0,
            1 if body.require_tools else 0,
            1 if body.require_json else 0,
            1 if body.free_only else 0,
            body.min_context_tokens,
            body.max_latency_ms,
            1 if body.only_verified else 0,
            body.min_success_rate,
            json.dumps(body.allowed_providers),
            json.dumps(body.excluded_providers),
            json.dumps(body.preferred_models),
            1 if body.strict_models else 0,
            1 if body.smart_prompt_routing else 0,
            body.web_search_mode,
            1 if body.enabled else 0,
        ),
    )
    row = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pid,))
    return _row_to_pool(row) if row else {}


@router.patch("/api/pools/{pool_id}")
async def update_pool(request: Request, pool_id: int, body: PoolUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Pool not found")
    db.execute(
        """
        UPDATE pools
        SET name = ?, description = ?, strategy = ?, require_vision = ?, require_tools = ?,
            require_json = ?, free_only = ?, min_context_tokens = ?, max_latency_ms = ?,
            only_verified = ?, min_success_rate = ?, allowed_providers_json = ?,
            excluded_providers_json = ?, preferred_models_json = ?, strict_models = ?,
            smart_prompt_routing = ?, web_search_mode = ?, enabled = ?
        WHERE id = ?
        """,
        (
            body.name.strip() if body.name is not None else row["name"],
            body.description.strip() if body.description is not None else row["description"],
            body.strategy if body.strategy is not None else row["strategy"],
            int(body.require_vision) if body.require_vision is not None else row["require_vision"],
            int(body.require_tools) if body.require_tools is not None else row["require_tools"],
            int(body.require_json) if body.require_json is not None else row["require_json"],
            int(body.free_only) if body.free_only is not None else row["free_only"],
            body.min_context_tokens if body.min_context_tokens is not None else int(row.get("min_context_tokens") or 0),
            body.max_latency_ms if body.max_latency_ms is not None else int(row.get("max_latency_ms") or 0),
            int(body.only_verified) if body.only_verified is not None else int(row.get("only_verified") or 0),
            body.min_success_rate if body.min_success_rate is not None else float(row.get("min_success_rate") or 0.0),
            json.dumps(body.allowed_providers) if body.allowed_providers is not None else row["allowed_providers_json"],
            json.dumps(body.excluded_providers) if body.excluded_providers is not None else (row.get("excluded_providers_json") or "[]"),
            json.dumps(body.preferred_models) if body.preferred_models is not None else row["preferred_models_json"],
            int(body.strict_models) if body.strict_models is not None else int(row.get("strict_models") or 0),
            int(body.smart_prompt_routing) if body.smart_prompt_routing is not None else int(row.get("smart_prompt_routing") or 0),
            body.web_search_mode if body.web_search_mode is not None else str(row.get("web_search_mode") or "off"),
            int(body.enabled) if body.enabled is not None else row["enabled"],
            pool_id,
        ),
    )
    updated = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
    return _row_to_pool(updated) if updated else {}


@router.get("/api/pools/{pool_id}/candidates")
async def get_pool_candidates(request: Request, pool_id: int, limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    db: Database = request.app.state.db
    engine: RouterEngine = request.app.state.router_engine
    row = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Pool not found")
    candidates = engine.get_candidates(row["slug"])
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for c in candidates:
        full_id = f"{c.provider_id}/{c.model_id}"
        if full_id in seen:
            continue
        seen.add(full_id)
        total = c.ok_count + c.err_count
        items.append(
            {
                "full_id": full_id,
                "provider_id": c.provider_id,
                "model_id": c.model_id,
                "context_window": c.context_window,
                "is_free": c.is_free,
                "health_status": c.health_status,
                "key_status": c.status,
                "ok_count": c.ok_count,
                "err_count": c.err_count,
                "success_rate": round(c.ok_count / total, 2) if total > 0 else None,
                "latency_ms": round(c.model_latency_ms if c.model_latency_ms > 0 else c.latency_ema_ms, 1),
                "feasibility_score": c.feasibility_score,
            }
        )
        if len(items) >= limit:
            break
    return {"pool_id": pool_id, "slug": row["slug"], "total_matching": len(seen), "candidates": items}


@router.post("/api/pools/{pool_id}/auto-select")
async def auto_select_pool(request: Request, pool_id: int, body: AutoSelectPoolRequest) -> dict[str, Any]:
    engine: RouterEngine = request.app.state.router_engine
    db: Database = request.app.state.db
    try:
        res = engine.auto_select_pool_models(
            pool_id,
            max_models=body.max_models,
            max_per_provider=body.max_per_provider,
            lock_strict=body.lock_strict,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    row = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
    return {**res, "pool": _row_to_pool(row) if row else None}


@router.delete("/api/pools/{pool_id}")
async def delete_pool(request: Request, pool_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Pool not found")
    if row.get("is_system"):
        raise HTTPException(status_code=400, detail="System pools cannot be deleted")
    db.execute("DELETE FROM pools WHERE id = ?", (pool_id,))
    return {"deleted": True, "id": pool_id}


@router.get("/api/models")
async def list_models_mgmt(
    request: Request,
    provider_id: str = Query(default=""),
    vision_only: bool = Query(default=False),
    tools_only: bool = Query(default=False),
    free_only: bool = Query(default=False),
    min_context: int = Query(default=0, ge=0),
    health_status: str = Query(default=""),
    search: str = Query(default=""),
) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    clauses: list[str] = []
    params: list[Any] = []
    if provider_id:
        clauses.append("provider_id = ?")
        params.append(provider_id)
    if vision_only:
        clauses.append("supports_vision = 1")
    if tools_only:
        clauses.append("supports_tools = 1")
    if free_only:
        clauses.append("is_free = 1")
    if min_context > 0:
        clauses.append("context_window >= ?")
        params.append(min_context)
    if health_status:
        clauses.append("health_status = ?")
        params.append(health_status)
    if search.strip():
        clauses.append("(lower(model_id) LIKE ? OR lower(display_name) LIKE ? OR lower(provider_id) LIKE ?)")
        like = f"%{search.strip().lower()}%"
        params.extend([like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.fetch_all(f"SELECT * FROM models {where} ORDER BY provider_id, is_free DESC, model_id", tuple(params))

    key_rows = db.fetch_all("SELECT provider_id, latency_ema_ms, status FROM api_keys WHERE enabled = 1")
    key_by_prov: dict[str, dict[str, Any]] = {}
    for k in key_rows:
        pid = k["provider_id"]
        if pid not in key_by_prov or (key_by_prov[pid]["status"] != "healthy" and k["status"] == "healthy"):
            key_by_prov[pid] = k

    for r in rows:
        r["supports_vision"] = bool(r["supports_vision"])
        r["supports_tools"] = bool(r["supports_tools"])
        r["supports_json"] = bool(r["supports_json"])
        r["is_free"] = bool(r["is_free"])
        r["enabled"] = bool(r["enabled"])
        r["health_status"] = str(r.get("health_status") or "unknown")
        ok_c = int(r.get("ok_count") or 0)
        err_c = int(r.get("err_count") or 0)
        r["ok_count"] = ok_c
        r["err_count"] = err_c
        r["avg_latency_ms"] = round(float(r.get("avg_latency_ms") or 0.0), 1)
        r["last_error"] = str(r.get("last_error") or "")
        r["quarantined_until"] = float(r.get("quarantined_until") or 0.0)
        r["success_rate"] = round(ok_c / (ok_c + err_c), 2) if (ok_c + err_c) > 0 else None
        r["feasibility_score"] = compute_feasibility_score(r, key_by_prov.get(r["provider_id"]))
    return rows


@router.patch("/api/models/{model_pk}")
async def update_model(request: Request, model_pk: int, body: ModelUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM models WHERE id = ?", (model_pk,))
    if not row:
        raise HTTPException(status_code=404, detail="Model not found")
    health_status = str(row.get("health_status") or "unknown")
    err_count = int(row.get("err_count") or 0)
    last_error = str(row.get("last_error") or "")
    quarantined_until = float(row.get("quarantined_until") or 0.0)
    if body.reset_health:
        health_status = "unknown"
        err_count = 0
        last_error = ""
        quarantined_until = 0.0
    db.execute(
        """
        UPDATE models
        SET enabled = ?, supports_vision = ?, supports_tools = ?, supports_json = ?, is_free = ?,
            health_status = ?, err_count = ?, last_error = ?, quarantined_until = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            int(body.enabled) if body.enabled is not None else row["enabled"],
            int(body.supports_vision) if body.supports_vision is not None else row["supports_vision"],
            int(body.supports_tools) if body.supports_tools is not None else row["supports_tools"],
            int(body.supports_json) if body.supports_json is not None else row["supports_json"],
            int(body.is_free) if body.is_free is not None else row["is_free"],
            health_status,
            err_count,
            last_error,
            quarantined_until,
            time.time(),
            model_pk,
        ),
    )
    updated = db.fetch_one("SELECT * FROM models WHERE id = ?", (model_pk,))
    if updated:
        for f in ("supports_vision", "supports_tools", "supports_json", "is_free", "enabled"):
            updated[f] = bool(updated[f])
    return updated or {}


@router.post("/api/models/verify-batch")
async def verify_models_batch(request: Request, body: VerifyModelsRequest) -> dict[str, Any]:
    engine: RouterEngine = request.app.state.router_engine
    return await engine.verify_models_batch(limit=body.limit, provider_id=body.provider_id)


@router.post("/api/models/discover")
async def discover_models(request: Request, body: ModelDiscoverRequest) -> dict[str, Any]:
    db: Database = request.app.state.db
    catalog: CatalogService = request.app.state.catalog
    if body.key_id:
        row = db.fetch_one("SELECT * FROM api_keys WHERE id = ?", (body.key_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Key not found")
        return await catalog.discover_models_for_key(row)

    # One enabled key per provider
    if body.provider_id:
        keys = db.fetch_all(
            "SELECT * FROM api_keys WHERE provider_id = ? AND enabled = 1 ORDER BY status='healthy' DESC, id LIMIT 1",
            (body.provider_id,),
        )
    else:
        keys = db.fetch_all(
            """
            SELECT * FROM api_keys
            WHERE enabled = 1
            GROUP BY provider_id
            """
        )
    results = []
    for k in keys:
        try:
            results.append(await catalog.discover_models_for_key(k))
        except Exception as exc:
            results.append({"ok": False, "provider_id": k["provider_id"], "count": 0, "error": str(exc)})
    return {"results": results, "total_discovered": sum(int(r.get("count", 0)) for r in results)}


@router.get("/api/assistants")
async def list_assistants(request: Request) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    return [_row_to_assistant(r) for r in db.fetch_all("SELECT * FROM assistants ORDER BY id ASC")]


@router.post("/api/assistants", status_code=201)
async def create_assistant(request: Request, body: AssistantCreate) -> dict[str, Any]:
    db: Database = request.app.state.db
    slug = body.slug.strip().lower().replace(" ", "_")
    if not _SLUG_RE.match(slug):
        raise HTTPException(status_code=400, detail="Invalid assistant slug (use lowercase letters, numbers, _ or -)")
    if db.fetch_one("SELECT id FROM assistants WHERE slug = ?", (slug,)):
        raise HTTPException(status_code=409, detail="Assistant slug already exists")
    now = time.time()
    aid = db.execute(
        """
        INSERT INTO assistants (
            slug, name, description, model_target, system_prompt,
            temperature, max_tokens, expose_ha_tools, allowed_areas_json,
            memory_enabled, web_search_mode, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            slug,
            body.name.strip(),
            body.description.strip(),
            body.model_target.strip(),
            body.system_prompt,
            body.temperature,
            body.max_tokens,
            1 if body.expose_ha_tools else 0,
            json.dumps(body.allowed_areas),
            1 if body.memory_enabled else 0,
            body.web_search_mode,
            1 if body.enabled else 0,
            now,
            now,
        ),
    )
    row = db.fetch_one("SELECT * FROM assistants WHERE id = ?", (aid,))
    return _row_to_assistant(row) if row else {}


@router.patch("/api/assistants/{assistant_id}")
async def update_assistant(request: Request, assistant_id: int, body: AssistantUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM assistants WHERE id = ?", (assistant_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Assistant not found")
    db.execute(
        """
        UPDATE assistants
        SET name = ?, description = ?, model_target = ?, system_prompt = ?,
            temperature = ?, max_tokens = ?, expose_ha_tools = ?, allowed_areas_json = ?,
            memory_enabled = ?, web_search_mode = ?, enabled = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            body.name.strip() if body.name is not None else row["name"],
            body.description.strip() if body.description is not None else row["description"],
            body.model_target.strip() if body.model_target is not None else row["model_target"],
            body.system_prompt if body.system_prompt is not None else row["system_prompt"],
            body.temperature if body.temperature is not None else row["temperature"],
            body.max_tokens if body.max_tokens is not None else row["max_tokens"],
            int(body.expose_ha_tools) if body.expose_ha_tools is not None else row["expose_ha_tools"],
            json.dumps(body.allowed_areas) if body.allowed_areas is not None else row["allowed_areas_json"],
            int(body.memory_enabled) if body.memory_enabled is not None else row["memory_enabled"],
            body.web_search_mode if body.web_search_mode is not None else str(row.get("web_search_mode") or "auto"),
            int(body.enabled) if body.enabled is not None else row["enabled"],
            time.time(),
            assistant_id,
        ),
    )
    updated = db.fetch_one("SELECT * FROM assistants WHERE id = ?", (assistant_id,))
    return _row_to_assistant(updated) if updated else {}


@router.delete("/api/assistants/{assistant_id}")
async def delete_assistant(request: Request, assistant_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    if not db.fetch_one("SELECT id FROM assistants WHERE id = ?", (assistant_id,)):
        raise HTTPException(status_code=404, detail="Assistant not found")
    db.execute("DELETE FROM assistants WHERE id = ?", (assistant_id,))
    return {"deleted": True, "id": assistant_id}


def _normalize_playground_image_url(image_data_url: str, max_width: int = 1280) -> str:
    """Downscale oversized base64 images so upstream free vision APIs accept them cleanly."""
    url = (image_data_url or "").strip()
    if not url.startswith("data:image/") or ";base64," not in url:
        return url
    # Only re-encode large payloads (> ~350 KB decoded) to preserve small valid inputs as-is
    if len(url) <= 480_000:
        return url
    try:
        _, b64_part = url.split(";base64,", 1)
        raw_bytes = base64.b64decode(b64_part)
        jpeg_bytes = resize_snapshot_jpeg(raw_bytes, max_width=max_width, quality=82)
        return f"data:image/jpeg;base64,{base64.b64encode(jpeg_bytes).decode('ascii')}"
    except Exception:
        return url


@router.post("/api/playground/chat")
async def playground_chat(request: Request, body: PlaygroundChatRequest) -> dict[str, Any]:
    engine: RouterEngine = request.app.state.router_engine
    db: Database = request.app.state.db
    messages: list[dict[str, Any]] = [m.model_dump() for m in body.messages]
    if body.image_data_url and messages:
        max_w = int(db.get_setting("snapshot_max_width", 1024) or 1024)
        normalized_img = _normalize_playground_image_url(body.image_data_url, max_width=max(1024, max_w))
        last = messages[-1]
        if last.get("role") == "user" and isinstance(last.get("content"), str):
            last["content"] = [
                {"type": "text", "text": last["content"]},
                {"type": "image_url", "image_url": {"url": normalized_img}},
            ]
    req: dict[str, Any] = {
        "model": body.model,
        "messages": messages,
        "max_tokens": body.max_tokens,
    }
    if body.temperature is not None:
        req["temperature"] = body.temperature
    if body.web_search is not None:
        req["web_search"] = body.web_search
    try:
        res = await engine.chat_completion(req)
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    choice = (res.payload.get("choices") or [{}])[0]
    reply = (choice.get("message") or {}).get("content") or ""
    return {
        "reply": reply,
        "meta": {
            "provider_id": res.provider_id,
            "model_id": res.model_id,
            "key_id": res.key_id,
            "key_label": res.key_label,
            "latency_ms": round(res.latency_ms, 1),
            "attempts": res.attempts,
            "category": res.category,
            "web_search_used": res.web_search_used,
            "web_sources": res.web_sources or [],
            "usage": res.payload.get("usage", {}),
        },
    }


@router.post("/api/migrate/freellmapi/preview")
async def migrate_freellmapi_preview(request: Request, body: MigrateFreeLLMAPIPreviewRequest) -> dict[str, Any]:
    migrator: FreeLLMAPIMigrator = request.app.state.migrator
    try:
        return await migrator.preview_from_instance(
            body.base_url,
            email=body.email,
            password=body.password,
            bearer_token=body.bearer_token,
            exported_json=body.exported_json,
            only_healthy=body.only_healthy,
            import_profiles=body.import_profiles,
            hide_china_gated=body.hide_china_gated,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/migrate/freellmapi/commit")
async def migrate_freellmapi_commit(request: Request, body: MigrateFreeLLMAPICommitRequest) -> dict[str, Any]:
    migrator: FreeLLMAPIMigrator = request.app.state.migrator
    try:
        return migrator.commit_migration(
            preview_token=body.preview_token,
            provider_overrides=body.provider_overrides,
            include_china_gated=body.include_china_gated,
            validate_after_import=body.validate_after_import,
            create_profiles=body.create_profiles,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/migrate/freellmapi/sync-models")
async def migrate_freellmapi_sync_models(request: Request, body: SyncFreeLLMAPIModelsRequest) -> dict[str, Any]:
    migrator: FreeLLMAPIMigrator = request.app.state.migrator
    try:
        return await migrator.sync_models_from_instance(
            body.base_url,
            email=body.email,
            password=body.password,
            bearer_token=body.bearer_token,
            include_profiles=body.include_profiles,
            hide_china_gated=body.hide_china_gated,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/web-search/test")
async def test_web_search(request: Request, body: WebSearchTestRequest) -> dict[str, Any]:
    ws: WebSearchService = request.app.state.web_search
    started = time.perf_counter()
    results = await ws.search(
        body.query,
        engine_override=body.engine or "",
        max_results_override=body.max_results,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {
        "query": body.query,
        "engine": body.engine or request.app.state.db.get_setting("web_search_engine", "duckduckgo"),
        "latency_ms": round(elapsed_ms, 1),
        "count": len(results),
        "results": results,
    }


@router.get("/api/bandit/stats")
async def get_bandit_stats(request: Request) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    rows = db.fetch_all(
        "SELECT * FROM model_bandit_stats ORDER BY category ASC, (reward_sum / MAX(pulls, 1)) DESC LIMIT 100"
    )
    for r in rows:
        pulls = int(r["pulls"] or 0)
        r["mean_reward"] = round(float(r["reward_sum"]) / pulls, 3) if pulls > 0 else 0.0
        r["latency_ema_ms"] = round(float(r["latency_ema_ms"] or 0.0), 1)
    return rows


@router.get("/api/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    db: Database = request.app.state.db
    settings = db.get_all_settings()
    enc_ws_key = str(settings.pop("web_search_api_key_enc", "") or "")
    enc_wa_key = str(settings.pop("whatsapp_api_key_enc", "") or "")
    enc_fl_pw = str(settings.pop("freellmapi_password_enc", "") or "")
    enc_fl_key = str(settings.pop("freellmapi_api_key_enc", "") or "")
    settings["web_search_api_key_set"] = bool(enc_ws_key)
    settings["whatsapp_api_key_set"] = bool(enc_wa_key)
    settings["freellmapi_password_set"] = bool(enc_fl_pw)
    settings["freellmapi_api_key_set"] = bool(enc_fl_key)
    settings["share_import_dir"] = str(request.app.state.settings.share_import_dir)
    settings["catalog_version"] = request.app.state.catalog.version
    settings["version"] = __version__
    return settings


@router.patch("/api/settings")
async def update_settings(request: Request, body: SettingsUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    vault: KeyVault = request.app.state.vault
    updates = body.model_dump(exclude_none=True)
    if "web_search_api_key" in updates:
        raw_ws = str(updates.pop("web_search_api_key") or "").strip()
        db.set_setting("web_search_api_key_enc", vault.encrypt(raw_ws) if raw_ws else "")
    if "whatsapp_api_key" in updates:
        raw_wa = str(updates.pop("whatsapp_api_key") or "").strip()
        db.set_setting("whatsapp_api_key_enc", vault.encrypt(raw_wa) if raw_wa else "")
    if "freellmapi_password" in updates:
        raw_fpw = str(updates.pop("freellmapi_password") or "")
        db.set_setting("freellmapi_password_enc", vault.encrypt(raw_fpw) if raw_fpw else "")
    if "freellmapi_api_key" in updates:
        raw_fkey = str(updates.pop("freellmapi_api_key") or "").strip()
        db.set_setting("freellmapi_api_key_enc", vault.encrypt(raw_fkey) if raw_fkey else "")
    for k, v in updates.items():
        db.set_setting(k, v)
    return await get_settings(request)


def _row_to_camera_rule(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "source_type": str(row.get("source_type") or "frigate"),
        "camera_entity": row["camera_entity"],
        "frigate_camera": str(row.get("frigate_camera") or ""),
        "frigate_label": str(row.get("frigate_label") or ""),
        "frigate_zone": str(row.get("frigate_zone") or ""),
        "prompt": str(row.get("prompt") or ""),
        "pool_slug": str(row.get("pool_slug") or "auto:vision"),
        "min_severity": str(row.get("min_severity") or "medium"),
        "cooldown_sec": int(row.get("cooldown_sec") or 60),
        "schedule_start": str(row.get("schedule_start") or ""),
        "schedule_end": str(row.get("schedule_end") or ""),
        "alert_channel_ids": json.loads(row.get("alert_channel_ids_json") or "[]"),
        "last_triggered_at": float(row.get("last_triggered_at") or 0.0),
        "enabled": bool(row.get("enabled", 1)),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_alert_channel(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "channel_type": row["channel_type"],
        "config": json.loads(row.get("config_json") or "{}"),
        "enabled": bool(row.get("enabled", 1)),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("/api/vision/cameras")
async def list_vision_cameras(request: Request) -> dict[str, Any]:
    vision: VisionAlertsService = request.app.state.vision
    ha_cams = await vision.list_ha_cameras()
    frigate_info = await vision.test_frigate()
    return {
        "ha_cameras": ha_cams,
        "frigate": frigate_info,
    }


@router.post("/api/vision/frigate/test")
async def test_frigate_connection(request: Request) -> dict[str, Any]:
    vision: VisionAlertsService = request.app.state.vision
    body = await request.json() if (await request.body()) else {}
    return await vision.test_frigate(str(body.get("frigate_url") or ""))


@router.get("/api/vision/rules")
async def list_camera_rules(request: Request) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    return [_row_to_camera_rule(r) for r in db.fetch_all("SELECT * FROM camera_rules ORDER BY id DESC")]


@router.post("/api/vision/rules", status_code=201)
async def create_camera_rule(request: Request, body: CameraRuleCreate) -> dict[str, Any]:
    db: Database = request.app.state.db
    now = time.time()
    rid = db.execute(
        """
        INSERT INTO camera_rules (
            name, source_type, camera_entity, frigate_camera, frigate_label, frigate_zone,
            prompt, pool_slug, min_severity, cooldown_sec, schedule_start, schedule_end,
            alert_channel_ids_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            body.name.strip(),
            body.source_type,
            body.camera_entity.strip(),
            body.frigate_camera.strip(),
            body.frigate_label.strip().lower(),
            body.frigate_zone.strip().lower(),
            body.prompt.strip(),
            body.pool_slug.strip() or "auto:vision",
            body.min_severity,
            body.cooldown_sec,
            body.schedule_start.strip(),
            body.schedule_end.strip(),
            json.dumps(body.alert_channel_ids),
            1 if body.enabled else 0,
            now,
            now,
        ),
    )
    row = db.fetch_one("SELECT * FROM camera_rules WHERE id = ?", (rid,))
    return _row_to_camera_rule(row) if row else {}


@router.patch("/api/vision/rules/{rule_id}")
async def update_camera_rule(request: Request, rule_id: int, body: CameraRuleUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM camera_rules WHERE id = ?", (rule_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Camera rule not found")
    db.execute(
        """
        UPDATE camera_rules
        SET name = ?, source_type = ?, camera_entity = ?, frigate_camera = ?, frigate_label = ?,
            frigate_zone = ?, prompt = ?, pool_slug = ?, min_severity = ?, cooldown_sec = ?,
            schedule_start = ?, schedule_end = ?, alert_channel_ids_json = ?, enabled = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            body.name.strip() if body.name is not None else row["name"],
            body.source_type if body.source_type is not None else str(row.get("source_type") or "frigate"),
            body.camera_entity.strip() if body.camera_entity is not None else row["camera_entity"],
            body.frigate_camera.strip() if body.frigate_camera is not None else str(row.get("frigate_camera") or ""),
            body.frigate_label.strip().lower() if body.frigate_label is not None else str(row.get("frigate_label") or ""),
            body.frigate_zone.strip().lower() if body.frigate_zone is not None else str(row.get("frigate_zone") or ""),
            body.prompt.strip() if body.prompt is not None else str(row.get("prompt") or ""),
            body.pool_slug.strip() if body.pool_slug is not None else str(row.get("pool_slug") or "auto:vision"),
            body.min_severity if body.min_severity is not None else str(row.get("min_severity") or "medium"),
            body.cooldown_sec if body.cooldown_sec is not None else int(row.get("cooldown_sec") or 60),
            body.schedule_start.strip() if body.schedule_start is not None else str(row.get("schedule_start") or ""),
            body.schedule_end.strip() if body.schedule_end is not None else str(row.get("schedule_end") or ""),
            json.dumps(body.alert_channel_ids) if body.alert_channel_ids is not None else (row.get("alert_channel_ids_json") or "[]"),
            int(body.enabled) if body.enabled is not None else row["enabled"],
            time.time(),
            rule_id,
        ),
    )
    updated = db.fetch_one("SELECT * FROM camera_rules WHERE id = ?", (rule_id,))
    return _row_to_camera_rule(updated) if updated else {}


@router.delete("/api/vision/rules/{rule_id}")
async def delete_camera_rule(request: Request, rule_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    if not db.fetch_one("SELECT id FROM camera_rules WHERE id = ?", (rule_id,)):
        raise HTTPException(status_code=404, detail="Camera rule not found")
    db.execute("DELETE FROM camera_rules WHERE id = ?", (rule_id,))
    return {"deleted": True, "id": rule_id}


@router.post("/api/vision/rules/{rule_id}/run")
async def run_camera_rule_now(request: Request, rule_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    vision: VisionAlertsService = request.app.state.vision
    row = db.fetch_one("SELECT * FROM camera_rules WHERE id = ?", (rule_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Camera rule not found")
    source_type = str(row.get("source_type") or "frigate")
    cam_ref = str(row.get("frigate_camera") or row["camera_entity"])
    try:
        raw_bytes = await vision.fetch_camera_snapshot(source_type, cam_ref)
        return await vision.analyze_snapshot(
            raw_bytes,
            camera_name=cam_ref,
            source_type=source_type,
            prompt=str(row.get("prompt") or ""),
            pool_slug=str(row.get("pool_slug") or "auto:vision"),
            label=str(row.get("frigate_label") or ""),
            rule_id=rule_id,
            min_severity=str(row.get("min_severity") or "medium"),
            alert_channel_ids=json.loads(row.get("alert_channel_ids_json") or "[]"),
            force_alert=True,
        )
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Snapshot/analysis failed: {exc}")


@router.post("/api/vision/analyze")
async def analyze_camera_on_demand(request: Request, body: AnalyzeCameraRequest) -> dict[str, Any]:
    vision: VisionAlertsService = request.app.state.vision
    try:
        if body.source_type == "upload" or body.image_data_url:
            raw_url = body.image_data_url.strip()
            if not raw_url:
                raise HTTPException(status_code=400, detail="image_data_url is required for upload mode")
            b64 = raw_url.split(",", 1)[1] if "," in raw_url else raw_url
            raw_bytes = base64.b64decode(b64)
            cam_name = body.camera_ref or "uploaded_image"
        else:
            if not body.camera_ref.strip():
                raise HTTPException(status_code=400, detail="camera_ref is required")
            raw_bytes = await vision.fetch_camera_snapshot(body.source_type, body.camera_ref.strip(), body.frigate_event_id)
            cam_name = body.camera_ref.strip()

        return await vision.analyze_snapshot(
            raw_bytes,
            camera_name=cam_name,
            source_type=body.source_type,
            prompt=body.prompt,
            pool_slug=body.pool_slug,
            frigate_event_id=body.frigate_event_id,
            min_severity=body.min_severity,
            alert_channel_ids=body.alert_channel_ids,
            force_alert=body.force_alert,
        )
    except HTTPException:
        raise
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Vision analysis failed: {exc}")


@router.get("/api/vision/timeline")
async def list_vision_timeline(
    request: Request,
    camera: str = Query(default=""),
    severity: str = Query(default=""),
    alerts_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    clauses: list[str] = []
    params: list[Any] = []
    if camera:
        clauses.append("camera_name = ?")
        params.append(camera)
    if severity:
        clauses.append("severity = ?")
        params.append(severity)
    if alerts_only:
        clauses.append("(should_alert = 1 OR alert_sent = 1)")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    rows = db.fetch_all(f"SELECT * FROM vision_events {where} ORDER BY created_at DESC LIMIT ?", tuple(params))
    for r in rows:
        r["should_alert"] = bool(r.get("should_alert"))
        r["alert_sent"] = bool(r.get("alert_sent"))
        r["objects"] = json.loads(r.get("objects_json") or "[]")
    return rows


@router.delete("/api/vision/timeline/{event_id}")
async def delete_vision_event(request: Request, event_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    vision: VisionAlertsService = request.app.state.vision
    row = db.fetch_one("SELECT snapshot_filename FROM vision_events WHERE id = ?", (event_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Event not found")
    fname = str(row.get("snapshot_filename") or "")
    if fname:
        try:
            p = vision.resolve_snapshot_path(fname)
            if p.is_file():
                p.unlink()
        except Exception:
            pass
    db.execute("DELETE FROM vision_events WHERE id = ?", (event_id,))
    return {"deleted": True, "id": event_id}


@router.get("/api/vision/snapshots/{filename}")
async def serve_snapshot(request: Request, filename: str):
    vision: VisionAlertsService = request.app.state.vision
    try:
        path = vision.resolve_snapshot_path(filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/api/alerts/channels")
async def list_alert_channels(request: Request) -> list[dict[str, Any]]:
    db: Database = request.app.state.db
    return [_row_to_alert_channel(r) for r in db.fetch_all("SELECT * FROM alert_channels ORDER BY id DESC")]


@router.post("/api/alerts/channels", status_code=201)
async def create_alert_channel(request: Request, body: AlertChannelCreate) -> dict[str, Any]:
    db: Database = request.app.state.db
    now = time.time()
    cid = db.execute(
        """
        INSERT INTO alert_channels (name, channel_type, config_json, enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (body.name.strip(), body.channel_type, json.dumps(body.config), 1 if body.enabled else 0, now, now),
    )
    row = db.fetch_one("SELECT * FROM alert_channels WHERE id = ?", (cid,))
    return _row_to_alert_channel(row) if row else {}


@router.patch("/api/alerts/channels/{channel_id}")
async def update_alert_channel(request: Request, channel_id: int, body: AlertChannelUpdate) -> dict[str, Any]:
    db: Database = request.app.state.db
    row = db.fetch_one("SELECT * FROM alert_channels WHERE id = ?", (channel_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Alert channel not found")
    db.execute(
        """
        UPDATE alert_channels
        SET name = ?, channel_type = ?, config_json = ?, enabled = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            body.name.strip() if body.name is not None else row["name"],
            body.channel_type if body.channel_type is not None else row["channel_type"],
            json.dumps(body.config) if body.config is not None else (row.get("config_json") or "{}"),
            int(body.enabled) if body.enabled is not None else row["enabled"],
            time.time(),
            channel_id,
        ),
    )
    updated = db.fetch_one("SELECT * FROM alert_channels WHERE id = ?", (channel_id,))
    return _row_to_alert_channel(updated) if updated else {}


@router.delete("/api/alerts/channels/{channel_id}")
async def delete_alert_channel(request: Request, channel_id: int) -> dict[str, Any]:
    db: Database = request.app.state.db
    if not db.fetch_one("SELECT id FROM alert_channels WHERE id = ?", (channel_id,)):
        raise HTTPException(status_code=404, detail="Alert channel not found")
    db.execute("DELETE FROM alert_channels WHERE id = ?", (channel_id,))
    return {"deleted": True, "id": channel_id}


@router.post("/api/alerts/channels/{channel_id}/test")
async def test_alert_channel(request: Request, channel_id: int) -> dict[str, Any]:
    vision: VisionAlertsService = request.app.state.vision
    results = await vision.dispatch_alerts(
        channel_ids=[channel_id],
        title="FreeAI Manager Test Alert",
        message="This alert channel is connected and working properly.",
        severity="low",
    )
    if not results:
        raise HTTPException(status_code=404, detail="Alert channel not found or disabled")
    return results[0]


@router.post("/api/whatsapp/test")
async def test_whatsapp_bridge(request: Request, body: WhatsAppTestRequest) -> dict[str, Any]:
    wa: WhatsAppBridgeService = request.app.state.whatsapp
    return await wa.test_connection(
        url_override=body.bridge_url,
        api_key_override=body.api_key,
        account_override=body.account_id,
    )


@router.get("/api/whatsapp/targets")
async def list_whatsapp_targets(request: Request) -> dict[str, Any]:
    wa: WhatsAppBridgeService = request.app.state.whatsapp
    return await wa.list_targets()


@router.post("/api/whatsapp/inbound")
async def whatsapp_inbound_webhook(request: Request, body: WhatsAppInboundWebhook) -> dict[str, Any]:
    wa: WhatsAppBridgeService = request.app.state.whatsapp
    return await wa.handle_inbound_event(
        body.model_dump(exclude={"dry_run", "force_enable"}),
        dry_run=body.dry_run,
        force_enable=body.force_enable,
    )


@router.post("/api/settings/generate-gateway-key")
async def generate_gateway_key(request: Request) -> dict[str, Any]:
    db: Database = request.app.state.db
    new_key = f"fam_{secrets.token_urlsafe(24)}"
    db.set_setting("gateway_api_key", new_key)
    return {"gateway_api_key": new_key}


@router.get("/api/ha/bootstrap")
async def ha_bootstrap(request: Request) -> dict[str, Any]:
    """Compact bootstrap payload polled by the Home Assistant HACS integration."""
    db: Database = request.app.state.db
    since_24h = time.time() - 86400
    counts = db.fetch_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN enabled = 1 AND status = 'healthy' THEN 1 ELSE 0 END) AS healthy,
               SUM(CASE WHEN enabled = 1 AND status = 'cooldown' THEN 1 ELSE 0 END) AS cooldown,
               SUM(CASE WHEN enabled = 1 AND status = 'error' THEN 1 ELSE 0 END) AS errors
        FROM api_keys
        """
    ) or {}
    traffic = db.fetch_one(
        """
        SELECT COUNT(*) AS requests_24h,
               AVG(CASE WHEN status_code = 200 AND latency_ms > 0 THEN latency_ms END) AS avg_latency_ms
        FROM request_logs
        WHERE created_at >= ?
        """,
        (since_24h,),
    ) or {}
    pools = [_row_to_pool(r) for r in db.fetch_all("SELECT * FROM pools WHERE enabled = 1 ORDER BY is_system DESC, slug ASC")]
    assistants = [_row_to_assistant(r) for r in db.fetch_all("SELECT * FROM assistants WHERE enabled = 1 ORDER BY id ASC")]
    return {
        "version": __version__,
        "status": "ok",
        "metrics": {
            "active_keys": int(counts.get("active") or 0),
            "healthy_keys": int(counts.get("healthy") or 0),
            "cooldown_keys": int(counts.get("cooldown") or 0),
            "error_keys": int(counts.get("errors") or 0),
            "requests_24h": int(traffic.get("requests_24h") or 0),
            "avg_latency_ms": round(float(traffic.get("avg_latency_ms") or 0.0), 1),
        },
        "pools": pools,
        "assistants": assistants,
    }

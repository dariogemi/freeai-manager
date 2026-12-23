"""FastAPI application entrypoint for FreeAI Manager."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .catalog_service import CatalogService
from .config import Settings, load_settings
from .crypto import KeyVault
from .db import Database
from .health import HealthChecker
from .importer import ImporterService
from .migrator_freellmapi import FreeLLMAPIMigrator
from .router_engine import RouterEngine
from .routes_api import router as api_router
from .routes_proxy import router as proxy_router
from .vision_service import VisionAlertsService
from .web_search import WebSearchService
from .whatsapp_service import WhatsAppBridgeService


_NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


def create_app(settings: Settings | None = None, *, enable_background_workers: bool = True) -> FastAPI:
    cfg = settings or load_settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("freeai_manager")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        db = Database(cfg.db_path)
        db.seed_defaults(
            hide_china_gated=cfg.default_hide_china_gated,
            retention_days=cfg.default_retention_days,
            gateway_api_key=cfg.default_gateway_api_key,
        )
        db.prune_old_logs()

        vault = KeyVault(cfg.master_key_path, env_key=cfg.encryption_key)
        catalog = CatalogService(cfg, db, vault)
        health = HealthChecker(db, catalog, max_concurrency=cfg.max_probe_concurrency)
        importer = ImporterService(db, vault, catalog, health, cfg.share_import_dir)
        migrator = FreeLLMAPIMigrator(db, vault, catalog, importer)
        web_search = WebSearchService(db, vault)
        router_engine = RouterEngine(
            db,
            vault,
            catalog,
            health,
            web_search=web_search,
            max_failover_attempts=cfg.max_failover_attempts,
        )
        whatsapp = WhatsAppBridgeService(db, vault, router_engine)
        vision = VisionAlertsService(
            db,
            router_engine,
            whatsapp,
            cfg.data_dir / "snapshots",
            max_concurrent_vision=int(db.get_setting("max_concurrent_vision", 2) or 2),
        )

        app.state.settings = cfg
        app.state.db = db
        app.state.vault = vault
        app.state.catalog = catalog
        app.state.health = health
        app.state.importer = importer
        app.state.migrator = migrator
        app.state.web_search = web_search
        app.state.router_engine = router_engine
        app.state.whatsapp = whatsapp
        app.state.vision = vision

        if cfg.config_path or cfg.config_json:
            res = importer.apply_declarative_config(
                config_path=cfg.config_path,
                config_json=cfg.config_json,
            )
            logger.info("Declarative config applied: imported=%s skipped=%s", res.get("imported"), res.get("skipped"))

        if enable_background_workers:
            await health.start()
            await vision.start()
            await whatsapp.start()

        try:
            yield
        finally:
            if enable_background_workers:
                await whatsapp.stop()
                await vision.stop()
                await health.stop()
            db.close()

    app = FastAPI(
        title="FreeAI Manager",
        version=__version__,
        description="Unified multi-provider AI gateway & Home Assistant manager with bulk key import and anti-China filtering.",
        lifespan=lifespan,
    )

    app.include_router(api_router)
    app.include_router(proxy_router)

    static_dir: Path = cfg.static_dir
    if static_dir.exists() and (static_dir / "index.html").exists():
        assets_dir = static_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        async def serve_index() -> FileResponse:
            return FileResponse(static_dir / "index.html", headers=_NO_CACHE_HEADERS)

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            if full_path.startswith(("api/", "v1/")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (static_dir / full_path).resolve()
            try:
                candidate.relative_to(static_dir.resolve())
                if candidate.is_file():
                    return FileResponse(candidate)
            except ValueError:
                pass
            return FileResponse(static_dir / "index.html", headers=_NO_CACHE_HEADERS)
    else:
        @app.get("/", include_in_schema=False)
        async def serve_fallback() -> dict[str, str]:
            return {
                "service": "FreeAI Manager",
                "version": __version__,
                "status": "ok",
                "ui": "Frontend build not found. Build freeai_manager/frontend to serve Ingress UI.",
            }

    return app


app = create_app()

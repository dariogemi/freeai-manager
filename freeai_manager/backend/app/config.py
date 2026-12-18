"""Runtime configuration for FreeAI Manager backend."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _read_ha_options(options_path: Path) -> dict:
    if not options_path.exists():
        return {}
    try:
        return json.loads(options_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


@dataclass(slots=True)
class Settings:
    data_dir: Path
    share_import_dir: Path
    catalog_path: Path
    static_dir: Path
    remote_catalog_url: str = ""
    models_dev_url: str = "https://models.dev/api.json"
    port: int = 8099
    log_level: str = "info"
    encryption_key: str = ""
    config_path: str = ""
    config_json: str = ""
    default_hide_china_gated: bool = True
    default_retention_days: int = 14
    default_gateway_api_key: str = ""
    probe_rate_per_provider_sec: float = 1.0
    max_probe_concurrency: int = 3
    max_failover_attempts: int = 10
    ha_options: dict = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "freeai_manager.db"

    @property
    def master_key_path(self) -> Path:
        return self.data_dir / ".master.key"

    @property
    def catalog_cache_path(self) -> Path:
        return self.data_dir / "catalog_cache.json"

    @property
    def models_dev_cache_path(self) -> Path:
        return self.data_dir / "models_dev_cache.json"


def _default_catalog_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[3] / "catalog" / "providers.json",
        here.parents[2] / "catalog" / "providers.json",
        Path("/app/catalog/providers.json"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _default_static_dir() -> Path:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "frontend" / "dist",
        here.parents[1] / "static",
        Path("/app/static"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def load_settings() -> Settings:
    data_dir = Path(os.getenv("DATA_DIR", "/data" if Path("/data").exists() else "./data")).resolve()
    options = _read_ha_options(data_dir / "options.json")

    share_import_dir = Path(
        os.getenv("SHARE_IMPORT_DIR", "/share/freeai_manager/import")
    ).resolve()

    catalog_path_env = os.getenv("CATALOG_PATH")
    catalog_path = Path(catalog_path_env).resolve() if catalog_path_env else _default_catalog_path()

    static_dir_env = os.getenv("STATIC_DIR")
    static_dir = Path(static_dir_env).resolve() if static_dir_env else _default_static_dir()

    return Settings(
        data_dir=data_dir,
        share_import_dir=share_import_dir,
        catalog_path=catalog_path,
        static_dir=static_dir,
        remote_catalog_url=os.getenv(
            "REMOTE_CATALOG_URL",
            str(options.get("remote_catalog_url", "") or ""),
        ).strip(),
        models_dev_url=os.getenv("MODELS_DEV_URL", "https://models.dev/api.json").strip(),
        port=int(os.getenv("PORT", "8099")),
        log_level=str(os.getenv("LOG_LEVEL", options.get("log_level", "info"))).lower(),
        encryption_key=os.getenv("FREEAI_ENCRYPTION_KEY", "").strip(),
        config_path=os.getenv(
            "FREEAI_CONFIG_PATH",
            str(options.get("import_config_path", "") or ""),
        ).strip(),
        config_json=os.getenv("FREEAI_CONFIG_JSON", "").strip(),
        default_hide_china_gated=bool(options.get("hide_china_gated", True)),
        default_retention_days=int(options.get("retention_days", 14)),
        default_gateway_api_key=str(
            os.getenv("FREEAI_GATEWAY_API_KEY", options.get("gateway_api_key", "")) or ""
        ).strip(),
        probe_rate_per_provider_sec=float(os.getenv("PROBE_RATE_PER_PROVIDER_SEC", "1.0")),
        max_probe_concurrency=int(os.getenv("MAX_PROBE_CONCURRENCY", "3")),
        max_failover_attempts=int(os.getenv("MAX_FAILOVER_ATTEMPTS", "10")),
        ha_options=options,
    )

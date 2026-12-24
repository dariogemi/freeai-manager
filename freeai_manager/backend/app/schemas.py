"""Pydantic v2 schemas for FreeAI Manager API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

StrategyType = Literal["balanced", "fastest", "smartest", "most_reliable", "round_robin"]
WebSearchModeType = Literal["off", "auto", "always"]
WebSearchEngineType = Literal["duckduckgo", "searxng", "brave", "tavily"]


class KeyCreate(BaseModel):
    provider_id: str
    key: str = ""
    label: str = ""
    base_url: str = ""
    enabled: bool = True


class KeyUpdate(BaseModel):
    label: str | None = None
    base_url: str | None = None
    enabled: bool | None = None
    key: str | None = None


class ImportRawRequest(BaseModel):
    content: str
    default_provider: str = ""
    filename: str = "paste.txt"
    hide_china_gated: bool | None = None


class ImportScanFolderRequest(BaseModel):
    subdir: str = ""
    default_provider: str = ""
    hide_china_gated: bool | None = None


class ImportCommitItem(BaseModel):
    provider_id: str
    key: str = ""
    label: str = ""
    base_url: str = ""


class ImportCommitRequest(BaseModel):
    preview_token: str = ""
    items: list[ImportCommitItem] = Field(default_factory=list)
    provider_overrides: dict[str, str] = Field(default_factory=dict)
    include_china_gated: bool = False
    delete_scanned_files: bool = False
    validate_after_import: bool = True


class EncryptedExportRequest(BaseModel):
    passphrase: str = Field(..., min_length=8)


class EncryptedImportRequest(BaseModel):
    backup: dict[str, Any]
    passphrase: str


class PoolCreate(BaseModel):
    slug: str
    name: str
    description: str = ""
    strategy: StrategyType = "balanced"
    require_vision: bool = False
    require_tools: bool = False
    require_json: bool = False
    free_only: bool = False
    min_context_tokens: int = Field(default=0, ge=0)
    max_latency_ms: int = Field(default=0, ge=0)
    only_verified: bool = False
    min_success_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    allowed_providers: list[str] = Field(default_factory=list)
    excluded_providers: list[str] = Field(default_factory=list)
    preferred_models: list[str] = Field(default_factory=list)
    strict_models: bool = False
    smart_prompt_routing: bool = False
    web_search_mode: WebSearchModeType = "off"
    enabled: bool = True


class PoolUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    strategy: StrategyType | None = None
    require_vision: bool | None = None
    require_tools: bool | None = None
    require_json: bool | None = None
    free_only: bool | None = None
    min_context_tokens: int | None = Field(default=None, ge=0)
    max_latency_ms: int | None = Field(default=None, ge=0)
    only_verified: bool | None = None
    min_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    allowed_providers: list[str] | None = None
    excluded_providers: list[str] | None = None
    preferred_models: list[str] | None = None
    strict_models: bool | None = None
    smart_prompt_routing: bool | None = None
    web_search_mode: WebSearchModeType | None = None
    enabled: bool | None = None


class ModelUpdate(BaseModel):
    enabled: bool | None = None
    supports_vision: bool | None = None
    supports_tools: bool | None = None
    supports_json: bool | None = None
    is_free: bool | None = None
    reset_health: bool | None = None


class VerifyModelsRequest(BaseModel):
    limit: int = Field(default=12, ge=1, le=50)
    provider_id: str = ""


class AutoSelectPoolRequest(BaseModel):
    max_models: int = Field(default=6, ge=1, le=30)
    max_per_provider: int = Field(default=2, ge=1, le=10)
    lock_strict: bool = False


class ModelDiscoverRequest(BaseModel):
    provider_id: str = ""
    key_id: int | None = None


class AssistantCreate(BaseModel):
    slug: str
    name: str
    description: str = ""
    model_target: str = "auto:assist_fast"
    system_prompt: str = ""
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=16, le=32768)
    expose_ha_tools: bool = True
    allowed_areas: list[str] = Field(default_factory=list)
    memory_enabled: bool = False
    web_search_mode: WebSearchModeType = "auto"
    enabled: bool = True


class AssistantUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    model_target: str | None = None
    system_prompt: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=16, le=32768)
    expose_ha_tools: bool | None = None
    allowed_areas: list[str] | None = None
    memory_enabled: bool | None = None
    web_search_mode: WebSearchModeType | None = None
    enabled: bool | None = None


class PlaygroundMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str | list[dict[str, Any]]


class PlaygroundChatRequest(BaseModel):
    model: str = "auto"
    messages: list[PlaygroundMessage]
    image_data_url: str = ""
    web_search: WebSearchModeType | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=16, le=8192)


class MigrateFreeLLMAPIPreviewRequest(BaseModel):
    base_url: str
    email: str = ""
    password: str = ""
    bearer_token: str = ""
    exported_json: str = ""
    only_healthy: bool = True
    import_profiles: bool = True
    hide_china_gated: bool | None = None


class MigrateFreeLLMAPICommitRequest(BaseModel):
    preview_token: str
    provider_overrides: dict[str, str] = Field(default_factory=dict)
    include_china_gated: bool = False
    validate_after_import: bool = True
    create_profiles: list[dict[str, Any]] = Field(default_factory=list)


class SyncFreeLLMAPIModelsRequest(BaseModel):
    base_url: str = ""
    email: str = ""
    password: str = ""
    bearer_token: str = ""
    include_profiles: bool = True
    hide_china_gated: bool | None = None


class WebSearchTestRequest(BaseModel):
    query: str
    engine: WebSearchEngineType | None = None
    max_results: int | None = Field(default=None, ge=1, le=10)


CameraSourceType = Literal["frigate", "ha_camera"]
SeverityType = Literal["low", "medium", "high"]
AlertChannelType = Literal["whatsapp", "ha_notify", "webhook"]


class CameraRuleCreate(BaseModel):
    name: str
    source_type: CameraSourceType = "frigate"
    camera_entity: str = ""
    frigate_camera: str = ""
    frigate_label: str = ""
    frigate_zone: str = ""
    prompt: str = ""
    pool_slug: str = "auto:vision"
    min_severity: SeverityType = "medium"
    cooldown_sec: int = Field(default=60, ge=0, le=86400)
    schedule_start: str = ""
    schedule_end: str = ""
    alert_channel_ids: list[int] = Field(default_factory=list)
    enabled: bool = True


class CameraRuleUpdate(BaseModel):
    name: str | None = None
    source_type: CameraSourceType | None = None
    camera_entity: str | None = None
    frigate_camera: str | None = None
    frigate_label: str | None = None
    frigate_zone: str | None = None
    prompt: str | None = None
    pool_slug: str | None = None
    min_severity: SeverityType | None = None
    cooldown_sec: int | None = Field(default=None, ge=0, le=86400)
    schedule_start: str | None = None
    schedule_end: str | None = None
    alert_channel_ids: list[int] | None = None
    enabled: bool | None = None


class AnalyzeCameraRequest(BaseModel):
    source_type: Literal["frigate", "ha_camera", "upload"] = "ha_camera"
    camera_ref: str = ""
    frigate_event_id: str = ""
    image_data_url: str = ""
    prompt: str = ""
    pool_slug: str = "auto:vision"
    min_severity: SeverityType = "low"
    alert_channel_ids: list[int] = Field(default_factory=list)
    force_alert: bool = False


class AlertChannelCreate(BaseModel):
    name: str
    channel_type: AlertChannelType
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class AlertChannelUpdate(BaseModel):
    name: str | None = None
    channel_type: AlertChannelType | None = None
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class WhatsAppTestRequest(BaseModel):
    bridge_url: str = ""
    api_key: str = ""
    account_id: str = ""


class WhatsAppInboundWebhook(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str = ""
    data: dict[str, Any] | None = None
    sender: str = ""
    chat_jid: str = ""
    message: str = ""
    body: str = ""
    message_id: str = ""
    has_media: bool = False
    media_mimetype: str = ""
    media_id: str = ""
    media_base64: str = ""
    from_me: bool = False
    dry_run: bool = False
    force_enable: bool = False


class SettingsUpdate(BaseModel):
    hide_china_gated: bool | None = None
    retention_days: int | None = Field(default=None, ge=1, le=365)
    max_log_rows: int | None = Field(default=None, ge=500, le=500000)
    gateway_api_key: str | None = None
    probe_rate_per_provider_sec: float | None = Field(default=None, ge=0.2, le=30.0)
    max_concurrent_vision: int | None = Field(default=None, ge=1, le=8)
    routing_strategy: StrategyType | None = None
    web_search_engine: WebSearchEngineType | None = None
    web_search_searxng_url: str | None = None
    web_search_api_key: str | None = None
    web_search_max_results: int | None = Field(default=None, ge=1, le=10)
    frigate_url: str | None = None
    frigate_poll_enabled: bool | None = None
    frigate_poll_interval_sec: int | None = Field(default=None, ge=5, le=300)
    ha_base_url: str | None = None
    freellmapi_url: str | None = None
    freellmapi_email: str | None = None
    freellmapi_password: str | None = None
    freellmapi_api_key: str | None = None
    whatsapp_bridge_url: str | None = None
    whatsapp_api_key: str | None = None
    whatsapp_account_id: str | None = None
    whatsapp_bot_enabled: bool | None = None
    whatsapp_bot_assistant_slug: str | None = None
    whatsapp_bot_allowed_senders: list[str] | None = None
    whatsapp_bot_prefix: str | None = None
    snapshot_max_width: int | None = Field(default=None, ge=320, le=1920)
    snapshot_max_files: int | None = Field(default=None, ge=20, le=5000)

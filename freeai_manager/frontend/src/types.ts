export type Lang = 'en' | 'es';

export interface ProviderCapabilities {
  vision: boolean;
  tools: boolean;
  json_mode: boolean;
  embeddings: boolean;
  stt: boolean;
  tts: boolean;
}

export interface ProviderInfo {
  id: string;
  aliases: string[];
  name: string;
  tier: 'free_permanent' | 'free_trial' | 'paid' | 'local';
  onboarding: 'global_easy' | 'global_card_or_paid' | 'local' | 'china_gated';
  requires_card: boolean;
  auth_methods: string[];
  region_restrictions: string[];
  api_key_url: string;
  docs_url: string;
  base_url: string;
  protocol: string;
  key_prefixes: string[];
  capabilities: ProviderCapabilities;
  default_rpm: number;
  default_rpd: number;
  notes: string;
  key_counts: {
    total: number;
    healthy: number;
    cooldown: number;
    errors: number;
  };
}

export interface CatalogResponse {
  version: string;
  updated_at: string;
  hide_china_gated: boolean;
  china_hidden_count: number;
  providers: ProviderInfo[];
}

export interface ApiKeyRow {
  id: number;
  provider_id: string;
  label: string;
  key_masked: string;
  base_url: string;
  status: 'pending' | 'healthy' | 'cooldown' | 'error' | 'disabled';
  cooldown_until: number;
  error_count: number;
  last_error: string;
  last_ok_at: number;
  last_checked_at: number;
  latency_ema_ms: number;
  requests_ok: number;
  requests_err: number;
  tokens_in: number;
  tokens_out: number;
  enabled: boolean;
  created_at: number;
}

export interface Pool {
  id: number;
  slug: string;
  name: string;
  description: string;
  strategy: 'balanced' | 'fastest' | 'smartest' | 'most_reliable' | 'round_robin';
  require_vision: boolean;
  require_tools: boolean;
  require_json: boolean;
  free_only: boolean;
  min_context_tokens: number;
  max_latency_ms: number;
  only_verified: boolean;
  min_success_rate: number;
  allowed_providers: string[];
  excluded_providers: string[];
  preferred_models: string[];
  strict_models: boolean;
  smart_prompt_routing: boolean;
  web_search_mode: 'off' | 'auto' | 'always';
  enabled: boolean;
  is_system: boolean;
}

export interface PoolCandidate {
  full_id: string;
  provider_id: string;
  model_id: string;
  context_window: number;
  is_free: boolean;
  health_status: 'unknown' | 'verified' | 'degraded' | 'quarantined';
  key_status: string;
  ok_count: number;
  err_count: number;
  success_rate: number | null;
  latency_ms: number;
  feasibility_score: number;
}

export interface ModelRow {
  id: number;
  provider_id: string;
  model_id: string;
  display_name: string;
  supports_vision: boolean;
  supports_tools: boolean;
  supports_json: boolean;
  context_window: number;
  is_free: boolean;
  enabled: boolean;
  source: string;
  health_status: 'unknown' | 'verified' | 'degraded' | 'quarantined';
  ok_count: number;
  err_count: number;
  avg_latency_ms: number;
  last_error: string;
  quarantined_until: number;
  success_rate: number | null;
  feasibility_score: number;
}

export interface Assistant {
  id: number;
  slug: string;
  name: string;
  description: string;
  model_target: string;
  system_prompt: string;
  temperature: number;
  max_tokens: number;
  expose_ha_tools: boolean;
  allowed_areas: string[];
  memory_enabled: boolean;
  web_search_mode: 'off' | 'auto' | 'always';
  enabled: boolean;
}

export interface DashboardData {
  version: string;
  catalog_version: string;
  probe_queue: number;
  keys: {
    total: number;
    active: number;
    healthy: number;
    pending: number;
    cooldown: number;
    errors: number;
    total_tokens_in: number;
    total_tokens_out: number;
  };
  traffic_24h: {
    requests: number;
    ok: number;
    errors: number;
    avg_latency_ms: number;
    tokens: number;
  };
  models_enabled: number;
  assistants_enabled: number;
  provider_breakdown: Array<{
    provider_id: string;
    provider_name: string;
    total: number;
    healthy: number;
    cooldown: number;
    errors: number;
    avg_latency_ms: number;
  }>;
  recent_logs: Array<{
    id: number;
    request_id: string;
    created_at: number;
    requested_model: string;
    resolved_provider: string;
    resolved_model: string;
    key_id: number | null;
    status_code: number;
    latency_ms: number;
    tokens_in: number;
    tokens_out: number;
    error_message: string;
    failover_attempts: number;
  }>;
}

export interface ImportPreviewItem {
  id: string;
  provider_id: string;
  raw_provider: string;
  key_masked: string;
  label: string;
  base_url: string;
  source: string;
  status: 'new' | 'duplicate' | 'unknown_provider' | 'china_gated' | 'invalid';
  reason: string;
  china_gated: boolean;
}

export interface ImportPreviewResponse {
  preview_token: string;
  formats_detected: string[];
  has_routing_config: boolean;
  model_overrides_count: number;
  files_scanned: number;
  folder?: string;
  folder_exists?: boolean;
  source_url?: string;
  server_keys_found?: number;
  provider_urls_resolved?: number;
  skipped_unhealthy?: number;
  detected_profiles?: Array<{
    slug: string;
    name: string;
    require_vision: boolean;
    require_tools: boolean;
    strategy: string;
  }>;
  warnings?: string[];
  summary: {
    total: number;
    new: number;
    duplicate: number;
    unknown_provider: number;
    china_gated: number;
    invalid: number;
  };
  items: ImportPreviewItem[];
}

export interface AppSettings {
  hide_china_gated: boolean;
  retention_days: number;
  max_log_rows: number;
  gateway_api_key: string;
  probe_rate_per_provider_sec: number;
  max_concurrent_vision: number;
  routing_strategy: string;
  web_search_engine: 'duckduckgo' | 'searxng' | 'brave' | 'tavily';
  web_search_searxng_url: string;
  web_search_api_key_set: boolean;
  web_search_max_results: number;
  frigate_url: string;
  frigate_poll_enabled: boolean;
  frigate_poll_interval_sec: number;
  ha_base_url: string;
  freellmapi_url?: string;
  freellmapi_email?: string;
  freellmapi_password_set?: boolean;
  freellmapi_api_key_set?: boolean;
  whatsapp_bridge_url: string;
  whatsapp_api_key_set: boolean;
  whatsapp_account_id: string;
  whatsapp_bot_enabled: boolean;
  whatsapp_bot_assistant_slug: string;
  whatsapp_bot_allowed_senders: string[];
  whatsapp_bot_prefix: string;
  snapshot_max_width: number;
  snapshot_max_files: number;
  share_import_dir: string;
  catalog_version: string;
  version: string;
}

export interface CameraRule {
  id: number;
  name: string;
  source_type: 'frigate' | 'ha_camera';
  camera_entity: string;
  frigate_camera: string;
  frigate_label: string;
  frigate_zone: string;
  prompt: string;
  pool_slug: string;
  min_severity: 'low' | 'medium' | 'high';
  cooldown_sec: number;
  schedule_start: string;
  schedule_end: string;
  alert_channel_ids: number[];
  last_triggered_at: number;
  enabled: boolean;
}

export interface VisionEvent {
  id: number;
  camera_name: string;
  source_type: string;
  frigate_event_id: string;
  label: string;
  title: string;
  summary: string;
  severity: 'low' | 'medium' | 'high';
  should_alert: boolean;
  alert_sent: boolean;
  objects: string[];
  snapshot_filename: string;
  provider_id: string;
  model_id: string;
  latency_ms: number;
  created_at: number;
}

export interface AlertChannel {
  id: number;
  name: string;
  channel_type: 'whatsapp' | 'ha_notify' | 'webhook';
  config: Record<string, string>;
  enabled: boolean;
}

export interface WhatsAppTarget {
  id: string;
  name: string;
  type: 'group_id' | 'number';
}

export interface SyncFreeLLMAPIModelsResult {
  ok: boolean;
  source_url: string;
  imported: number;
  updated: number;
  total_models: number;
  providers_matched: string[];
  created_pools: number;
  skipped_china_gated: number;
  warnings: string[];
}

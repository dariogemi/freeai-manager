import type {
  AlertChannel,
  ApiKeyRow,
  AppSettings,
  Assistant,
  CameraRule,
  CatalogResponse,
  DashboardData,
  ImportPreviewResponse,
  ModelRow,
  Pool,
  PoolCandidate,
  SyncFreeLLMAPIModelsResult,
  VisionEvent,
  WhatsAppTarget,
} from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // Always use relative './...' paths so Home Assistant Ingress prefixes work seamlessly
  const url = path.startsWith('./') ? path : `./${path.replace(/^\/+/, '')}`;
  const isFormData = init?.body instanceof FormData;
  const headers: HeadersInit = isFormData
    ? { ...(init?.headers ?? {}) }
    : { 'Content-Type': 'application/json', ...(init?.headers ?? {}) };

  const resp = await fetch(url, { ...init, headers });
  const rawText = await resp.text();
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    if (rawText) {
      try {
        const data = JSON.parse(rawText);
        if (typeof data?.detail === 'string' && data.detail) {
          message = data.detail;
        } else if (data?.detail !== undefined) {
          message = JSON.stringify(data.detail);
        } else if (typeof data?.error?.message === 'string' && data.error.message) {
          message = data.error.message;
        } else {
          message = JSON.stringify(data);
        }
      } catch {
        const clean = rawText.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
        if (resp.status === 413) {
          message = `HTTP 413: Payload too large for proxy/Ingress. Try a smaller image.${clean ? ` (${clean.slice(0, 120)})` : ''}`;
        } else if (resp.status === 504) {
          message = `HTTP 504: Gateway timeout waiting for upstream model.${clean ? ` (${clean.slice(0, 120)})` : ''}`;
        } else if (clean) {
          message = `HTTP ${resp.status}: ${clean.slice(0, 240)}`;
        }
      }
    }
    throw new Error(message);
  }
  if (!rawText) {
    return {} as T;
  }
  try {
    return JSON.parse(rawText) as T;
  } catch {
    throw new Error(`Invalid JSON response (HTTP ${resp.status})`);
  }
}

export const api = {
  getDashboard: () => request<DashboardData>('api/dashboard'),
  getCatalog: (category = '') =>
    request<CatalogResponse>(`api/catalog${category ? `?category=${encodeURIComponent(category)}` : ''}`),
  syncCatalog: () => request<{ catalog_updated: boolean; models_dev_updated: boolean; models_dev_entries: number; warnings: string[] }>('api/catalog/sync', { method: 'POST' }),

  listKeys: (providerId = '') =>
    request<ApiKeyRow[]>(`api/keys${providerId ? `?provider_id=${encodeURIComponent(providerId)}` : ''}`),
  createKey: (payload: { provider_id: string; key: string; label?: string; base_url?: string }) =>
    request<ApiKeyRow>('api/keys', { method: 'POST', body: JSON.stringify(payload) }),
  updateKey: (id: number, payload: { label?: string; base_url?: string; enabled?: boolean; key?: string }) =>
    request<ApiKeyRow>(`api/keys/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteKey: (id: number) => request<{ deleted: boolean }>(`api/keys/${id}`, { method: 'DELETE' }),
  testKey: (id: number) =>
    request<{ ok: boolean; latency_ms?: number; models_discovered?: number; error?: string }>(`api/keys/${id}/test`, { method: 'POST' }),

  previewImportRaw: (content: string, filename = 'paste.txt', defaultProvider = '') =>
    request<ImportPreviewResponse>('api/import/preview', {
      method: 'POST',
      body: JSON.stringify({ content, filename, default_provider: defaultProvider }),
    }),
  previewImportFiles: (files: File[], defaultProvider = '') => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f, (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name));
    fd.append('default_provider', defaultProvider);
    return request<ImportPreviewResponse>('api/import/preview-files', { method: 'POST', body: fd });
  },
  scanShareFolder: (subdir = '', defaultProvider = '') =>
    request<ImportPreviewResponse>('api/import/scan-folder', {
      method: 'POST',
      body: JSON.stringify({ subdir, default_provider: defaultProvider }),
    }),
  commitImport: (payload: {
    preview_token: string;
    provider_overrides?: Record<string, string>;
    include_china_gated?: boolean;
    delete_scanned_files?: boolean;
    validate_after_import?: boolean;
  }) => request<{ imported: number; skipped: number; deleted_files: number; queued_for_validation: number }>('api/import/commit', { method: 'POST', body: JSON.stringify(payload) }),
  migrateFreeLLMAPIPreview: (payload: {
    base_url: string;
    email?: string;
    password?: string;
    bearer_token?: string;
    exported_json?: string;
    only_healthy?: boolean;
    import_profiles?: boolean;
  }) => request<ImportPreviewResponse>('api/migrate/freellmapi/preview', { method: 'POST', body: JSON.stringify(payload) }),
  migrateFreeLLMAPICommit: (payload: {
    preview_token: string;
    provider_overrides?: Record<string, string>;
    validate_after_import?: boolean;
    create_profiles?: Array<{ slug: string; name: string; require_vision: boolean; require_tools: boolean; strategy: string }>;
  }) =>
    request<{ imported: number; skipped: number; queued_for_validation: number; created_pools: number }>(
      'api/migrate/freellmapi/commit',
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  exportFreeLLMAPI: () => request<Record<string, unknown>>('api/export/freellmapi'),
  exportEncrypted: (passphrase: string) =>
    request<Record<string, unknown>>('api/export/encrypted', { method: 'POST', body: JSON.stringify({ passphrase }) }),
  importEncrypted: (backup: Record<string, unknown>, passphrase: string) =>
    request<{ imported: number; skipped: number }>('api/import/encrypted', { method: 'POST', body: JSON.stringify({ backup, passphrase }) }),

  listPools: () => request<Pool[]>('api/pools'),
  createPool: (payload: Partial<Pool> & { slug: string; name: string }) =>
    request<Pool>('api/pools', { method: 'POST', body: JSON.stringify(payload) }),
  updatePool: (id: number, payload: Partial<Pool>) =>
    request<Pool>(`api/pools/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deletePool: (id: number) => request<{ deleted: boolean }>(`api/pools/${id}`, { method: 'DELETE' }),
  getPoolCandidates: (id: number, limit = 80) =>
    request<{ pool_id: number; slug: string; total_matching: number; candidates: PoolCandidate[] }>(
      `api/pools/${id}/candidates?limit=${limit}`,
    ),
  autoSelectPool: (id: number, payload: { max_models?: number; max_per_provider?: number; lock_strict?: boolean } = {}) =>
    request<{ pool_id: number; count: number; preferred_models: string[]; pool: Pool }>(`api/pools/${id}/auto-select`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listModels: () => request<ModelRow[]>('api/models'),
  updateModel: (id: number, payload: Partial<ModelRow> & { reset_health?: boolean }) =>
    request<ModelRow>(`api/models/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  verifyModelsBatch: (limit = 12, providerId = '') =>
    request<{
      tested: number;
      verified: number;
      quarantined: number;
      key_errors: number;
      results: Array<{ provider_id: string; model_id: string; status: string; latency_ms?: number; error?: string }>;
    }>('api/models/verify-batch', { method: 'POST', body: JSON.stringify({ limit, provider_id: providerId }) }),
  discoverModels: (providerId = '') =>
    request<{ total_discovered: number; results: Array<{ ok: boolean; provider_id: string; count: number; error?: string }> }>('api/models/discover', {
      method: 'POST',
      body: JSON.stringify({ provider_id: providerId }),
    }),
  syncFreeLLMAPIModels: (payload: {
    base_url?: string;
    email?: string;
    password?: string;
    bearer_token?: string;
    include_profiles?: boolean;
  } = {}) =>
    request<SyncFreeLLMAPIModelsResult>('api/migrate/freellmapi/sync-models', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listAssistants: () => request<Assistant[]>('api/assistants'),
  createAssistant: (payload: Partial<Assistant> & { slug: string; name: string }) =>
    request<Assistant>('api/assistants', { method: 'POST', body: JSON.stringify(payload) }),
  updateAssistant: (id: number, payload: Partial<Assistant>) =>
    request<Assistant>(`api/assistants/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteAssistant: (id: number) => request<{ deleted: boolean }>(`api/assistants/${id}`, { method: 'DELETE' }),

  playgroundChat: (payload: {
    model: string;
    messages: Array<{ role: 'system' | 'user' | 'assistant'; content: string }>;
    image_data_url?: string;
    web_search?: 'off' | 'auto' | 'always';
    temperature?: number;
  }) =>
    request<{
      reply: string;
      meta: {
        provider_id: string;
        model_id: string;
        key_id: number;
        key_label: string;
        latency_ms: number;
        attempts: number;
        category?: string;
        web_search_used?: boolean;
        web_sources?: Array<{ title: string; url: string; snippet?: string }>;
      };
    }>('api/playground/chat', { method: 'POST', body: JSON.stringify(payload) }),

  testWebSearch: (query: string, engine?: string) =>
    request<{ query: string; engine: string; latency_ms: number; count: number; results: Array<{ title: string; url: string; snippet: string }> }>(
      'api/web-search/test',
      { method: 'POST', body: JSON.stringify({ query, engine }) },
    ),

  getSettings: () => request<AppSettings>('api/settings'),
  updateSettings: (
    payload: Partial<AppSettings> & {
      web_search_api_key?: string;
      whatsapp_api_key?: string;
      freellmapi_password?: string;
      freellmapi_api_key?: string;
    },
  ) =>
    request<AppSettings>('api/settings', { method: 'PATCH', body: JSON.stringify(payload) }),
  generateGatewayKey: () => request<{ gateway_api_key: string }>('api/settings/generate-gateway-key', { method: 'POST' }),

  // Phase 2: Vision / Frigate / Timeline
  listVisionCameras: () =>
    request<{
      ha_cameras: Array<{ entity_id: string; name: string; state: string }>;
      frigate: { ok: boolean; frigate_url?: string; version?: string; cameras?: string[]; error?: string };
    }>('api/vision/cameras'),
  testFrigate: (frigate_url = '') =>
    request<{ ok: boolean; frigate_url?: string; version?: string; cameras?: string[]; error?: string }>('api/vision/frigate/test', {
      method: 'POST',
      body: JSON.stringify({ frigate_url }),
    }),
  listCameraRules: () => request<CameraRule[]>('api/vision/rules'),
  createCameraRule: (payload: Partial<CameraRule> & { name: string }) =>
    request<CameraRule>('api/vision/rules', { method: 'POST', body: JSON.stringify(payload) }),
  updateCameraRule: (id: number, payload: Partial<CameraRule>) =>
    request<CameraRule>(`api/vision/rules/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteCameraRule: (id: number) => request<{ deleted: boolean }>(`api/vision/rules/${id}`, { method: 'DELETE' }),
  runCameraRule: (id: number) => request<VisionEvent>(`api/vision/rules/${id}/run`, { method: 'POST' }),
  analyzeCamera: (payload: {
    source_type: 'frigate' | 'ha_camera' | 'upload';
    camera_ref?: string;
    image_data_url?: string;
    prompt?: string;
    pool_slug?: string;
    min_severity?: 'low' | 'medium' | 'high';
    alert_channel_ids?: number[];
    force_alert?: boolean;
  }) => request<VisionEvent>('api/vision/analyze', { method: 'POST', body: JSON.stringify(payload) }),
  listVisionTimeline: (params: { alerts_only?: boolean; severity?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.alerts_only) q.set('alerts_only', 'true');
    if (params.severity) q.set('severity', params.severity);
    q.set('limit', String(params.limit || 60));
    return request<VisionEvent[]>(`api/vision/timeline?${q.toString()}`);
  },
  deleteVisionEvent: (id: number) => request<{ deleted: boolean }>(`api/vision/timeline/${id}`, { method: 'DELETE' }),

  // Phase 2: Alerts & WhatsApp Bridge Studio
  listAlertChannels: () => request<AlertChannel[]>('api/alerts/channels'),
  createAlertChannel: (payload: Partial<AlertChannel> & { name: string; channel_type: AlertChannel['channel_type'] }) =>
    request<AlertChannel>('api/alerts/channels', { method: 'POST', body: JSON.stringify(payload) }),
  updateAlertChannel: (id: number, payload: Partial<AlertChannel>) =>
    request<AlertChannel>(`api/alerts/channels/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteAlertChannel: (id: number) => request<{ deleted: boolean }>(`api/alerts/channels/${id}`, { method: 'DELETE' }),
  testAlertChannel: (id: number) =>
    request<{ ok: boolean; error?: string; name?: string }>(`api/alerts/channels/${id}/test`, { method: 'POST' }),
  testWhatsApp: (payload: { bridge_url?: string; api_key?: string; account_id?: string }) =>
    request<{ ok: boolean; bridge_url: string; connected?: boolean; error?: string }>('api/whatsapp/test', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listWhatsAppTargets: () =>
    request<{ groups: WhatsAppTarget[]; chats: WhatsAppTarget[]; warnings: string[] }>('api/whatsapp/targets'),
  simulateWhatsAppInbound: (payload: { sender: string; chat_jid: string; message: string; dry_run?: boolean; force_enable?: boolean }) =>
    request<{ handled: boolean; reason?: string; reply?: string; model_target?: string }>('api/whatsapp/inbound', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};

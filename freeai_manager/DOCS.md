# FreeAI Manager — Home Assistant App Docs

![FreeAI Manager](logo.png)

**FreeAI Manager** is a lightweight, Raspberry Pi 5-friendly multi-provider AI gateway and hub for Home Assistant (`aarch64` & `amd64`).

## Configuration Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `log_level` | `info` | Logging verbosity: `debug`, `info`, `warning`, or `error`. |
| `hide_china_gated` | `true` | Hides providers requiring WeChat, Alipay, `+86` SMS, or mainland China KYC by default. |
| `import_config_path` | `""` | Optional path inside the container (e.g. `/share/freeai_manager/freellmapi.json`) for idempotent boot-time import compatible with FreeLLMAPI JSON configs. |
| `retention_days` | `14` | Auto-prunes SQLite request logs older than N days to protect Pi 5 storage. |
| `gateway_api_key` | `""` | Optional Bearer token protecting `/v1/*` endpoints. Leave empty for LAN-only use. |
| `remote_catalog_url` | repo `catalog/providers.json` | Remote JSON feed used when clicking **Sync Catalog**. |

## API Endpoints (Port `8099`)

| Endpoint | Purpose |
| :--- | :--- |
| `GET /health` | Liveness & key count summary |
| `GET /v1/models` | Virtual pools (`auto`, `auto:assist_fast`, `auto:vision`, `auto:agent_smart`, `auto:ai_task`), assistants, and active discovered models |
| `POST /v1/chat/completions` | OpenAI-compatible chat completions (streaming + non-streaming, vision, tools) |
| `POST /v1/embeddings` | OpenAI-compatible embeddings with failover |
| `POST /v1/messages` | Anthropic Messages API compatible adapter |
| `GET /api/ha/bootstrap` | Compact status/pools/assistants payload polled by the HACS integration |

## Bulk Import Folder

Drop `.json`, `.env`, `.csv`, or `.txt` files into `/share/freeai_manager/import/`, then open **Import / Export → HA /share Folder** in the Ingress UI to preview, deduplicate, and import hundreds of keys at once. Enable **Delete scanned files after importing** to avoid leaving plaintext keys on disk.

## Companion Integration (HACS)

Install **FreeAI Manager** from HACS (same repository URL: `https://github.com/dariogemi/freeai-manager`) and add it under **Settings → Devices & Services → Add Integration → FreeAI Manager**. It auto-detects `http://local-freeai-manager:8099` and exposes:
- `conversation` entities for every assistant defined in the UI
- `ai_task` entity with text, structured JSON, and image attachment support
- diagnostic sensors for active, healthy, cooldown keys, 24h requests, and average latency

# FreeAI Manager (Home Assistant App)

FreeAI Manager is a lightweight, Raspberry Pi 5-friendly AI gateway and management hub for Home Assistant.

## Configuration Options

- **`log_level`**: `debug`, `info`, `warning`, or `error`.
- **`hide_china_gated`**: Hide providers requiring WeChat, Alipay, `+86` phone verification, or mainland China KYC by default.
- **`import_config_path`**: Optional path inside the container (for example `/share/freeai_manager/freellmapi.json`) for idempotent boot-time import compatible with FreeLLMAPI JSON configs.
- **`retention_days`**: Automatically prune SQLite request logs older than N days (default `14`).
- **`gateway_api_key`**: Optional Bearer token protecting `/v1/*` endpoints.
- **`remote_catalog_url`**: Optional URL pointing to a curated `providers.json` feed.

## Bulk Import Folder

Drop `.json`, `.env`, `.csv`, or `.txt` files into `/share/freeai_manager/import/`, then open **Import / Export -> HA /share Folder** in the Ingress UI to preview, deduplicate, and import hundreds of keys at once. Enable **Delete scanned files after importing** to avoid leaving plaintext keys on disk.

## Companion Integration (HACS)

Install the **FreeAI Manager** custom integration via HACS and point it to `http://local-freeai-manager:8099` (auto-detected). It automatically exposes:
- `conversation` entities for every assistant defined in the UI
- `ai_task` entity with text, structured JSON, and image attachment support
- diagnostic sensors for active/healthy/cooldown keys, 24h requests, and average latency

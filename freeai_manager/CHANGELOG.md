# Changelog

## 0.1.0 (Phase 1 MVP)
- Multi-provider AI gateway with AES-256-GCM key vault and automatic failover (`429`, `5xx`, `401/403`, timeouts).
- OpenAI-compatible (`/v1/chat/completions`, `/v1/models`, `/v1/embeddings`) and Anthropic-compatible (`/v1/messages`) proxy endpoints.
- Curated global provider catalog (`global_easy` free, `paid`, `local`) with direct `↗` API key console links and strict default anti-China filter (`WeChat`/`+86`/`CN KYC`).
- Bulk importer supporting FreeLLMAPI JSON, generic JSON, CSV, `.env`, raw prefix-detected key lists, browser folder picker, and Home Assistant `/share/freeai_manager/import` scanning with optional delete-after-import.
- Hybrid Pi 5-friendly health checker (passive updates + rate-limited async probe queue).
- Visual React Ingress UI (`EN`/`ES`) with Dashboard, Providers & Keys, Import/Export, Pools & Models, Assistants, Playground (text + image), and Settings.
- Companion HACS custom integration (`freeai_manager`) implementing modern `ConversationEntity`, `AITaskEntity` (with image attachments & JSON structure), and diagnostic sensors.
